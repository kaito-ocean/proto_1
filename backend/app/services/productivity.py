"""Productivity analytics for the Dashboard (last 7 / 30 / 90 days). Never academic, never estimated.

- Focus: real timer time per day (see services/focus.py). Days before history tracking started are "no data",
  never zero, and the comparison with the previous period is only given when that period is fully known.
- Tasks: completed and added per day come from the tasks themselves (known for any day). "Due" and "carried over"
  come from frozen daily snapshots, so they exist only for days since tracking started.
- Time allocation: the calendar over the period (classes only as anonymous "Busy").
- Workload: the next 7 days' scheduled hours and tasks due.
"""

from __future__ import annotations

from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Task, TaskStatus
from app.services import academic_filter, analytics
from app.services import focus as focus_svc
from app.services import schedule as schedule_svc
from app.services.common import day_bounds, local_today, user_tz

RANGES = (7, 30, 90)


class TaskDay(BaseModel):
    day: date
    completed: int
    created: int
    due: int | None = None            # from snapshots only (None = not known for that day)
    carried_over: int | None = None


class WorkloadDay(BaseModel):
    day: date
    busy_minutes: int
    events: int
    tasks_due: int


class Productivity(BaseModel):
    days: int
    start: date
    end: date
    tracking_since: date
    focus: list[focus_svc.FocusDay]
    focus_total_seconds: int              # tracked days only
    focus_tracked_days: int
    focus_previous_seconds: int | None    # the period before, only if fully tracked
    tasks: list[TaskDay]
    tasks_completed: int
    tasks_created: int
    tasks_completed_previous: int
    snapshot_days: int                    # days with due/carried-over numbers
    tasks_due: int
    tasks_carried_over: int
    on_time_rate: float | None            # share of due tasks done by the end of their due day (snapshot days)
    time: analytics.TimeBreakdown
    workload: list[WorkloadDay]


def busy_minutes(items, s, e) -> int:
    """Minutes covered by busy items within [s, e), overlaps counted once."""
    spans = sorted((max(i.start_at, s), min(i.end_at, e)) for i in items if schedule_svc.is_busy(i))
    total, cur_a, cur_b = 0, None, None
    for a, b in spans:
        if b <= a:
            continue
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                total += int((cur_b - cur_a).total_seconds() // 60)
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        total += int((cur_b - cur_a).total_seconds() // 60)
    return total


def workload(db: Session, tasks: list[Task], today: date, tz, days: int = 7) -> list[WorkloadDay]:
    lo, _ = day_bounds(today, tz)
    _, hi = day_bounds(today + timedelta(days=days - 1), tz)
    items = academic_filter.anonymize(schedule_svc.get_schedule(db, lo, hi, tz), db)
    out = []
    for i in range(days):
        d = today + timedelta(days=i)
        s, e = day_bounds(d, tz)
        day_items = [it for it in items if it.start_at < e and it.end_at > s and not it.all_day]
        out.append(WorkloadDay(
            day=d, busy_minutes=busy_minutes(day_items, s, e),
            events=sum(1 for it in day_items if schedule_svc.is_busy(it) and s <= it.start_at < e),
            tasks_due=sum(1 for t in tasks if t.status != TaskStatus.completed and t.due_at and s <= t.due_at < e)))
    return out


def report(db: Session, days: int) -> Productivity:
    tz = user_tz(db)
    today = local_today(tz)
    start = today - timedelta(days=days - 1)
    prev_start = start - timedelta(days=days)
    focus_svc.snapshot_missing(db)

    fh = focus_svc.days(db, prev_start, today)
    cur = [d for d in fh.days if d.day >= start]
    prev = [d for d in fh.days if d.day < start]
    tracked = [d for d in cur if d.tracked]

    tasks = academic_filter.non_academic_tasks(list(db.scalars(select(Task))))
    snaps = {s.day: s for s in focus_svc.snapshots(db, start, today)}
    tdays = []
    for i in range(days):
        d = start + timedelta(days=i)
        s, e = day_bounds(d, tz)
        snap = snaps.get(d)
        tdays.append(TaskDay(
            day=d,
            completed=sum(1 for t in tasks if t.completed_at and s <= t.completed_at < e),
            created=sum(1 for t in tasks if s <= t.created_at < e),
            due=snap.tasks_due if snap else None, carried_over=snap.tasks_carried_over if snap else None))
    ps, _ = day_bounds(prev_start, tz)
    cs, _ = day_bounds(start, tz)
    due = sum(t.due or 0 for t in tdays)
    carried = sum(t.carried_over or 0 for t in tdays)
    return Productivity(
        days=days, start=start, end=today, tracking_since=fh.tracking_since,
        focus=cur, focus_total_seconds=sum(d.total_seconds for d in tracked), focus_tracked_days=len(tracked),
        focus_previous_seconds=sum(d.total_seconds for d in prev) if prev and all(d.tracked for d in prev) else None,
        tasks=tdays,
        tasks_completed=sum(t.completed for t in tdays), tasks_created=sum(t.created for t in tdays),
        tasks_completed_previous=sum(1 for t in tasks if t.completed_at and ps <= t.completed_at < cs),
        snapshot_days=len(snaps), tasks_due=due, tasks_carried_over=carried,
        on_time_rate=round((due - carried) / due, 3) if due else None,
        time=analytics.time_breakdown(db, hide_academic=True, start=start, end=today),
        workload=workload(db, tasks, today, tz))
