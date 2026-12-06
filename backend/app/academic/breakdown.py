"""Assignment analysis, breakdown into milestones, and progress.

- `analyze` gathers what's known about an assignment: instructions, rubric, submission format, points, due date,
  materials, estimated work (yours if you set one, otherwise from type and points).
- `draft` asks the model for steps based on the ACTUAL instructions and rubric (validated: 2–12 steps, sane
  minutes, dependencies only on earlier steps). With no instructions it falls back to a type-specific plan and says
  so. Drafts are shown first; `save` stores them only after you confirm.
- Each step gets a deadline: steps are spread over the time left in proportion to their minutes, finishing a
  buffer before the real deadline.
- Progress = done minutes / total minutes; a step past its own deadline means "behind schedule".
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic import context as actx
from app.db.models import Assignment, CanvasAssignment, Course, Milestone, utcnow
from app.services.week_planner import estimate_minutes

DRAFTS_KEY = "breakdown_drafts"  # draft id → {"assignment_id", "steps", "source"}; last 20 kept in the DB


def _drafts(db: Session) -> dict:
    from app.db.models import Setting
    row = db.get(Setting, DRAFTS_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def _put_drafts(db: Session, drafts: dict) -> None:
    from app.db.models import Setting
    drafts = dict(list(drafts.items())[-20:])
    row = db.get(Setting, DRAFTS_KEY)
    if row:
        row.value = drafts
    else:
        db.add(Setting(key=DRAFTS_KEY, value=drafts))
    db.commit()


class AssignmentNotFound(LookupError):
    pass


def find_assignment(db: Session, ref: str | int, course: str | None = None, include_done: bool = False) -> Assignment:
    if isinstance(ref, int) or str(ref).isdigit():
        a = db.get(Assignment, int(ref))
        if a:
            return a
    q = select(Assignment).join(Course).where(Course.archived.is_(False))
    if not include_done:
        q = q.where(Assignment.completed.is_(False))
    if course:
        q = q.where(Assignment.course_id == actx.find_course(db, course).id)
    rows = list(db.scalars(q))
    words = [w for w in re.findall(r"[a-z0-9]+", str(ref).lower()) if w not in {"my", "the", "assignment", "project"}]
    scored = []
    for a in rows:
        hay = f"{a.title} {a.course_name or ''}".lower()
        tokens = set(re.findall(r"[a-z0-9]+", hay))
        score = sum(2 if w in tokens else 1 for w in words if w[:5] in hay)
        if score:
            scored.append((score, a))
    scored.sort(key=lambda x: (-x[0], x[1].due_at or datetime.max.replace(tzinfo=utcnow().tzinfo)))
    if not scored:
        raise AssignmentNotFound(f"No open assignment matches '{ref}'.")
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        raise AssignmentNotFound("Several assignments match: " + "; ".join(
            f"{a.title} ({a.course_name}, id {a.id})" for _, a in scored[:5]) + ". Which one?")
    return scored[0][1]


def _canvas(db: Session, a: Assignment) -> CanvasAssignment | None:
    return db.get(CanvasAssignment, a.canvas_assignment_id) if a.canvas_assignment_id else None


def estimate(db: Session, a: Assignment) -> tuple[int, str]:
    """(minutes, where the number comes from)."""
    if a.estimate_minutes:
        return a.estimate_minutes, "your estimate"
    ca = _canvas(db, a)
    m = estimate_minutes(a.kind, ca.points_possible if ca else None)
    if a.difficulty:
        m = int(m * {1: 0.7, 2: 0.85, 3: 1.0, 4: 1.25, 5: 1.5}[a.difficulty])
    return m, "estimated from type" + (" and points" if ca and ca.points_possible else "") + (
        " and difficulty" if a.difficulty else "")


def analyze(db: Session, a: Assignment, tz: ZoneInfo) -> dict:
    ca = _canvas(db, a)
    minutes, basis = estimate(db, a)
    steps = list(a.milestones)
    total = sum(m.minutes for m in steps)
    done = sum(m.minutes for m in steps if m.done)
    now = utcnow()
    return {
        "assignment_id": a.id, "title": a.title, "course": a.course_name, "type": a.kind,
        "due": actx.when(a.due_at, tz), "days_left": round((a.due_at - now).total_seconds() / 86400, 1)
        if a.due_at and a.due_at > now else None, "completed": a.completed,
        "instructions": (a.description or "")[:3000] or None,
        "rubric": ca.rubric if ca else None, "points": ca.points_possible if ca else None,
        "submission": ca.submission_types if ca else None, "materials": a.materials,
        "estimated_work": f"{minutes // 60} h {minutes % 60} min ({basis})", "estimated_minutes": minutes,
        "difficulty": a.difficulty,
        "steps": [step_out(m, tz) for m in steps],
        **({"progress_percent": round(100 * done / total), "remaining_minutes": total - done} if steps else {}),
        "behind_schedule": [m.title for m in steps if not m.done and m.due_at and m.due_at < now],
        "source": "Canvas" if ca else "School page",
    }


def step_out(m: Milestone, tz: ZoneInfo) -> dict:
    return {"milestone_id": m.id, "step": m.ordinal + 1, "title": m.title, "minutes": m.minutes,
            "due": actx.when(m.due_at, tz), "done": m.done, **({"detail": m.detail} if m.detail else {}),
            **({"after_steps": [d + 1 for d in m.depends_on]} if m.depends_on else {})}


TEMPLATES = {
    "exam": ["Collect the exam topics from the syllabus and announcements", "Review lecture notes topic by topic",
             "Make or review flashcards for key terms and formulas", "Do a practice quiz under timed conditions",
             "Re-study the topics you got wrong", "Final light review the day before"],
    "quiz": ["Review the material the quiz covers", "Practice a few questions", "Quick final review"],
    "project": ["Re-read the requirements and rubric", "Plan the approach and outline", "Research / gather data",
                "Build the main part", "Write it up", "Review against the rubric", "Polish and submit"],
    "assignment": ["Read the instructions and note what's required", "Do the main work", "Check your work",
                   "Submit"],
}
STEP_PROMPT = (
    "You break a university assignment into concrete steps based ONLY on its instructions and rubric. Use the "
    "assignment's own requirements (sections, questions, deliverables); don't use a generic plan. 3-10 steps, in "
    "order. Each step: short imperative title (max 12 words), one-sentence detail, minutes (realistic), and "
    "depends_on = list of earlier step numbers it needs (1-based, may be empty). The total should be close to the "
    'estimated work. JSON: {"steps": [{"title": "...", "detail": "...", "minutes": 60, "depends_on": []}]}')


def _validate_steps(obj) -> list[dict]:
    steps = obj.get("steps") if isinstance(obj, dict) else obj
    if not isinstance(steps, list) or not 2 <= len(steps) <= 12:
        raise ValueError("need 2-12 steps")
    out = []
    for i, s in enumerate(steps):
        title = str(s.get("title") or "").strip()
        minutes = int(float(s.get("minutes") or 0))
        if not title or not 5 <= minutes <= 900:
            raise ValueError(f"step {i + 1} needs a title and 5-900 minutes")
        deps = [int(d) - 1 for d in (s.get("depends_on") or []) if str(d).isdigit() and 0 < int(d) <= i]
        out.append({"title": title[:300], "detail": (str(s.get("detail") or "").strip() or None), "minutes": minutes,
                    "depends_on": deps})
    return out


async def draft(db: Session, a: Assignment, tz: ZoneInfo) -> dict:
    from app.academic import llm
    info = analyze(db, a, tz)
    if info["instructions"] or info["rubric"]:
        prompt = "\n".join([f"Assignment: {a.title} ({a.course_name}), type {a.kind}",
                            f"Estimated work: {info['estimated_work']}",
                            f"Submission: {info['submission']}" if info["submission"] else "",
                            f"Points: {info['points']}" if info["points"] else "",
                            f"Instructions:\n{info['instructions'] or '(none)'}",
                            f"Rubric: {info['rubric']}" if info["rubric"] else ""])
        steps = await llm.generate_json(STEP_PROMPT, prompt, validate=_validate_steps)
        source, note = "ai", "Steps are based on the assignment's instructions" + (" and rubric." if info["rubric"]
                                                                                  else ".")
    else:
        titles = TEMPLATES.get(a.kind, TEMPLATES["assignment"])
        each = max(15, info["estimated_minutes"] // len(titles))
        steps = [{"title": t, "detail": None, "minutes": each, "depends_on": [i - 1] if i else []}
                 for i, t in enumerate(titles)]
        source, note = "template", ("This assignment has no instructions in proto_1 or Canvas, so these are general "
                                    f"steps for a {a.kind}. Edit them to match the real task.")
    steps = schedule_steps(steps, a.due_at, utcnow(), tz)
    did = uuid.uuid4().hex[:8]
    _put_drafts(db, {**_drafts(db), did: {"assignment_id": a.id, "source": source, "steps": [
        {**x, "due_at": x["due_at"].isoformat() if x["due_at"] else None} for x in steps]}})
    return {"draft_id": did, "assignment": a.title, "course": a.course_name, "note": note,
            "steps": [{"step": i + 1, **{k: v for k, v in s.items() if k != "due_at"},
                       "due": actx.when(s["due_at"], tz)} for i, s in enumerate(steps)],
            "total": f"{sum(s['minutes'] for s in steps) // 60} h {sum(s['minutes'] for s in steps) % 60} min",
            "next": "Show the steps; if the user agrees, call save_assignment_steps with this draft_id."}


def schedule_steps(steps: list[dict], due: datetime | None, now: datetime, tz: ZoneInfo) -> list[dict]:
    """Give each step a deadline, spread over the time left by minutes, leaving a buffer before the real one."""
    if not due or due <= now:
        return [{**s, "due_at": None} for s in steps]
    span = due - now
    buffer = min(span * 0.1, timedelta(days=1))
    usable = span - buffer
    total = sum(s["minutes"] for s in steps) or 1
    out, done = [], 0
    for s in steps:
        done += s["minutes"]
        out.append({**s, "due_at": now + usable * (done / total)})
    return out


def get_draft(db: Session, draft_id: str) -> dict:
    d = _drafts(db).get(draft_id)
    if d is None:
        raise LookupError("That breakdown draft has expired. Ask for the breakdown again.")
    return d


def save(db: Session, draft_id: str) -> list[Milestone]:
    d = get_draft(db, draft_id)
    a = db.get(Assignment, d["assignment_id"])
    if a is None:
        raise LookupError("That assignment no longer exists.")
    for m in list(a.milestones):
        if not m.done:
            db.delete(m)  # replaced by the new plan; finished steps stay
    keep = [m for m in a.milestones if m.done]
    db.flush()
    start = len(keep)
    rows = []
    for i, s in enumerate(d["steps"]):
        m = Milestone(assignment_id=a.id, ordinal=start + i, title=s["title"], detail=s.get("detail"),
                      minutes=s["minutes"], due_at=datetime.fromisoformat(s["due_at"]) if s.get("due_at") else None,
                      depends_on=[start + x for x in s.get("depends_on") or []] or None, source=d["source"])
        db.add(m)
        rows.append(m)
    drafts = _drafts(db)
    drafts.pop(draft_id, None)
    _put_drafts(db, drafts)
    return rows


def find_step(a: Assignment, text: str) -> Milestone:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in
             {"the", "and", "finished", "done", "with", "section", "part", "step", "completed", "have"}]
    scored = sorted(((sum(1 for w in words if w[:5] in (m.title + " " + (m.detail or "")).lower()), m)
                     for m in a.milestones if not m.done), key=lambda x: (-x[0], x[1].ordinal))
    if not scored or scored[0][0] == 0:
        raise LookupError(f"No unfinished step of '{a.title}' matches '{text}'. Steps: "
                          + "; ".join(m.title for m in a.milestones if not m.done))
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        raise LookupError("Several steps match: " + "; ".join(m.title for _, m in scored[:4]) + ". Which one?")
    return scored[0][1]


def set_done(db: Session, m: Milestone, done: bool = True) -> dict:
    m.done, m.done_at = done, utcnow() if done else None
    a = m.assignment
    db.commit()
    total = sum(x.minutes for x in a.milestones)
    finished = sum(x.minutes for x in a.milestones if x.done)
    return {"assignment": a.title, "step": m.title, "done": done,
            "progress_percent": round(100 * finished / total) if total else None,
            "all_steps_done": all(x.done for x in a.milestones)}


def workload(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    """Remaining work across open assignments (step minutes where planned, otherwise estimates)."""
    now = now or utcnow()
    rows = []
    for a in db.scalars(select(Assignment).join(Course).where(Assignment.completed.is_(False),
                                                              Course.archived.is_(False))):
        if a.milestones:
            remaining = sum(m.minutes for m in a.milestones if not m.done)
            basis = "steps"
        else:
            remaining, basis = estimate(db, a)
        behind = [m.title for m in a.milestones if not m.done and m.due_at and m.due_at < now]
        rows.append({"assignment_id": a.id, "title": a.title, "course": a.course_name, "due": actx.when(a.due_at, tz),
                     "remaining_minutes": remaining, "basis": basis, **({"behind_on": behind} if behind else {}),
                     "_due": a.due_at})
    rows.sort(key=lambda r: (r["_due"] is None, r["_due"] or now))
    for r in rows:
        r.pop("_due")
    return {"assignments": rows, "total_remaining_hours": round(sum(r["remaining_minutes"] for r in rows) / 60, 1),
            "behind_schedule": [r["title"] for r in rows if r.get("behind_on")]}
