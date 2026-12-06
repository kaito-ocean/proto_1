"""Academic analytics and reports, plus the academic reminder digest.

Every report says what it's based on ("coverage"), so incomplete tracking isn't presented as fact: study time
counts only logged/confirmed sessions; grades only what Canvas or you entered; risks list their evidence.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.academic import breakdown as bd
from app.academic import context as actx
from app.academic import grades as gr
from app.academic import manager
from app.academic import settings as acad
from app.academic import study
from app.db.models import (Assignment, CanvasAssignment, Course, Milestone, Setting, StudySession, Task, TaskStatus,
                           utcnow)


def _study(db: Session, start: datetime, end: datetime) -> dict:
    rows = list(db.scalars(select(StudySession).where(StudySession.start_at >= start, StudySession.start_at < end)))
    by: dict[str, float] = {}
    days = set()
    for r in rows:
        if r.status == "done":
            c = db.get(Course, r.course_id) if r.course_id else None
            mins = r.minutes_done or int((r.end_at - r.start_at).total_seconds() // 60)
            by[c.name if c else "Other"] = by.get(c.name if c else "Other", 0) + mins / 60
            days.add(r.start_at.date())
    return {"hours_by_course": {k: round(v, 1) for k, v in by.items()}, "total_hours": round(sum(by.values()), 1),
            "sessions_done": sum(1 for r in rows if r.status == "done"),
            "sessions_missed": sum(1 for r in rows if r.status == "missed"), "days_studied": len(days)}


def _completed(db: Session, start: datetime, end: datetime, tz: ZoneInfo) -> list[dict]:
    out = []
    for a in db.scalars(select(Assignment).where(Assignment.completed.is_(True), Assignment.updated_at >= start,
                                                 Assignment.updated_at < end)):
        out.append({"title": a.title, "course": a.course_name, "due": actx.when(a.due_at, tz)})
    return out


def daily(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    now = now or utcnow()
    d = manager.day_view(db, tz, 0, now)
    tasks = [t.title for t in db.scalars(select(Task).where(Task.status != TaskStatus.completed,
                                                            Task.due_at.is_not(None), Task.due_at < now
                                                            + timedelta(hours=24)))]
    return {**d, "open_tasks_due": tasks, "flashcards_due": len(study.due_cards(db, limit=500, now=now)),
            "overdue": [x["title"] for x in manager.status(db, tz, now)["overdue"]]}


def weekly(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    from app.services import schedule as schedule_svc
    now = now or utcnow()
    week_ago = now - timedelta(days=7)
    items = schedule_svc.get_schedule(db, now, now + timedelta(days=7), tz)
    by_id = {i.id: i for i in items}
    clashes = sorted({tuple(sorted((i.title, by_id[j].title))) for i in items for j in i.conflicts_with if j in by_id})
    exams = []
    for a in actx.upcoming_work(db, now, 14):
        if a.kind == "exam":
            studied = manager.study_minutes_course(db, a.course_id, now - timedelta(days=21), now)
            steps = a.milestones
            exams.append({"exam": a.title, "course": a.course_name, "when": actx.when(a.due_at, tz),
                          "studied_hours_3_weeks": round(studied / 60, 1),
                          **({"prep_steps": f"{sum(1 for m in steps if m.done)}/{len(steps)}"} if steps else {})})
    w = bd.workload(db, tz, now)
    return {"completed_last_7_days": _completed(db, week_ago, now, tz),
            "due_next_7_days": manager.week_view(db, tz, now)["deadlines_by_day"],
            "exam_preparation": exams, "study_last_7_days": _study(db, week_ago, now),
            "remaining_work_hours": w["total_remaining_hours"], "behind_schedule": w["behind_schedule"],
            "schedule_clashes_next_7_days": [f"{a} ↔ {b}" for a, b in clashes[:6]],
            "coverage": "Study hours = logged or confirmed sessions only; work left = steps or estimates."}


def monthly(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    now = now or utcnow()
    start = now - timedelta(days=30)
    due = list(db.scalars(select(Assignment).join(Course).where(Course.archived.is_(False),
                                                                Assignment.due_at >= start, Assignment.due_at < now)))
    done = [a for a in due if a.completed]
    late = 0
    for a in done:
        ca = db.get(CanvasAssignment, a.canvas_assignment_id) if a.canvas_assignment_id else None
        if ca and ca.late:
            late += 1
    s = _study(db, start, now)
    g = gr.trends(db)
    improve = []
    if g.get("weakest"):
        improve.append(f"{g['weakest']} has your lowest average")
    weak_cards = study.weak_cards(db, limit=5)
    if weak_cards:
        improve.append("often-forgotten flashcards: " + "; ".join(c["front"][:60] for c in weak_cards[:3]))
    if s["sessions_missed"] > s["sessions_done"] and s["sessions_missed"]:
        improve.append("more planned study sessions were missed than done")
    return {"performance": g, "gpa": gr.gpa(db),
            "study_consistency": {**s, "average_hours_per_week": round(s["total_hours"] / 4.3, 1)},
            "assignment_completion": {"due_last_30_days": len(due), "completed": len(done),
                                      "rate_percent": round(100 * len(done) / len(due)) if due else None,
                                      "late_per_canvas": late},
            "areas_to_improve": improve,
            "coverage": "Grades: Canvas and what you entered. Study: logged sessions only. Completion: assignments "
                        "marked done (Canvas submissions are ticked automatically)."}


def risks(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    """'Am I falling behind?' — risks with evidence, not a verdict from thin data."""
    from app.services import scheduling_engine as engine
    now = now or utcnow()
    out = []
    overdue = actx.overdue_work(db, now)
    if overdue:
        out.append({"risk": f"{len(overdue)} overdue item(s)", "evidence": [a.title for a in overdue[:5]],
                    "severity": "high" if len(overdue) >= 3 else "medium"})
    w = bd.workload(db, tz, now)
    if w["behind_schedule"]:
        out.append({"risk": "behind on planned steps", "evidence": w["behind_schedule"][:5], "severity": "medium"})
    soon = [r for r in w["assignments"] if r["due"]]
    due7 = sum(r["remaining_minutes"] for r in soon[:50]
               if (a := db.get(Assignment, r["assignment_id"])) and a.due_at and a.due_at <= now + timedelta(days=7))
    free = engine.analyze(db, now.astimezone(tz).date(), 7)["total_free_hours"]
    if due7 / 60 > free * 0.7:
        out.append({"risk": "this week's work may not fit", "evidence": [f"about {due7 / 60:.1f} h of work due within "
                                                                         f"7 days vs {free:.1f} h free"],
                    "severity": "high" if due7 / 60 > free else "medium"})
    for c, info in gr.trends(db)["by_course"].items():
        if info.get("trend") == "declining":
            out.append({"risk": f"{c} grades are declining", "evidence": [f"average {info['average_percent']}%"],
                        "severity": "medium"})
    for a in actx.upcoming_work(db, now, 10):
        if a.kind == "exam" and manager.study_minutes_course(db, a.course_id, now - timedelta(days=21), now) == 0 \
                and not any(m.done for m in a.milestones):
            out.append({"risk": f"no logged preparation for {a.title} ({a.course_name})",
                        "evidence": [f"exam {actx.when(a.due_at, tz)}"], "severity": "medium"})
    order = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda r: order[r["severity"]])
    return {"risks": out, "falling_behind": "yes" if any(r["severity"] == "high" for r in out) else
            "some risks" if out else "no signs in what proto_1 tracks",
            "coverage": "Based on deadlines, steps, free time in your calendar, logged study and recorded grades. "
                        "Studying you didn't log isn't visible."}


def course_attention(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    now = now or utcnow()
    trend = gr.trends(db)["by_course"]
    rows = []
    for c in actx.courses(db):
        open_work = [a for a in c.assignments if not a.completed]
        overdue = sum(1 for a in open_work if a.due_at and a.due_at < now)
        soon = sum(1 for a in open_work if a.due_at and now <= a.due_at <= now + timedelta(days=7))
        exam = any(a.kind == "exam" and a.due_at and now <= a.due_at <= now + timedelta(days=14) for a in open_work)
        studied = manager.study_minutes_course(db, c.id, now - timedelta(days=14), now) / 60
        avg = (trend.get(c.name) or {}).get("average_percent")
        score = overdue * 3 + soon * 1.5 + (3 if exam else 0) + (max(0, 85 - avg) / 5 if avg else 0) - min(studied, 6) / 2
        why = [x for x in (overdue and f"{overdue} overdue", soon and f"{soon} due this week",
                           exam and "exam within 2 weeks", avg is not None and f"average {avg}%",
                           f"{studied:.1f} h studied (2 weeks)") if x]
        rows.append({"course": c.name, "attention_score": round(score, 1), "why": why})
    rows.sort(key=lambda r: -r["attention_score"])
    return {"courses": rows, "how": "overdue×3 + due this week×1.5 + exam soon 3 + grade below 85% − recent study"}


# ---------- reminder digest (called by the Daily Assistant every minute) ----------

REMINDED_KEY = "academic_reminded"


def due_reminders(db: Session, tz: ZoneInfo, now: datetime | None = None,
                  daily_plan_reminder_on: bool = True) -> list[str]:
    """New reminder lines (each only once): deadlines/exams at your chosen days before, overdue steps, cards due."""
    now = now or utcnow()
    s = acad.get(db)
    row = db.get(Setting, REMINDED_KEY)
    seen = set(row.value or []) if row else set()
    local = now.astimezone(tz)
    lines, keys = [], []
    for a in actx.upcoming_work(db, now, max(s.reminder_days or [0]) + 1):
        is_exam = a.kind == "exam"
        if (is_exam and not s.remind_exams) or (not is_exam and not s.remind_assignments):
            continue
        days_left = (a.due_at.astimezone(tz).date() - local.date()).days
        for d in s.reminder_days:
            if d == 1 and not is_exam and daily_plan_reminder_on:
                continue  # the regular 24-hour reminder already covers this
            if days_left == d:
                key = f"due:{a.id}:{d}:{a.due_at:%Y%m%d%H%M}"
                if key not in seen:
                    when = "today" if d == 0 else "tomorrow" if d == 1 else f"in {d} days"
                    lines.append(f"{'📝 Exam' if is_exam else '📌'} {a.title} ({a.course_name}) — {when}, "
                                 f"{a.due_at.astimezone(tz):%a %H:%M}")
                    keys.append(key)
    if s.remind_milestones:
        for m in db.scalars(select(Milestone).where(Milestone.done.is_(False), Milestone.due_at < now)):
            key = f"step:{m.id}:{m.due_at:%Y%m%d}"
            if key not in seen and not m.assignment.completed:
                lines.append(f"⏳ Step overdue: {m.title} ({m.assignment.title})")
                keys.append(key)
    if s.remind_flashcards:
        n = len(study.due_cards(db, limit=500, now=now))
        key = f"cards:{local.date().isoformat()}"
        if n >= 5 and key not in seen:
            lines.append(f"🃏 {n} flashcards due for review (/review)")
            keys.append(key)
    if keys:
        value = (list(seen) + keys)[-800:]
        if row:
            row.value = value
        else:
            db.add(Setting(key=REMINDED_KEY, value=value))
        db.commit()
    return lines


def report_text(kind: str, r: dict) -> str:
    """Plain Markdown for the bell/Telegram (no model needed)."""
    lines = []
    if kind == "weekly":
        st = r["study_last_7_days"]
        lines.append(f"- **Completed:** {len(r['completed_last_7_days'])} item(s)"
                     + (": " + "; ".join(x["title"] for x in r["completed_last_7_days"][:5])
                        if r["completed_last_7_days"] else ""))
        n_due = sum(len(v) for v in r["due_next_7_days"].values())
        lines.append(f"- **Due next 7 days:** {n_due}" + (" — " + "; ".join(
            f"{d}: " + ", ".join(x["title"] for x in v) for d, v in list(r["due_next_7_days"].items())[:4])
            if n_due else ""))
        lines.append(f"- **Study logged:** {st['total_hours']} h ({st['sessions_done']} done, "
                     f"{st['sessions_missed']} missed)")
        lines.append(f"- **Work left:** about {r['remaining_work_hours']} h")
        for e in r["exam_preparation"]:
            lines.append(f"- **{e['exam']}** ({e['course']}), {e['when']}: {e['studied_hours_3_weeks']} h studied")
        if r["behind_schedule"]:
            lines.append("- **Behind on:** " + ", ".join(r["behind_schedule"][:4]))
        if r["schedule_clashes_next_7_days"]:
            lines.append("- **Clashes:** " + "; ".join(r["schedule_clashes_next_7_days"][:3]))
    else:
        g = r["performance"]["by_course"]
        if g:
            lines.append("- **Averages:** " + "; ".join(f"{c} {v['average_percent']}%" + (f" ({v['trend']})"
                                                                                       if v.get("trend") else "")
                                                         for c, v in g.items()))
        gp = r["gpa"]["this_semester"]["projected_gpa"]
        if gp is not None:
            lines.append(f"- **Projected GPA:** {gp} (not official)")
        c = r["assignment_completion"]
        if c["due_last_30_days"]:
            lines.append(f"- **Completed on time:** {c['completed']}/{c['due_last_30_days']}")
        sc = r["study_consistency"]
        lines.append(f"- **Study:** {sc['total_hours']} h on {sc['days_studied']} days (~{sc['average_hours_per_week']} "
                     "h/week, logged)")
        for x in r["areas_to_improve"]:
            lines.append(f"- **Improve:** {x}")
    lines.append(f"\n_{r['coverage']}_")
    return "\n".join(lines)
