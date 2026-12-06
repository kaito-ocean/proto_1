"""Grades and GPA: all arithmetic here, in Python, with the formula and assumptions returned.

- Canvas grades are imported after each sync (source "canvas", official). You can add grades yourself (source
  "manual"). Canvas's own current score is shown as official when Canvas provides it.
- Weighted categories come from the syllabus (unconfirmed until you check them) or from you. An entry belongs to a
  category by its words ("Midterm" → Exams) or by your choice.
- Current grade (weighted) = Σ wᶜ·pctᶜ / Σ wᶜ over categories that have grades (dropping the lowest N where set).
  Without any weights, a course is only computed points-based if Canvas uses points (no syllabus weights); then
  required-score questions ask for the weights instead of assuming them.
- Required score on X for target T: T = Σ(graded wᶜ·pctᶜ) + w_X·x + Σ(other ungraded wᶜ·assumed) → x.
- GPA = Σ(points·credits) / Σ credits. Projections are labelled; official GPA only comes from past terms you entered
  as official.
"""

from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic import context as actx
from app.academic import settings as acad
from app.db.models import (CanvasAssignment, CanvasCourse, Course, GradeCategory, GradeEntry, PastTerm, utcnow)


class NeedInfo(Exception):
    """The calculation needs information proto_1 doesn't have (asked of the user, never assumed)."""


# ---------- import & categorisation ----------

def _category_for(cats: list[GradeCategory], title: str) -> GradeCategory | None:
    t = title.lower()
    best, best_n = None, 0
    for c in cats:
        words = set(c.match or []) | {w.rstrip("s") for w in re.findall(r"[a-z]+", c.name.lower()) if len(w) > 2}
        n = sum(1 for w in words if w and w in t)
        if n > best_n:
            best, best_n = c, n
    return best


def import_canvas(db: Session) -> dict:
    """After a Canvas sync: graded Canvas assignments → grade entries (updated in place, never duplicated)."""
    made = updated = 0
    for course in db.scalars(select(Course).where(Course.canvas_course_id.is_not(None))):
        cats = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == course.id)))
        for ca in db.scalars(select(CanvasAssignment).where(CanvasAssignment.course_id == course.canvas_course_id,
                                                            CanvasAssignment.removed.is_(False))):
            if not ca.points_possible or (ca.score is None and not ca.excused):
                continue
            e = db.scalar(select(GradeEntry).where(GradeEntry.canvas_assignment_id == ca.id))
            if e is None:
                e = GradeEntry(course_id=course.id, canvas_assignment_id=ca.id, source="canvas", title=ca.name[:300],
                               points_possible=ca.points_possible)
                db.add(e)
                made += 1
            else:
                updated += 1
            e.points_earned, e.points_possible = ca.score, ca.points_possible
            e.excused, e.graded_at = bool(ca.excused), ca.submitted_at or ca.synced_at
            if e.category_id is None:
                c = _category_for(cats, ca.name)
                e.category_id = c.id if c else None
    db.commit()
    return {"grades_imported": made, "grades_updated": updated}


def recategorise(db: Session, course_id: int) -> None:
    cats = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == course_id)))
    for e in db.scalars(select(GradeEntry).where(GradeEntry.course_id == course_id)):
        c = _category_for(cats, e.title)
        e.category_id = c.id if c else e.category_id
    db.commit()


# ---------- calculation ----------

def _pct(entries: list[GradeEntry], drop_lowest: int = 0) -> float | None:
    graded = [e for e in entries if e.points_earned is not None and not e.excused and e.points_possible > 0]
    if not graded:
        return None
    if drop_lowest and len(graded) > drop_lowest:
        graded = sorted(graded, key=lambda e: e.points_earned / e.points_possible)[drop_lowest:]
    return 100 * sum(e.points_earned for e in graded) / sum(e.points_possible for e in graded)


def letter(pct: float, scale: list[dict]) -> tuple[str, float]:
    for row in scale:
        if pct >= row["min"] - 1e-9:
            return row["letter"], row["points"]
    return scale[-1]["letter"], scale[-1]["points"]


def course_grade(db: Session, course: Course) -> dict:
    scale = acad.get(db).grading_scale
    cats = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == course.id)))
    entries = list(db.scalars(select(GradeEntry).where(GradeEntry.course_id == course.id)))
    cc = db.get(CanvasCourse, course.canvas_course_id) if course.canvas_course_id else None
    out: dict = {"course": course.name, "course_id": course.id,
                 "entries": [{"grade_id": e.id, "title": e.title, "earned": e.points_earned,
                              "possible": e.points_possible, "source": e.source, "excused": e.excused or None,
                              "category": next((c.name for c in cats if c.id == e.category_id), None)}
                             for e in entries]}
    if cc and cc.current_score is not None:
        out["canvas_current_score"] = {"percent": cc.current_score, "grade": cc.current_grade,
                                       "note": "Official, as Canvas calculates it"}
    if cats:
        total_w = sum(c.weight for c in cats)
        rows, num, den = [], 0.0, 0.0
        for c in cats:
            p = _pct([e for e in entries if e.category_id == c.id], c.drop_lowest)
            rows.append({"category": c.name, "weight": c.weight, "percent": round(p, 2) if p is not None else None,
                         "source": c.source, "confirmed": c.confirmed})
            if p is not None:
                num += c.weight * p
                den += c.weight
        uncategorised = [e.title for e in entries if e.category_id is None and e.points_earned is not None]
        out.update({"method": "weighted categories", "categories": rows, "weights_total": total_w,
                    "graded_weight": den})
        if den:
            cur = num / den
            out["current_percent"] = round(cur, 2)
            out["current_letter"] = letter(cur, scale)[0]
            out["formula"] = "Σ weight×category% ÷ Σ weight of categories with grades = " + " + ".join(
                f"{r['weight']:g}×{r['percent']:.1f}" for r in rows if r["percent"] is not None) + f" ÷ {den:g}"
        if abs(total_w - 100) > 0.5:
            out["warning"] = f"Category weights add up to {total_w:g}%, not 100%. Check them (Settings or ask me)."
        if any(not c.confirmed for c in cats):
            out["unconfirmed_weights"] = "Weights read from the syllabus aren't confirmed yet; results depend on them."
        if uncategorised:
            out["uncategorised"] = uncategorised
    else:
        p = _pct(entries)
        out["method"] = "unknown weights"
        if p is not None:
            out["points_percent"] = round(p, 2)
            out["note"] = ("No grading weights are known for this course, so this is plain points (earned ÷ possible). "
                           "If the course uses weighted categories, tell me the weights for a real calculation.")
    return out


def _target_percent(target: str | float, scale: list[dict]) -> float:
    if isinstance(target, (int, float)):
        return float(target)
    t = str(target).strip().upper().rstrip("%")
    try:
        return float(t)
    except ValueError:
        pass
    for row in scale:
        if row["letter"].upper() == t:
            return row["min"]
    raise NeedInfo(f"Unknown grade '{target}'. Your scale: " + ", ".join(f"{r['letter']} ≥{r['min']:g}%" for r in scale))


def required_score(db: Session, course: Course, target: str | float, item: str,
                   assume_others: float | None = None) -> dict:
    """What score on `item` (a category, e.g. 'Final') gives the target course grade."""
    scale = acad.get(db).grading_scale
    cats = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == course.id)))
    if not cats:
        raise NeedInfo(f"I don't know how {course.name} is weighted. Tell me the categories and weights (e.g. "
                       "'Homework 20%, Midterm 30%, Final 50%') or confirm the syllabus ones.")
    t = _target_percent(target, scale)
    entries = list(db.scalars(select(GradeEntry).where(GradeEntry.course_id == course.id)))
    key = item.lower().rstrip("s")
    x_cat = next((c for c in cats if key in c.name.lower() or c.name.lower().rstrip("s") in key), None)
    if x_cat is None:
        raise NeedInfo(f"No category like '{item}' in {course.name}: " + ", ".join(f"{c.name} {c.weight:g}%"
                                                                                for c in cats))
    total_w = sum(c.weight for c in cats)
    graded, others, assumed_list = 0.0, 0.0, []
    for c in cats:
        if c.id == x_cat.id:
            continue
        p = _pct([e for e in entries if e.category_id == c.id], c.drop_lowest)
        if p is not None:
            graded += c.weight * p
        else:
            others += c.weight
            assumed_list.append(c.name)
    current = course_grade(db, course).get("current_percent")
    assumed = assume_others if assume_others is not None else (current if current is not None else None)
    if others and assumed is None:
        raise NeedInfo("Some categories have no grades yet (" + ", ".join(assumed_list) + "). What percentage do you "
                       "expect in them? (pass it as assume_others)")
    x_done = _pct([e for e in entries if e.category_id == x_cat.id])
    needed = (t * total_w - graded - others * (assumed or 0)) / x_cat.weight
    verdict = ("already secured — even 0% reaches the target" if needed <= 0 else
               "not reachable, even with 100%" if needed > 100 else f"you need about {needed:.1f}% on {x_cat.name}")
    return {
        "course": course.name, "target": f"{t:g}% ({letter(t, scale)[0]})", "on": x_cat.name,
        "grading_scale": ", ".join(f"{r['letter']} ≥{r['min']:g}%" for r in scale),
        "weight_of_item": x_cat.weight, "needed_percent": round(needed, 1), "verdict": verdict,
        "formula": (f"target×total weight = graded parts + {x_cat.weight:g}×x + ungraded others×assumed → "
                    f"{t:g}×{total_w:g} = {graded:.1f} + {x_cat.weight:g}x + {others:g}×{(assumed or 0):.1f}"),
        "assumptions": ([f"Categories without grades yet ({', '.join(assumed_list)}) assumed at {assumed:.1f}%"]
                        if assumed_list else []) + (["Weights from the syllabus are unconfirmed"]
                                                    if any(not c.confirmed for c in cats) else [])
        + ([f"{x_cat.name} already has some grades ({x_done:.1f}%); x is the average needed overall"]
           if x_done is not None else []),
    }


def what_if(db: Session, course: Course, scenarios: list[dict]) -> dict:
    """scenarios: [{"category": "Midterm", "percent": 75}] → projected course grade (others as they are)."""
    scale = acad.get(db).grading_scale
    cats = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == course.id)))
    if not cats:
        raise NeedInfo(f"I don't know how {course.name} is weighted. Tell me the categories and weights first.")
    entries = list(db.scalars(select(GradeEntry).where(GradeEntry.course_id == course.id)))
    num = den = 0.0
    used = []
    for c in cats:
        s = next((x for x in scenarios if x["category"].lower().rstrip("s") in c.name.lower()
                  or c.name.lower().rstrip("s") in x["category"].lower()), None)
        p = float(s["percent"]) if s else _pct([e for e in entries if e.category_id == c.id], c.drop_lowest)
        if p is not None:
            num += c.weight * p
            den += c.weight
            used.append(f"{c.name} {p:.1f}%" + (" (what-if)" if s else ""))
    if not den:
        raise NeedInfo("No grades or scenarios to calculate with.")
    pct = num / den
    return {"course": course.name, "projected_percent": round(pct, 2), "projected_letter": letter(pct, scale)[0],
            "using": used, "graded_weight": den,
            "note": "Projection, not an official grade." + ("" if abs(den - sum(c.weight for c in cats)) < 0.5 else
                                                            " Categories without grades or scenarios are left out.")}


def gpa(db: Session, hypothetical: dict[str, str] | None = None) -> dict:
    scale = acad.get(db).grading_scale
    rows, missing = [], []
    for course in actx.courses(db):
        override = next((v for k, v in (hypothetical or {}).items() if k.lower() in course.name.lower()), None)
        if override:
            pts = next((r["points"] for r in scale if r["letter"].upper() == override.upper()), None)
            if pts is None:
                raise NeedInfo(f"Unknown letter '{override}'.")
            let, src = override.upper(), "what-if"
        else:
            g = course_grade(db, course)
            pct = (g.get("canvas_current_score") or {}).get("percent") or g.get("current_percent")
            src = "Canvas current score" if (g.get("canvas_current_score") or {}).get("percent") else "current grade"
            if pct is None and g.get("points_percent") is not None:
                pct, src = g["points_percent"], "points only (weights unknown)"
            if pct is None:
                missing.append(f"{course.name}: no grades yet")
                continue
            let, pts = letter(pct, scale)
        if not course.credits:
            missing.append(f"{course.name}: credits unknown")
            continue
        rows.append({"course": course.name, "credits": course.credits, "letter": let, "points": pts, "basis": src})
    sem_credits = sum(r["credits"] for r in rows)
    sem = sum(r["points"] * r["credits"] for r in rows) / sem_credits if sem_credits else None
    past = list(db.scalars(select(PastTerm)))
    past_credits = sum(p.credits for p in past)
    cum = ((sum(p.gpa * p.credits for p in past) + (sem or 0) * sem_credits) / (past_credits + sem_credits)
           if past_credits + sem_credits else None)
    return {"this_semester": {"courses": rows, "projected_gpa": round(sem, 2) if sem is not None else None},
            "past_terms": [{"term": p.name, "credits": p.credits, "gpa": p.gpa, "official": p.official} for p in past],
            "projected_cumulative_gpa": round(cum, 2) if cum is not None else None,
            "left_out": missing, "formula": "GPA = Σ(grade points × credits) ÷ Σ credits",
            "note": "Projected from current grades — not an official university GPA."}


def trends(db: Session) -> dict:
    """Average by course and over time (from graded entries)."""
    out = {}
    for course in actx.courses(db):
        es = sorted((e for e in db.scalars(select(GradeEntry).where(GradeEntry.course_id == course.id))
                     if e.points_earned is not None and e.points_possible and not e.excused),
                    key=lambda e: e.graded_at or e.created_at)
        if not es:
            continue
        pcts = [100 * e.points_earned / e.points_possible for e in es]
        half = len(pcts) // 2
        trend = None
        if len(pcts) >= 4:
            a, b = sum(pcts[:half]) / half, sum(pcts[half:]) / (len(pcts) - half)
            trend = "improving" if b - a > 3 else "declining" if a - b > 3 else "steady"
        exams = [p for e, p in zip(es, pcts) if re.search(r"exam|midterm|final|test", e.title, re.I)]
        out[course.name] = {"average_percent": round(sum(pcts) / len(pcts), 1), "graded_items": len(pcts),
                            "trend": trend, **({"exam_average": round(sum(exams) / len(exams), 1)} if exams else {})}
    ranked = sorted(out.items(), key=lambda x: -x[1]["average_percent"])
    return {"by_course": out, "strongest": ranked[0][0] if ranked else None,
            "weakest": ranked[-1][0] if len(ranked) > 1 else None,
            "note": "Averages of graded items (not weighted course grades)."}


def _register() -> None:
    from app.academic import manager
    if import_canvas not in manager.AFTER_SYNC:
        manager.AFTER_SYNC.append(import_canvas)


_register()


def history(db: Session, course_id: int | None = None) -> dict:
    """Real grade entries over time, per course, with a running points average. Nothing is estimated.

    Date of each point: the assignment's due date when Canvas has one (when the work was done), otherwise the
    submission/sync time stored with the grade, otherwise when the grade was entered. The source is reported."""
    q = select(GradeEntry).where(GradeEntry.points_earned.is_not(None), GradeEntry.excused.is_(False),
                                 GradeEntry.points_possible > 0)
    if course_id:
        q = q.where(GradeEntry.course_id == course_id)
    rows = list(db.scalars(q))
    canvas = {ca.id: ca for ca in db.scalars(select(CanvasAssignment).where(
        CanvasAssignment.id.in_([r.canvas_assignment_id for r in rows if r.canvas_assignment_id])))} if rows else {}
    names = {c.id: c.name for c in db.scalars(select(Course))}
    out: dict[int, list] = {}
    for r in rows:
        ca = canvas.get(r.canvas_assignment_id)
        when, src = (ca.due_at, "due date") if ca and ca.due_at else (
            (r.graded_at, "submitted/synced") if r.graded_at else (r.created_at, "entered"))
        out.setdefault(r.course_id, []).append({"title": r.title, "date": when, "date_source": src,
                                                "earned": r.points_earned, "possible": r.points_possible,
                                                "percent": round(100 * r.points_earned / r.points_possible, 1)})
    courses = []
    for cid, pts in out.items():
        pts.sort(key=lambda p: p["date"])
        earned = possible = 0.0
        for p in pts:
            earned += p["earned"]
            possible += p["possible"]
            p["running_percent"] = round(100 * earned / possible, 1)
        courses.append({"course_id": cid, "course": names.get(cid, "Course"), "points": pts})
    courses.sort(key=lambda c: c["course"])
    return {"courses": courses,
            "note": "Each point is one graded item; the line is the running total of points. Weighting by category "
                    "isn't applied here. Dates are due dates when known, otherwise submission or sync times."}
