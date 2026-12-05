"""DashboardDataService: everything the Dashboard shows, in one response.

A presentation layer over the existing services (tasks, schedule, habits, analytics); it doesn't store anything
itself. All numbers are computed here, deterministically, so the Mac app only draws them.

No academic information: every schedule item, task and weekly number passes through `academic_filter`
(classes and Canvas items become anonymous "Busy" time; course tasks and assignments are left out). The older
`/dashboard/today` summary, used by the AI tools, is unchanged.
"""

from datetime import date, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import TaskStatus, utcnow
from app.schemas.schedule import ScheduleItem
from app.schemas.tasks import TaskOut
from app.services import academic_filter
from app.services import focus as focus_svc
from app.services import analytics
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import settings as settings_svc
from app.services import tasks as tasks_svc
from app.services.common import day_bounds, local_today, user_tz
from app.services.dashboard import FreeSlot, HabitToday, needs_attention


class DashboardTaskCounts(BaseModel):
    open: int
    overdue: int            # a date-only task is overdue only once its day has ended
    due_today: int
    completed_today: int
    completed_this_week: int


class DashboardWeek(BaseModel):
    start: date
    end: date
    days: list[analytics.DayStat]
    tasks_completed: int
    tasks_created: int
    previous_week_tasks_completed: int


class DashboardData(BaseModel):
    date: date
    timezone: str
    generated_at: datetime
    schedule: list[ScheduleItem]
    free_slots: list[FreeSlot]
    task_counts: DashboardTaskCounts
    priorities: list[TaskOut]
    habits: list[HabitToday]
    week: DashboardWeek
    focus_today: focus_svc.FocusToday   # real recorded time only


def task_counts(tasks, now: datetime, start: datetime, end: datetime, week_start: datetime) -> DashboardTaskCounts:
    open_tasks = [t for t in tasks if t.status != TaskStatus.completed]
    return DashboardTaskCounts(
        open=len(open_tasks),
        overdue=sum(1 for t in open_tasks if tasks_svc.overdue(t, now)),
        due_today=sum(1 for t in open_tasks if t.due_at and start <= t.due_at < end),
        completed_today=sum(1 for t in tasks if t.completed_at and start <= t.completed_at < end),
        completed_this_week=sum(1 for t in tasks if t.completed_at and t.completed_at >= week_start),
    )


def build(db: Session) -> DashboardData:
    tz = user_tz(db)
    general = settings_svc.get_general(db)
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    now = utcnow()

    schedule = academic_filter.anonymize(schedule_svc.get_schedule(db, start, end, tz))
    slots = [FreeSlot(start_at=s.isoformat(), end_at=e.isoformat(), minutes=int((e - s).total_seconds() // 60))
             for s, e in schedule_svc.free_slots(schedule, today, tz) if e > now]

    tasks = academic_filter.non_academic_tasks(tasks_svc.list_tasks(db, limit=1000))
    ws, _ = day_bounds(habits_svc.week_start(today, general.week_start), tz)

    habits = []
    for h in habits_svc.list_habits(db):
        logs = habits_svc.logs_between(db, h.id, today - timedelta(days=400), today)
        habits.append(HabitToday(id=h.id, name=h.name, frequency=h.frequency.value,
                                 target_per_period=h.target_per_period, target_value=h.target_value, unit=h.unit,
                                 stats=habits_svc.compute_stats(h, logs, today, general.week_start)))

    w = analytics.week_report(db, 0, hide_academic=True)
    return DashboardData(
        date=today, timezone=general.timezone, generated_at=now, schedule=schedule, free_slots=slots,
        task_counts=task_counts(tasks, now, start, end, ws),
        priorities=[TaskOut.model_validate(t) for t in needs_attention(tasks, now)],
        habits=habits,
        week=DashboardWeek(start=w.start, end=w.end, days=w.days, tasks_completed=w.tasks_completed,
                           tasks_created=w.tasks_created, previous_week_tasks_completed=w.previous_week_tasks_completed),
        focus_today=focus_svc.today(db),
    )
