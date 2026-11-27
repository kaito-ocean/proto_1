"""Central Academic Manager: the one place that combines modules for a request.

The assistant tools, Telegram commands and the Mac app call these functions; each returns a small structured
result (never raw Canvas JSON or whole documents). Modules don't import this file, so there are no import cycles.
Expensive views are cached for a minute (`_cache`), so one question that needs the same view twice doesn't
recompute it.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.academic import context as ctx
from app.db.models import Assignment, Course, Flashcard, StudySession, utcnow
from app.services.common import day_bounds

_cache: dict[str, tuple[float, object]] = {}
CACHE_SECONDS = 60


def cached(key: str, fn):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = fn()
    _cache[key] = (time.monotonic(), value)
    return value


def invalidate() -> None:
    _cache.clear()


def _row(a: Assignment, tz: ZoneInfo, now: datetime) -> dict:
    steps = a.milestones
    out = {"assignment_id": a.id, "course": a.course_name, "title": a.title, "type": a.kind,
           "due": ctx.when(a.due_at, tz)}
    if a.due_at and a.due_at >= now:
        out["days_left"] = round((a.due_at - now).total_seconds() / 86400, 1)
    if steps:
        done = sum(1 for m in steps if m.done)
        out["progress"] = f"{done}/{len(steps)} steps ({round(100 * done / len(steps))}%)"
    return out


def study_minutes(db: Session, start: datetime, end: datetime) -> int:
    rows = db.scalars(select(StudySession).where(StudySession.status == "done", StudySession.start_at >= start,
                                                 StudySession.start_at < end))
    return sum(r.minutes_done or int((r.end_at - r.start_at).total_seconds() // 60) for r in rows)


def study_minutes_course(db: Session, course_id: int, start: datetime, end: datetime) -> int:
    rows = db.scalars(select(StudySession).where(StudySession.status == "done", StudySession.course_id == course_id,
                                                 StudySession.start_at >= start, StudySession.start_at < end))
    return sum(r.minutes_done or int((r.end_at - r.start_at).total_seconds() // 60) for r in rows)


def status(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    """The whole academic picture in a few lines: courses, workload, exams, overdue, reviews, study time."""
    now = now or utcnow()
    week = ctx.upcoming_work(db, now, 7)
    exams = [a for a in ctx.upcoming_work(db, now, 21) if a.kind == "exam"]
    overdue = ctx.overdue_work(db, now)
    cards_due = db.scalar(select(func.count()).select_from(Flashcard).where(
        Flashcard.due_at <= now, Flashcard.suspended.is_(False))) or 0
    local = now.astimezone(tz)
    week_start = day_bounds(local.date() - timedelta(days=local.weekday()), tz)[0]
    planned = db.scalar(select(func.count()).select_from(StudySession).where(
        StudySession.status == "scheduled", StudySession.start_at >= now)) or 0
    per_course: dict[str, int] = {}
    for a in week:
        per_course[a.course_name or "?"] = per_course.get(a.course_name or "?", 0) + 1
    return {
        "active_courses": [c.name for c in ctx.courses(db)],
        "due_next_7_days": len(week), "per_course_next_7_days": per_course,
        "overdue": [_row(a, tz, now) for a in overdue[:8]],
        "exams_next_3_weeks": [_row(a, tz, now) for a in exams[:6]],
        "flashcards_due": cards_due,
        "study_hours_this_week": round(study_minutes(db, week_start, now) / 60, 1),
        "planned_study_sessions": planned,
    }


def day_view(db: Session, tz: ZoneInfo, day_offset: int = 0, now: datetime | None = None) -> dict:
    """Classes/events, deadlines and planned study sessions for one day."""
    from app.services import schedule as schedule_svc
    now = now or utcnow()
    day = now.astimezone(tz).date() + timedelta(days=day_offset)
    s, e = day_bounds(day, tz)
    items = [i for i in schedule_svc.get_schedule(db, s, e, tz) if not i.all_day]
    due = list(db.scalars(select(Assignment).join(Course).where(
        Assignment.completed.is_(False), Course.archived.is_(False), Assignment.due_at >= s, Assignment.due_at < e)
        .order_by(Assignment.due_at)))
    sessions = list(db.scalars(select(StudySession).where(StudySession.start_at >= s, StudySession.start_at < e,
                                                          StudySession.status.in_(("scheduled", "proposed")))
                               .order_by(StudySession.start_at)))
    return {
        "date": day.strftime("%A, %B %-d"),
        "schedule": [f"{i.start_at.astimezone(tz):%H:%M}–{i.end_at.astimezone(tz):%H:%M} {i.title}"
                     + (f" ({i.location})" if i.location else "") for i in items],
        "deadlines": [_row(a, tz, now) for a in due],
        "study_sessions": [{"session_id": x.id, "title": x.title, "status": x.status,
                            "when": f"{x.start_at.astimezone(tz):%H:%M}–{x.end_at.astimezone(tz):%H:%M}"}
                           for x in sessions],
    }


def week_view(db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    now = now or utcnow()
    work = ctx.upcoming_work(db, now, 7)
    by_day: dict[str, list] = {}
    for a in work:
        by_day.setdefault(a.due_at.astimezone(tz).strftime("%a %b %-d"), []).append(_row(a, tz, now))
    return {"deadlines_by_day": by_day, "count": len(work),
            "overdue": [_row(a, tz, now) for a in ctx.overdue_work(db, now)[:8]]}


def course_info(db: Session, ref: str | int, tz: ZoneInfo) -> dict:
    c = ctx.find_course(db, ref)
    return ctx.course_bundle(db, c, tz)


# ---------- after a Canvas sync ----------

AFTER_SYNC: list = []  # functions (db) -> dict, registered by modules that derive data from Canvas


def after_canvas_sync(db: Session) -> dict:
    """Run every registered follow-up (syllabus facts, grades …). One failing doesn't stop the others."""
    import logging
    out = {}
    for fn in AFTER_SYNC:
        try:
            out[fn.__name__] = fn(db)
        except Exception:
            db.rollback()
            logging.getLogger(__name__).exception("After-sync step %s failed", fn.__name__)
            out[fn.__name__] = "failed"
    invalidate()
    return out
