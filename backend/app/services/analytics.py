"""Weekly productivity numbers: used by the dashboard's Insights and by the AI's weekly report."""

from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, HabitFrequency, Task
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


def week_report(db: Session, offset_weeks: int = 0) -> WeekReport:
    tz = user_tz(db)
    today = local_today(tz)
    ws = settings_svc.get_general(db).week_start
    start = habits_svc.week_start(today, ws) - timedelta(weeks=offset_weeks)
    end = start + timedelta(days=6)
    s, _ = day_bounds(start, tz)
    _, e = day_bounds(end, tz)
    prev_s, _ = day_bounds(start - timedelta(days=7), tz)

    tasks = list(db.scalars(select(Task)))
    done = [t for t in tasks if t.completed_at and s <= t.completed_at < e]
    schedule = schedule_svc.get_schedule(db, s, e, tz)
    by_cat: dict[str, int] = {}
    for it in schedule:
        mins = int((it.end_at - it.start_at).total_seconds() // 60)
        by_cat[it.category or "other"] = by_cat.get(it.category or "other", 0) + mins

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
            scheduled_minutes=sum(int((it.end_at - it.start_at).total_seconds() // 60) for it in schedule
                                  if ds <= it.start_at < de)))
    total = sum(x.habits_total for x in days)
    ranked = sorted(((per_habit.get(h.name, 0), h.name) for h in habits), reverse=True)
    return WeekReport(
        start=start, end=end, days=days, minutes_by_category=by_cat,
        tasks_completed=len(done), tasks_created=sum(1 for t in tasks if s <= t.created_at < e),
        tasks_overdue_now=sum(1 for t in tasks if t.status.value != "completed" and t.due_at and t.due_at < e
                              and t.due_at < day_bounds(today, tz)[0]),
        assignments_completed=sum(1 for a in db.scalars(select(Assignment).where(Assignment.completed.is_(True)))
                                  if s <= a.updated_at < e),
        habit_completion_rate=round(sum(x.habits_done for x in days) / total, 3) if total else 0.0,
        best_habit=ranked[0][1] if ranked and ranked[0][0] > 0 else None,
        habit_to_focus_on=ranked[-1][1] if len(ranked) > 1 and ranked[-1][0] < ranked[0][0] else None,
        previous_week_tasks_completed=sum(1 for t in tasks if t.completed_at and prev_s <= t.completed_at < s))
