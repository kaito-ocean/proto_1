"""Weekly productivity numbers: used by the dashboard's Insights and by the AI's weekly report."""

from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, HabitFrequency, Task
from app.services import academic_filter
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import settings as settings_svc
from app.services.common import day_bounds, local_today, user_tz


class DayStat(BaseModel):
    day: date
    tasks_completed: int
    habits_done: int
    habits_total: int
    scheduled_minutes: int


class WeekReport(BaseModel):
    start: date
    end: date
    days: list[DayStat]
    minutes_by_category: dict[str, int]
    tasks_completed: int
    tasks_created: int
    tasks_overdue_now: int
    assignments_completed: int
    habit_completion_rate: float  # 0..1 across daily habits
    best_habit: str | None
    habit_to_focus_on: str | None
    previous_week_tasks_completed: int


def week_report(db: Session, offset_weeks: int = 0, hide_academic: bool = False) -> WeekReport:
    """hide_academic (Dashboard): classes and Canvas items count only as anonymous "busy" time; course tasks and
    assignments are left out."""
    tz = user_tz(db)
    today = local_today(tz)
    ws = settings_svc.get_general(db).week_start
    start = habits_svc.week_start(today, ws) - timedelta(weeks=offset_weeks)
    end = start + timedelta(days=6)
    s, _ = day_bounds(start, tz)
    _, e = day_bounds(end, tz)
    prev_s, _ = day_bounds(start - timedelta(days=7), tz)

    tasks = list(db.scalars(select(Task)))
    if hide_academic:
        tasks = academic_filter.non_academic_tasks(tasks)
    done = [t for t in tasks if t.completed_at and s <= t.completed_at < e]
    # Busy time only: all-day and "show as free" items don't count, and anything crossing midnight
    # (e.g. sleep 23:00–06:30) is split between the days it covers instead of counted on its start day.
    raw = schedule_svc.get_schedule(db, s, e, tz)
    if hide_academic:
        raw = academic_filter.anonymize(raw, db)
    schedule = [it for it in raw if not it.all_day and not it.transparent]

    def minutes_within(it, lo, hi) -> int:
        a, b = max(it.start_at, lo), min(it.end_at, hi)
        return max(0, int((b - a).total_seconds() // 60))

    by_cat: dict[str, int] = {}
    for it in schedule:
        # Local items keep their category key (study, gym, …); Google events are grouped by calendar.
        label = it.calendar_name if it.kind == "google" and it.calendar_name else (it.category or "other")
        by_cat[label] = by_cat.get(label, 0) + minutes_within(it, s, e)

    habits = [h for h in habits_svc.list_habits(db) if h.frequency == HabitFrequency.daily]
    per_habit: dict[str, int] = {}
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        ds, de = day_bounds(d, tz)
        active = [h for h in habits if h.created_at.astimezone(tz).date() <= d]
        done_count = 0
        for h in active:
            if any(habits_svc.is_done(h, l) for l in habits_svc.logs_between(db, h.id, d, d)):
                done_count += 1
                per_habit[h.name] = per_habit.get(h.name, 0) + 1
        days.append(DayStat(
            day=d, tasks_completed=sum(1 for t in done if ds <= t.completed_at < de),
            habits_done=done_count if d <= today else 0, habits_total=len(active) if d <= today else 0,
            scheduled_minutes=sum(minutes_within(it, ds, de) for it in schedule)))
    total = sum(x.habits_total for x in days)
    ranked = sorted(((per_habit.get(h.name, 0), h.name) for h in habits), reverse=True)
    return WeekReport(
        start=start, end=end, days=days, minutes_by_category=by_cat,
        tasks_completed=len(done), tasks_created=sum(1 for t in tasks if s <= t.created_at < e),
        tasks_overdue_now=sum(1 for t in tasks if t.status.value != "completed" and t.due_at and t.due_at < e
                              and t.due_at < day_bounds(today, tz)[0]),
        # Completed work that was due this week (counting by "last updated" also counted Canvas imports).
        assignments_completed=0 if hide_academic else sum(1 for a in db.scalars(select(Assignment).where(Assignment.completed.is_(True)))
                                  if a.due_at and s <= a.due_at < e),
        habit_completion_rate=round(sum(x.habits_done for x in days) / total, 3) if total else 0.0,
        best_habit=ranked[0][1] if ranked and ranked[0][0] > 0 else None,
        habit_to_focus_on=ranked[-1][1] if len(ranked) > 1 and ranked[-1][0] < ranked[0][0] else None,
        previous_week_tasks_completed=sum(1 for t in tasks if t.completed_at and prev_s <= t.completed_at < s))


class TimeSlice(BaseModel):
    label: str
    minutes: int
    kind: str  # event | class | other | free


class DaySlice(BaseModel):
    day: date
    label: str
    minutes: int


class TimeBreakdown(BaseModel):
    period: str
    start: date
    end: date
    total_minutes: int
    busy_minutes: int
    free_minutes: int
    slices: list[TimeSlice]
    by_day: list[DaySlice] = []   # minutes per day per slice label (week view), free time excluded


def time_breakdown(db: Session, period: str = "today", top: int = 6, hide_academic: bool = False,
                   start: date | None = None, end: date | None = None) -> TimeBreakdown:
    """Where the time goes, by what you were doing: each event title (e.g. "Sleep Time") or Classes, the rest as
    "Other events", plus free time (hours with nothing scheduled). All-day and "free" events don't count.
    Overlapping events are counted once each in their own slice, but free time is from the real gaps."""
    tz = user_tz(db)
    today = local_today(tz)
    if start is not None and end is not None:
        period = "range"
    elif period == "week":
        start = habits_svc.week_start(today, settings_svc.get_general(db).week_start)
        end = start + timedelta(days=6)
    else:
        period, start, end = "today", today, today
    s, _ = day_bounds(start, tz)
    _, e = day_bounds(end, tz)
    raw = schedule_svc.get_schedule(db, s, e, tz)
    if hide_academic:  # Dashboard: classes and Canvas items become one anonymous "Busy" slice
        raw = academic_filter.anonymize(raw, db)
    items = [it for it in raw if not it.all_day and not it.transparent]

    def clip(it):
        return max(it.start_at, s), min(it.end_at, e)

    by_label: dict[str, int] = {}
    kinds: dict[str, str] = {}
    names: dict[str, str] = {}
    for it in items:
        a, b = clip(it)
        mins = max(0, int((b - a).total_seconds() // 60))
        if not mins:
            continue
        if it.kind == "class":
            key, kind, name = "classes", "class", "Classes"
        elif it.category == academic_filter.BUSY_CATEGORY and it.title == academic_filter.BUSY_TITLE:
            key, kind, name = "busy", "busy", academic_filter.BUSY_TITLE
        else:
            name = " ".join((it.title or "Untitled").split())
            key, kind = name.lower(), "event"
        by_label[key] = by_label.get(key, 0) + mins
        kinds[key] = kind
        names.setdefault(key, name)
    # Busy time = union of the intervals (overlaps not double counted).
    spans = sorted(clip(it) for it in items)
    busy, cur_a, cur_b = 0, None, None
    for a, b in spans:
        if b <= a:
            continue
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                busy += int((cur_b - cur_a).total_seconds() // 60)
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        busy += int((cur_b - cur_a).total_seconds() // 60)
    total = int((e - s).total_seconds() // 60)
    ranked = sorted(by_label.items(), key=lambda kv: kv[1], reverse=True)
    slices = [TimeSlice(label=names[k], minutes=m, kind=kinds[k]) for k, m in ranked[:top]]
    rest = sum(m for _, m in ranked[top:])
    if rest:
        slices.append(TimeSlice(label="Other events", minutes=rest, kind="other"))
    free = max(0, total - busy)
    slices.append(TimeSlice(label="Free time", minutes=free, kind="free"))
    shown = {k for k, _ in ranked[:top]}
    by_day: list[DaySlice] = []
    d = start
    while d <= end:
        ds, de = day_bounds(d, tz)
        per: dict[str, int] = {}
        for it in items:
            a, b = max(it.start_at, ds), min(it.end_at, de)
            mins = max(0, int((b - a).total_seconds() // 60))
            if not mins:
                continue
            key = "classes" if it.kind == "class" else " ".join((it.title or "Untitled").split()).lower()
            label = names.get(key, "Other events") if key in shown else "Other events"
            per[label] = per.get(label, 0) + mins
        by_day += [DaySlice(day=d, label=lab, minutes=m) for lab, m in per.items()]
        d += timedelta(days=1)
    return TimeBreakdown(period=period, start=start, end=end, total_minutes=total, busy_minutes=busy,
                         free_minutes=free, slices=slices, by_day=by_day)
