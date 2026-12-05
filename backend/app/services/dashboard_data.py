"""DashboardDataService: everything the Dashboard shows, in one response.

A presentation layer over the existing services (tasks, schedule, habits, analytics); it doesn't store anything
itself. All numbers are computed here, deterministically, so the Mac app only draws them.

No academic information: every schedule item, task and weekly number passes through `academic_filter`
(classes and Canvas items become anonymous "Busy" time; course tasks and assignments are left out). The older
`/dashboard/today` summary, used by the AI tools, is unchanged.
"""

from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import Goal, Habit, HabitFrequency, Priority, Task, TaskStatus, utcnow
from app.schemas.schedule import ScheduleItem
from app.schemas.tasks import TaskOut
from app.services import academic_filter
from app.services import focus as focus_svc
from app.services import insights as insights_svc
from app.services import analytics
from app.services import habit_sessions as sessions_svc
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import settings as settings_svc
from app.services import task_ai
from app.services import tasks as tasks_svc
from app.services.common import day_bounds, local_today, user_tz
from app.services.dashboard import FreeSlot, HabitToday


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


PriorityKind = Literal["in_progress", "overdue", "due_today", "due_soon", "high", "overlooked"]


class PriorityItem(BaseModel):
    task: TaskOut
    kind: PriorityKind
    reason: str            # short, factual: "Overdue · 2 days", "Due today 5:00 PM", "Urgent", "Untouched for 9 days"


class NextAction(BaseModel):
    task_id: int
    title: str
    reason: str            # why this one, from the task's own facts
    tip: str | None = None  # a free gap today that fits it, from the calendar (None if there isn't one)


class TomorrowPreview(BaseModel):
    date: date
    events: int                      # busy, timed events (classes count, as anonymous "Busy")
    first_event_title: str | None
    first_event_at: datetime | None
    tasks_due: int


class HabitWeek(BaseModel):
    """One habit's week at a glance. Rates count only days since the habit was created (None = not enough history).
    Time is from recorded timer sessions only."""
    id: int
    name: str
    frequency: str
    streak: int
    streak_unit: str
    done_today: bool
    at_risk: bool
    risk: str | None            # e.g. "6-day streak · not done yet today"
    week_done: int
    week_target: int            # daily: days so far this week; weekly: the habit's target
    rate_4w: float | None       # 0..1, last 28 days
    rate_prev_4w: float | None  # 0..1, the 28 days before that
    week_seconds: int           # recorded timer time this week
    week_sessions: int
    week_days: list[str]        # 7 days from the week start: done | missed | today | future


class GoalBrief(BaseModel):
    id: int
    title: str
    percent: int
    target_date: date | None
    days_left: int | None
    behind: bool                # progress is behind an even pace toward the target date


class DashboardData(BaseModel):
    date: date
    timezone: str
    generated_at: datetime
    schedule: list[ScheduleItem]
    free_slots: list[FreeSlot]
    task_counts: DashboardTaskCounts
    priorities: list[PriorityItem]
    next_action: NextAction | None
    tomorrow: TomorrowPreview
    habits: list[HabitToday]
    habit_weeks: list[HabitWeek]
    goals: list[GoalBrief]      # open goals; empty: the Dashboard shows a small "Add a goal" prompt
    week: DashboardWeek
    focus_today: focus_svc.FocusToday   # real recorded time only
    time_today: analytics.TimeBreakdown  # where today's time goes (classes only as anonymous "Busy")
    insights: insights_svc.InsightSet    # today's AI insights if made, else rule-based ones (each with a "why")
    agent_activity: list[insights_svc.AgentActivity]  # the Agent's latest non-academic journal entries


def task_counts(tasks, now: datetime, start: datetime, end: datetime, week_start: datetime) -> DashboardTaskCounts:
    open_tasks = [t for t in tasks if t.status != TaskStatus.completed]
    return DashboardTaskCounts(
        open=len(open_tasks),
        overdue=sum(1 for t in open_tasks if tasks_svc.overdue(t, now)),
        due_today=sum(1 for t in open_tasks if t.due_at and start <= t.due_at < end),
        completed_today=sum(1 for t in tasks if t.completed_at and start <= t.completed_at < end),
        completed_this_week=sum(1 for t in tasks if t.completed_at and t.completed_at >= week_start),
    )


OVERLOOKED_AFTER = timedelta(days=7)
PRIORITY_LIMIT = 6


def _hm(dt: datetime, tz) -> str:
    return dt.astimezone(tz).strftime("%-I:%M %p")


def _span(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{m} min" if not h else f"{h} h" if not m else f"{h} h {m} min"


def classify(t: Task, now: datetime, end_today: datetime, tz) -> tuple[PriorityKind, str] | None:
    """Why a task belongs in Today's priorities, or None if it doesn't. One reason each, most pressing first."""
    if t.status == TaskStatus.in_progress:
        return "in_progress", "In progress"
    if tasks_svc.overdue(t, now):
        days = (now.astimezone(tz).date() - t.due_at.astimezone(tz).date()).days
        return "overdue", "Overdue" + (f" · {days} day{'s' if days != 1 else ''}" if days >= 1 else "")
    if t.due_at and t.due_at < end_today:
        return "due_today", "Due today" + (f" {_hm(t.due_at, tz)}" if t.due_has_time is not False else "")
    if t.due_at and t.due_at < end_today + timedelta(days=1):
        return "due_soon", "Due tomorrow" + (f" {_hm(t.due_at, tz)}" if t.due_has_time is not False else "")
    if t.priority in (Priority.high, Priority.urgent):
        return "high", "Urgent" if t.priority == Priority.urgent else "High priority"
    return None


_KIND_ORDER = {"in_progress": 0, "overdue": 1, "due_today": 2, "due_soon": 3, "high": 4}


def priorities(tasks: list[Task], now: datetime, end_today: datetime, tz) -> list[PriorityItem]:
    """Today's priorities: in progress, overdue, due today, due tomorrow, then high/urgent. Each task once.
    Plus at most one "overlooked" task: high/urgent or with a due date this week, but untouched for a week."""
    open_tasks = [t for t in tasks if t.status != TaskStatus.completed]
    picked = []
    for t in open_tasks:
        c = classify(t, now, end_today, tz)
        if c:
            picked.append((c, t))
    picked.sort(key=lambda ct: (_KIND_ORDER[ct[0][0]], -task_ai.RANK[ct[1].priority], ct[1].due_at or now))
    out = [PriorityItem(task=TaskOut.model_validate(t), kind=k, reason=r) for (k, r), t in picked[:PRIORITY_LIMIT]]
    shown = {i.task.id for i in out}
    stale = [t for t in open_tasks if t.id not in shown and t.updated_at and now - t.updated_at >= OVERLOOKED_AFTER
             and (t.priority in (Priority.high, Priority.urgent)
                  or (t.due_at is not None and t.due_at < end_today + timedelta(days=7)))]
    if stale:
        t = min(stale, key=lambda x: x.updated_at)
        days = (now - t.updated_at).days
        out.append(PriorityItem(task=TaskOut.model_validate(t), kind="overlooked", reason=f"Untouched for {days} days"))
    return out


def next_action(tasks: list[Task], slots: list[tuple[datetime, datetime]], now: datetime, end_today: datetime,
                tz) -> NextAction | None:
    """The one task to do next (the same rules as the To-Do List's "What next"), and a free gap today that fits it."""
    open_tasks = [t for t in tasks if t.status != TaskStatus.completed]
    if not open_tasks:
        return None
    running = [t for t in open_tasks if t.status == TaskStatus.in_progress]
    t = running[0] if running else min(open_tasks, key=lambda x: task_ai._score(x, now, end_today))
    reason = "You've already started it." if running else task_ai._why(t, now, end_today, tz)
    tip = None
    if not running:
        need = None
        if t.estimated_minutes:
            need = max(15, t.estimated_minutes - (t.tracked_seconds or 0) // 60)
        for s, e in slots:
            s = max(s, now)
            free = int((e - s).total_seconds() // 60)
            if free >= max(30, need or 30):
                when = "now" if s <= now + timedelta(minutes=5) else f"from {_hm(s, tz)}"
                tip = (f"You have {_span(free)} free {when}: a good time for “{t.title}”"
                       + (f" (about {_span(need)} left)." if need else "."))
                break
    return NextAction(task_id=t.id, title=t.title, reason=reason, tip=tip)


def tomorrow_preview(db: Session, tasks: list[Task], today: date, tz) -> TomorrowPreview:
    d = today + timedelta(days=1)
    s, e = day_bounds(d, tz)
    items = [i for i in academic_filter.anonymize(schedule_svc.get_schedule(db, s, e, tz), db)
             if schedule_svc.is_busy(i) and i.start_at >= s]
    items.sort(key=lambda i: i.start_at)
    first = items[0] if items else None
    return TomorrowPreview(
        date=d, events=len(items), first_event_title=first.title if first else None,
        first_event_at=first.start_at if first else None,
        tasks_due=sum(1 for t in tasks if t.status != TaskStatus.completed and t.due_at and s <= t.due_at < e))


def _rate(h: Habit, done: set[date], start: date, end: date) -> float | None:
    """Share of expected completions in [start, end], counting only days since the habit existed."""
    created = h.created_at.date() if h.created_at else start
    if created > start:
        return None  # not enough history for this window
    span = (end - start).days + 1
    n = sum(1 for d in done if start <= d <= end)
    expected = span if h.frequency == HabitFrequency.daily else max(1.0, h.target_per_period * span / 7)
    return round(min(1.0, n / expected), 3)


def habit_week(db: Session, h: Habit, stats, today: date, week_start_day: date, tz, week_starts_on: str) -> HabitWeek:
    logs = habits_svc.logs_between(db, h.id, today - timedelta(days=56), today)
    done = {l.day for l in logs if habits_svc.is_done(h, l)}
    week_done = sum(1 for d in done if week_start_day <= d <= today)
    if h.frequency == HabitFrequency.daily:
        target = (today - week_start_day).days + 1
        at_risk = stats.current_streak >= 2 and not stats.done_today
        risk = f"{stats.current_streak}-day streak · not done yet today" if at_risk else None
    else:
        target = h.target_per_period
        left_days = 7 - (today - week_start_day).days        # including today
        need = max(0, target - week_done)
        at_risk = stats.current_streak >= 1 and need > 0 and need >= left_days
        risk = (f"{need} more this week to keep a {stats.current_streak}-week streak · "
                f"{left_days} day{'s' if left_days != 1 else ''} left") if at_risk else None
    st = sessions_svc.stats(db, h.id, tz, today, week_starts_on)
    week_rows = [r for r in sessions_svc._completed(db, h.id)
                 if week_start_day <= r.started_at.astimezone(tz).date() <= today]
    four = today - timedelta(days=27)
    created = h.created_at.date() if h.created_at else today
    marks = []
    for i in range(7):
        d = week_start_day + timedelta(days=i)
        marks.append("done" if d in done else "future" if d > today else "today" if d == today
                     else "missed" if d >= created else "future")
    return HabitWeek(
        id=h.id, name=h.name, frequency=h.frequency.value, streak=stats.current_streak, streak_unit=stats.streak_unit,
        done_today=stats.done_today, at_risk=at_risk, risk=risk, week_done=week_done, week_target=target,
        rate_4w=_rate(h, done, four, today), rate_prev_4w=_rate(h, done, four - timedelta(days=28), four - timedelta(days=1)),
        week_seconds=st.week_seconds, week_sessions=len(week_rows), week_days=marks)


def goal_briefs(db: Session, today: date) -> list[GoalBrief]:
    from sqlalchemy import select
    from app.agent.daily import _behind
    out = []
    for g in db.scalars(select(Goal).where(Goal.completed.is_(False)).order_by(Goal.target_date.is_(None), Goal.target_date)):
        out.append(GoalBrief(id=g.id, title=g.title, percent=int(round((g.progress or 0) * 100)), target_date=g.target_date,
                             days_left=(g.target_date - today).days if g.target_date else None, behind=_behind(g, today)))
    return out


def build(db: Session) -> DashboardData:
    tz = user_tz(db)
    general = settings_svc.get_general(db)
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    now = utcnow()

    schedule = academic_filter.anonymize(schedule_svc.get_schedule(db, start, end, tz), db)
    gaps = [(s, e) for s, e in schedule_svc.free_slots(schedule, today, tz) if e > now]
    slots = [FreeSlot(start_at=s.isoformat(), end_at=e.isoformat(), minutes=int((e - s).total_seconds() // 60))
             for s, e in gaps]

    tasks = academic_filter.non_academic_tasks(tasks_svc.list_tasks(db, limit=1000))
    ws, _ = day_bounds(habits_svc.week_start(today, general.week_start), tz)

    habits, weeks = [], []
    week_start_day = habits_svc.week_start(today, general.week_start)
    for h in habits_svc.list_habits(db):
        logs = habits_svc.logs_between(db, h.id, today - timedelta(days=400), today)
        stats = habits_svc.compute_stats(h, logs, today, general.week_start)
        habits.append(HabitToday(id=h.id, name=h.name, frequency=h.frequency.value,
                                 target_per_period=h.target_per_period, target_value=h.target_value, unit=h.unit,
                                 stats=stats))
        weeks.append(habit_week(db, h, stats, today, week_start_day, tz, general.week_start))

    w = analytics.week_report(db, 0, hide_academic=True)
    return DashboardData(
        date=today, timezone=general.timezone, generated_at=now, schedule=schedule, free_slots=slots,
        task_counts=task_counts(tasks, now, start, end, ws),
        priorities=priorities(tasks, now, end, tz),
        next_action=next_action(tasks, gaps, now, end, tz),
        tomorrow=tomorrow_preview(db, tasks, today, tz),
        habits=habits, habit_weeks=weeks, goals=goal_briefs(db, today),
        week=DashboardWeek(start=w.start, end=w.end, days=w.days, tasks_completed=w.tasks_completed,
                           tasks_created=w.tasks_created, previous_week_tasks_completed=w.previous_week_tasks_completed),
        focus_today=focus_svc.today(db),
        time_today=analytics.time_breakdown(db, "today", hide_academic=True),
        insights=insights_svc.with_ui(db, insights_svc.current(db)),
        agent_activity=insights_svc.agent_activity(db),
    )
