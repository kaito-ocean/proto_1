"""Timed habit sessions: start / pause / resume / stop, then record what was achieved.

Only one session is open (running, paused or stopped-but-not-recorded) at a time, across all habits, so two
timers can never run against each other. Timer state lives in the database as timestamps, so it survives
leaving the page, quitting the app and restarting the Mac. A recorded session never checks a habit off by
itself; the user can choose to add its progress to that day's log when saving.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Habit, HabitSession, utcnow
from app.schemas.habits import HabitLogIn, HabitSessionOut, SessionDay, SessionRecord, SessionStats
from app.services import habits as habits_svc
from app.services.common import Invalid, NotFound, get_or_404

OPEN = ("running", "paused", "stopped")


class SessionConflict(Exception):
    """Another session is already open; the API turns it into a 409."""


def out(s: HabitSession) -> HabitSessionOut:
    o = HabitSessionOut.model_validate(s)
    o.habit_name = s.habit.name if s.habit else None
    return o


def active(db: Session) -> HabitSession | None:
    return db.scalar(select(HabitSession).where(HabitSession.status.in_(OPEN)).order_by(HabitSession.id.desc()))


def _get(db: Session, session_id: int) -> HabitSession:
    return get_or_404(db, HabitSession, session_id)


def _bank(s: HabitSession) -> None:
    """Move the running stretch into tracked_seconds."""
    if s.timer_started_at is not None:
        s.tracked_seconds = (s.tracked_seconds or 0) + max(0, int((utcnow() - s.timer_started_at).total_seconds()))
        s.timer_started_at = None


def start(db: Session, habit_id: int) -> HabitSession:
    habit = get_or_404(db, Habit, habit_id)
    current = active(db)
    if current is not None:
        if current.habit_id == habit_id and current.status == "running":
            return current  # pressing Start twice never makes a second timer
        if current.habit_id == habit_id and current.status == "paused":
            return resume(db, current.id)
        name = current.habit.name if current.habit else "another habit"
        verb = "record or discard" if current.status == "stopped" else "stop"
        raise SessionConflict(f"A {name} session is already open; {verb} it first.")
    now = utcnow()
    s = HabitSession(habit_id=habit_id, status="running", started_at=now, timer_started_at=now, tracked_seconds=0,
                     unit=habit.unit)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def pause(db: Session, session_id: int) -> HabitSession:
    s = _get(db, session_id)
    if s.status != "running":
        raise Invalid("Only a running session can be paused")
    _bank(s)
    s.status = "paused"
    db.commit()
    db.refresh(s)
    return s


def resume(db: Session, session_id: int) -> HabitSession:
    s = _get(db, session_id)
    if s.status != "paused":
        raise Invalid("Only a paused session can be resumed")
    s.status, s.timer_started_at = "running", utcnow()
    db.commit()
    db.refresh(s)
    return s


def stop(db: Session, session_id: int) -> HabitSession:
    """Stop the clock. The session waits (status 'stopped') until it's recorded or discarded, even across restarts."""
    s = _get(db, session_id)
    if s.status not in ("running", "paused"):
        raise Invalid("This session isn't running")
    _bank(s)
    s.status, s.ended_at = "stopped", utcnow()
    s.duration_seconds = None  # elapsed comes from tracked_seconds until it's recorded
    db.commit()
    db.refresh(s)
    return s


def _local_day(dt: datetime, tz: ZoneInfo) -> date:
    return dt.astimezone(tz).date()


def record(db: Session, session_id: int, data: SessionRecord, tz: ZoneInfo, today: date) -> HabitSession:
    """Save a stopped session (status → completed), or edit an already recorded one."""
    s = _get(db, session_id)
    if s.status in ("running", "paused"):
        raise Invalid("Stop the timer before recording the session")
    first_save = s.status == "stopped"
    patch = data.model_dump(exclude_unset=True)
    if first_save:
        s.duration_seconds = s.tracked_seconds
    if "duration_seconds" in patch and data.duration_seconds is not None:
        s.duration_seconds = data.duration_seconds
    if "progress" in patch:
        s.progress = data.progress
    if "note" in patch:
        s.note = (data.note or "").strip() or None
    if "started_at" in patch and data.started_at is not None:
        if data.started_at > utcnow():
            raise Invalid("A session can't start in the future")
        if s.ended_at is not None:  # moving the session keeps its wall-clock length
            s.ended_at = data.started_at + (s.ended_at - s.started_at)
        s.started_at = data.started_at
    s.status = "completed"
    habit = s.habit
    if data.add_to_today and s.progress and habit is not None and habit.target_value is not None:
        day = _local_day(s.started_at, tz)
        if day <= today:
            existing = next(iter(habits_svc.logs_between(db, habit.id, day, day)), None)
            total = (existing.value or 0) + s.progress if existing else s.progress
            habits_svc.log_day(db, habit.id, day, HabitLogIn(value=total, note=existing.note if existing else None))
    db.commit()
    db.refresh(s)
    return s


def discard(db: Session, session_id: int) -> None:
    """Delete a session: an open one (stopped by accident) or a recorded log entry. Statistics follow."""
    s = db.get(HabitSession, session_id)
    if s is None:
        raise NotFound(f"Session {session_id} not found")
    db.delete(s)
    db.commit()


def history(db: Session, habit_id: int, limit: int = 50, before_id: int | None = None) -> list[HabitSession]:
    get_or_404(db, Habit, habit_id)
    stmt = select(HabitSession).where(HabitSession.habit_id == habit_id, HabitSession.status == "completed")
    if before_id:
        stmt = stmt.where(HabitSession.id < before_id)
    return list(db.scalars(stmt.order_by(HabitSession.started_at.desc(), HabitSession.id.desc()).limit(limit)))


def _completed(db: Session, habit_id: int) -> list[HabitSession]:
    return list(db.scalars(select(HabitSession).where(HabitSession.habit_id == habit_id,
                                                      HabitSession.status == "completed")))


def stats(db: Session, habit_id: int, tz: ZoneInfo, today: date, week_starts_on: str) -> SessionStats:
    rows = _completed(db, habit_id)
    week = habits_svc.week_start(today, week_starts_on)
    month = today.replace(day=1)

    def total(pred) -> tuple[int, float]:
        sel = [r for r in rows if pred(_local_day(r.started_at, tz))]
        return sum(r.duration_seconds or 0 for r in sel), sum(r.progress or 0 for r in sel)

    secs, prog = total(lambda d: True)
    t = total(lambda d: d == today)
    w = total(lambda d: week <= d <= today)
    m = total(lambda d: month <= d <= today)
    return SessionStats(
        sessions=len(rows), total_seconds=secs, total_progress=round(prog, 2),
        average_seconds=round(secs / len(rows)) if rows else None,
        today_seconds=t[0], today_progress=round(t[1], 2), week_seconds=w[0], week_progress=round(w[1], 2),
        month_seconds=m[0], month_progress=round(m[1], 2),
        last_session_at=max((r.started_at for r in rows), default=None))


def daily(db: Session, habit_id: int, tz: ZoneInfo, start: date, end: date) -> list[SessionDay]:
    get_or_404(db, Habit, habit_id)
    by: dict[date, list[HabitSession]] = {}
    for r in _completed(db, habit_id):
        d = _local_day(r.started_at, tz)
        if start <= d <= end:
            by.setdefault(d, []).append(r)
    out, d = [], start
    while d <= end:
        rs = by.get(d, [])
        out.append(SessionDay(day=d, sessions=len(rs), seconds=sum(r.duration_seconds or 0 for r in rs),
                              progress=round(sum(r.progress or 0 for r in rs), 2)))
        d += timedelta(days=1)
    return out
