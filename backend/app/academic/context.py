"""Course lookup and the small context bundle the AI gets for one course (only what a question is about)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AcademicDocument, Assignment, Course, Flashcard, SyllabusFact, utcnow

_FILLER = {"course", "class", "my", "the", "for", "in", "of", "and"}


class CourseNotFound(LookupError):
    pass


def courses(db: Session, include_archived: bool = False) -> list[Course]:
    q = select(Course).order_by(Course.archived, Course.name)
    if not include_archived:
        q = q.where(Course.archived.is_(False))
    return list(db.scalars(q))


def find_course(db: Session, ref: str | int | None) -> Course:
    """School course by id or by (part of) its name: 'finance', 'ACCT 201', 'corporate finance'."""
    rows = courses(db, include_archived=True)
    if ref is None or str(ref).strip() == "":
        raise CourseNotFound("Which course? " + _names(rows))
    s = str(ref).strip()
    if s.isdigit():
        c = db.get(Course, int(s))
        if c:
            return c
    low = s.lower()
    exact = [c for c in rows if c.name.lower() == low]
    if exact:
        return exact[0]
    words = [w for w in re.findall(r"[a-z0-9]+", low) if w not in _FILLER]
    scored = []
    for c in rows:
        hay = c.name.lower()
        tokens = set(re.findall(r"[a-z0-9]+", hay))
        score = sum(2 if w in tokens else 1 for w in words if w[:5] in hay)
        if score:
            scored.append((score, not c.archived, c))
    scored.sort(key=lambda x: (-x[0], not x[1]))
    if scored and (len(scored) == 1 or scored[0][:2] != scored[1][:2]):
        return scored[0][2]
    if scored:
        raise CourseNotFound(f"'{s}' matches several courses: " + ", ".join(x[2].name for x in scored[:6])
                             + ". Which one?")
    raise CourseNotFound(f"No course matches '{s}'. " + _names(rows))


def _names(rows: list[Course]) -> str:
    active = [c.name for c in rows if not c.archived]
    return ("Courses: " + "; ".join(active)) if active else "No courses yet."


def when(dt: datetime | None, tz: ZoneInfo) -> str | None:
    return dt.astimezone(tz).strftime("%a %b %-d, %H:%M") if dt else None


def course_bundle(db: Session, course: Course, tz: ZoneInfo, now: datetime | None = None) -> dict:
    now = now or utcnow()
    open_work = [a for a in course.assignments if not a.completed]
    upcoming = sorted((a for a in open_work if a.due_at and a.due_at >= now), key=lambda a: a.due_at)
    overdue = [a for a in open_work if a.due_at and a.due_at < now]
    facts = list(db.scalars(select(SyllabusFact).where(SyllabusFact.course_id == course.id,
                                                       SyllabusFact.superseded.is_(False))
                            .order_by(SyllabusFact.category)))
    docs = list(db.scalars(select(AcademicDocument).where(AcademicDocument.course_id == course.id)
                           .order_by(AcademicDocument.created_at.desc()).limit(8)))
    due_cards = db.scalar(select(func.count()).select_from(Flashcard).where(
        Flashcard.course_id == course.id, Flashcard.due_at <= now, Flashcard.suspended.is_(False))) or 0

    def row(a: Assignment) -> dict:
        steps = a.milestones
        return {"assignment_id": a.id, "title": a.title, "type": a.kind, "due": when(a.due_at, tz),
                **({"progress": f"{sum(1 for m in steps if m.done)}/{len(steps)} steps"} if steps else {})}
    return {
        "course_id": course.id, "name": course.name, "professor": course.professor, "semester": course.semester,
        "credits": course.credits, "from_canvas": bool(course.canvas_course_id),
        "class_times": [f"{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][m['weekday']]} {m['start']}–{m['end']}"
                        for m in course.schedule or []],
        "upcoming": [row(a) for a in upcoming[:6]],
        "overdue": [row(a) for a in overdue[:5]],
        "next_exam": next((row(a) for a in upcoming if a.kind == "exam"), None),
        "syllabus_facts": [{"category": f.category, "label": f.label, "value": f.value[:160],
                            "verified": f.verified} for f in facts[:12]],
        "documents": [{"document_id": d.id, "title": d.title, "category": d.category} for d in docs],
        "flashcards_due": due_cards,
    }


def upcoming_work(db: Session, now: datetime, days: int) -> list[Assignment]:
    return list(db.scalars(select(Assignment).join(Course).where(
        Assignment.completed.is_(False), Course.archived.is_(False), Assignment.due_at.is_not(None),
        Assignment.due_at >= now, Assignment.due_at <= now + timedelta(days=days)).order_by(Assignment.due_at)))


def overdue_work(db: Session, now: datetime) -> list[Assignment]:
    return list(db.scalars(select(Assignment).join(Course).where(
        Assignment.completed.is_(False), Course.archived.is_(False), Assignment.due_at.is_not(None),
        Assignment.due_at < now).order_by(Assignment.due_at)))
