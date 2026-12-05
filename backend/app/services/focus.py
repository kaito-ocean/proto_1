"""Focus-time history: when real, timed work happened, day by day.

Focus time = finished task-timer stretches (FocusSession) + recorded habit-timer sessions (HabitSession, status
"completed"). Nothing is estimated: calendar time is planned, not done, so it never counts; a habit session that's
still running or waiting to be recorded doesn't count until you record it; a running task timer counts once it
stops (the Dashboard shows that a timer is running). Time is split at midnight between the days it covers.

Daily snapshots freeze each finished day's numbers from the day tracking started (`tracking_since`). Days before
that have no snapshot: charts show them as "no data", never as zero.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DailySnapshot, FocusSession, HabitFrequency, HabitSession, Setting, Task
from app.services import academic_filter
from app.services import habits as habits_svc
from app.services.common import day_bounds, local_today, user_tz

TRACKING_KEY = "focus_tracking_since"
MAX_BACKFILL_DAYS = 400


class FocusDay(BaseModel):
    day: date
    task_seconds: int
    habit_seconds: int
    total_seconds: int
    tracked: bool  # False before history tracking started: unknown, not zero


class FocusToday(BaseModel):
    task_seconds: int
    habit_seconds: int
    total_seconds: int
    timer_running: bool          # a task timer or habit session is running now (not counted until it stops)
    running_title: str | None = None


class FocusHistory(BaseModel):
    tracking_since: date
    days: list[FocusDay]


class Snapshot(BaseModel):
    day: date
    tasks_completed: int
    tasks_created: int
    tasks_due: int
    tasks_carried_over: int
    tasks_open_end: int
    task_focus_seconds: int | None
    habit_focus_seconds: int | None
    habits_done: int
    habits_total: int


def tracking_since(db: Session, tz: ZoneInfo | None = None) -> date:
    """The day focus history started being recorded (set once, the first time it's asked for)."""
    row = db.get(Setting, TRACKING_KEY)
    if row and isinstance(row.value, str):
        return date.fromisoformat(row.value)
    today = local_today(tz or user_tz(db))
    if row:
        row.value = today.isoformat()
    else:
        db.add(Setting(key=TRACKING_KEY, value=today.isoformat()))
    db.commit()
    return today


def _overlap(a: datetime, b: datetime, lo: datetime, hi: datetime) -> int:
    return max(0, int((min(b, hi) - max(a, lo)).total_seconds()))


def _intervals(db: Session, lo: datetime, hi: datetime) -> tuple[list[tuple[datetime, datetime]], list[tuple[datetime, datetime]]]:
    """Task stretches and recorded habit sessions that touch [lo, hi)."""
    tasks = [(f.started_at, f.ended_at) for f in db.scalars(
        select(FocusSession).where(FocusSession.ended_at > lo, FocusSession.started_at < hi))]
    habits = []
    for h in db.scalars(select(HabitSession).where(
            HabitSession.status == "completed", HabitSession.started_at < hi,
            HabitSession.started_at >= lo - timedelta(days=1))):
        secs = h.duration_seconds if h.duration_seconds is not None else h.tracked_seconds
        if secs and secs > 0:
            habits.append((h.started_at, h.started_at + timedelta(seconds=secs)))
    return tasks, habits


def days(db: Session, start: date, end: date) -> FocusHistory:
    tz = user_tz(db)
    since = tracking_since(db, tz)
    lo, _ = day_bounds(start, tz)
    _, hi = day_bounds(end, tz)
    tasks, habits = _intervals(db, lo, hi)
    out = []
    d = start
    while d <= end:
        ds, de = day_bounds(d, tz)
        t = sum(_overlap(a, b, ds, de) for a, b in tasks)
        h = sum(_overlap(a, b, ds, de) for a, b in habits)
        # Habit sessions were always recorded with their times, so they're known before tracking_since too;
        # task stretches only exist from then on.
        out.append(FocusDay(day=d, task_seconds=t, habit_seconds=h, total_seconds=t + h, tracked=d >= since))
        d += timedelta(days=1)
    return FocusHistory(tracking_since=since, days=out)


def today(db: Session) -> FocusToday:
    tz = user_tz(db)
    d = local_today(tz)
    f = days(db, d, d).days[0]
    running = db.scalar(select(Task).where(Task.timer_started_at.is_not(None)).limit(1))
    if running is not None and academic_filter.is_academic_task(running, academic_filter.Courses.load(db)):
        title = None  # still running, but the Dashboard never names course tasks
    else:
        title = running.title if running is not None else None
    habit_running = None
    if running is None:
        habit_running = db.scalar(select(HabitSession).where(HabitSession.status == "running").limit(1))
        title = habit_running.habit.name if habit_running is not None and habit_running.habit else None
    return FocusToday(task_seconds=f.task_seconds, habit_seconds=f.habit_seconds, total_seconds=f.total_seconds,
                      timer_running=running is not None or habit_running is not None, running_title=title)


# ---- daily snapshots ----

def compute_snapshot(db: Session, d: date, tz: ZoneInfo) -> Snapshot:
    s, e = day_bounds(d, tz)
    tasks = academic_filter.non_academic_tasks(list(db.scalars(select(Task).where(Task.created_at < e))))

    def open_at_end(t: Task) -> bool:
        return t.completed_at is None or t.completed_at >= e

    due = [t for t in tasks if t.due_at and s <= t.due_at < e]
    f = days(db, d, d).days[0]
    daily = [h for h in habits_svc.list_habits(db)
             if h.frequency == HabitFrequency.daily and h.created_at.astimezone(tz).date() <= d]
    done = sum(1 for h in daily if any(habits_svc.is_done(h, log) for log in habits_svc.logs_between(db, h.id, d, d)))
    return Snapshot(
        day=d,
        tasks_completed=sum(1 for t in tasks if t.completed_at and s <= t.completed_at < e),
        tasks_created=sum(1 for t in tasks if t.created_at >= s),
        tasks_due=len(due),
        tasks_carried_over=sum(1 for t in due if open_at_end(t)),
        tasks_open_end=sum(1 for t in tasks if open_at_end(t)),
        task_focus_seconds=f.task_seconds if f.tracked else None,
        habit_focus_seconds=f.habit_seconds,
        habits_done=done, habits_total=len(daily))


def snapshot_missing(db: Session) -> int:
    """Freeze every finished day since tracking started that has no snapshot yet. Cheap when up to date."""
    tz = user_tz(db)
    since = tracking_since(db, tz)
    yesterday = local_today(tz) - timedelta(days=1)
    if since > yesterday or db.get(DailySnapshot, yesterday) is not None:
        return 0
    have = set(db.scalars(select(DailySnapshot.day).where(DailySnapshot.day >= since)))
    added = 0
    d = max(since, yesterday - timedelta(days=MAX_BACKFILL_DAYS))
    while d <= yesterday:
        if d not in have:
            db.add(DailySnapshot(**compute_snapshot(db, d, tz).model_dump()))
            added += 1
        d += timedelta(days=1)
    db.commit()
    return added


def snapshots(db: Session, start: date, end: date) -> list[Snapshot]:
    rows = db.scalars(select(DailySnapshot).where(DailySnapshot.day >= start, DailySnapshot.day <= end)
                      .order_by(DailySnapshot.day))
    return [Snapshot.model_validate(r, from_attributes=True) for r in rows]
