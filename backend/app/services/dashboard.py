"""Today at a glance. Also the basis for the AI's get_daily_summary tool (Phase 6)."""

from datetime import timedelta

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import Priority, Task, TaskStatus
from app.schemas.habits import HabitStats
from app.schemas.school import AssignmentOut
from app.schemas.schedule import ScheduleItem
from app.schemas.tasks import TaskOut
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import school as school_svc
from app.services import settings as settings_svc
from app.services import tasks as tasks_svc
from app.services.common import day_bounds, local_today, user_tz
from app.db.models import utcnow


class FreeSlot(BaseModel):
    start_at: str
    end_at: str
    minutes: int


class HabitToday(BaseModel):
    id: int
    name: str
    frequency: str
    target_per_period: int
    target_value: float | None
    unit: str | None
    stats: HabitStats


class TaskCounts(BaseModel):
    open: int
    overdue: int
    due_today: int
    completed_this_week: int


class TodaySummary(BaseModel):
    date: str
    timezone: str
    schedule: list[ScheduleItem]
    free_slots: list[FreeSlot]
    task_counts: TaskCounts
    attention: list[TaskOut]
    assignments: list[AssignmentOut]
    habits: list[HabitToday]


_RANK = {Priority.low: 0, Priority.medium: 1, Priority.high: 2, Priority.urgent: 3}


def needs_attention(tasks: list[Task], now, limit: int = 7) -> list[Task]:
    soon = now + timedelta(hours=48)
    picked = [t for t in tasks if t.status != TaskStatus.completed and (
        (t.due_at and t.due_at < soon) or _RANK[t.priority] >= _RANK[Priority.high])]
    picked.sort(key=lambda t: (t.due_at is None, t.due_at or now, -_RANK[t.priority]))
    return picked[:limit]


def today_summary(db: Session) -> TodaySummary:
    tz = user_tz(db)
    general = settings_svc.get_general(db)
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    now = utcnow()

    schedule = schedule_svc.get_schedule(db, start, end, tz)
    slots = [FreeSlot(start_at=s.isoformat(), end_at=e.isoformat(), minutes=int((e - s).total_seconds() // 60))
             for s, e in schedule_svc.free_slots(schedule, today, tz) if e > now]

    all_tasks = tasks_svc.list_tasks(db, limit=1000)
    open_tasks = [t for t in all_tasks if t.status != TaskStatus.completed]
    week_start_day = habits_svc.week_start(today, general.week_start)
    ws, _ = day_bounds(week_start_day, tz)
    counts = TaskCounts(
        open=len(open_tasks),
        overdue=sum(1 for t in open_tasks if t.due_at and t.due_at < now),
        due_today=sum(1 for t in open_tasks if t.due_at and start <= t.due_at < end),
        completed_this_week=sum(1 for t in all_tasks if t.completed_at and t.completed_at >= ws),
    )

    upcoming = school_svc.list_assignments(db, completed=False, due_before=now + timedelta(days=14))

    habits = []
    for h in habits_svc.list_habits(db):
        logs = habits_svc.logs_between(db, h.id, today - timedelta(days=400), today)
        habits.append(HabitToday(id=h.id, name=h.name, frequency=h.frequency.value,
                                 target_per_period=h.target_per_period, target_value=h.target_value, unit=h.unit,
                                 stats=habits_svc.compute_stats(h, logs, today, general.week_start)))

    return TodaySummary(
        date=today.isoformat(), timezone=general.timezone, schedule=schedule, free_slots=slots, task_counts=counts,
        attention=[TaskOut.model_validate(t) for t in needs_attention(all_tasks, now)],
        assignments=[AssignmentOut.model_validate(a) for a in upcoming[:10]],
        habits=habits)
