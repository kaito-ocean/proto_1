"""Habits, daily logs and streak statistics.

A log means "done that day". For habits with a numeric target (e.g. study 120 minutes),
a log counts as done when its value reaches the target, or when it has no value (simple check-off).
"""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Goal, Habit, HabitFrequency, HabitLog
from app.schemas.habits import DayCompletion, GoalCreate, GoalUpdate, HabitCreate, HabitLogIn, HabitStats, HabitUpdate
from app.services.common import NotFound, apply_patch, get_or_404


def is_done(habit: Habit, log: HabitLog) -> bool:
    return habit.target_value is None or log.value is None or log.value >= habit.target_value


def week_start(day: date, week_starts_on: str) -> date:
    offset = day.weekday() if week_starts_on == "monday" else (day.weekday() + 1) % 7
    return day - timedelta(days=offset)


def compute_stats(habit: Habit, logs: list[HabitLog], today: date, week_starts_on: str = "monday") -> HabitStats:
    done_days = sorted({l.day for l in logs if is_done(habit, l)})
    done_set = set(done_days)
    today_log = next((l for l in logs if l.day == today), None)
    created = habit.created_at.date() if habit.created_at else today

    def rate(window: int) -> float:
        start = max(today - timedelta(days=window - 1), min(created, today))
        span = (today - start).days + 1
        if habit.frequency == HabitFrequency.daily:
            return min(1.0, sum(1 for d in done_days if start <= d <= today) / span)
        # weekly: completions vs. expected completions over the same span
        expected = max(1.0, habit.target_per_period * span / 7)
        return min(1.0, sum(1 for d in done_days if start <= d <= today) / expected)

    if habit.frequency == HabitFrequency.daily:
        # Streak continues from today, or from yesterday if today isn't logged yet (the day isn't over).
        cursor = today if today in done_set else today - timedelta(days=1)
        current = 0
        while cursor in done_set:
            current += 1
            cursor -= timedelta(days=1)
        longest, run, prev = 0, 0, None
        for d in done_days:
            run = run + 1 if prev and d - prev == timedelta(days=1) else 1
            longest = max(longest, run)
            prev = d
        unit, progress = "days", int(today in done_set)
    else:
        per_week: dict[date, int] = {}
        for d in done_days:
            ws = week_start(d, week_starts_on)
            per_week[ws] = per_week.get(ws, 0) + 1
        met = {ws for ws, n in per_week.items() if n >= habit.target_per_period}
        this_week = week_start(today, week_starts_on)
        cursor = this_week if this_week in met else this_week - timedelta(weeks=1)
        current = 0
        while cursor in met:
            current += 1
            cursor -= timedelta(weeks=1)
        longest, run, prev = 0, 0, None
        for ws in sorted(met):
            run = run + 1 if prev and ws - prev == timedelta(weeks=1) else 1
            longest = max(longest, run)
            prev = ws
        unit, progress = "weeks", per_week.get(this_week, 0)

    return HabitStats(
        streak_unit=unit, current_streak=current, longest_streak=longest,
        done_today=today in done_set, today_value=today_log.value if today_log else None,
        period_progress=progress, completion_rate_week=round(rate(7), 3), completion_rate_month=round(rate(30), 3),
        total_completions=len(done_days))


def list_habits(db: Session, include_inactive: bool = False) -> list[Habit]:
    stmt = select(Habit).order_by(Habit.active.desc(), Habit.id)
    if not include_inactive:
        stmt = stmt.where(Habit.active.is_(True))
    return list(db.scalars(stmt))


def create_habit(db: Session, data: HabitCreate) -> Habit:
    h = Habit(**data.model_dump())
    db.add(h)
    db.commit()
    db.refresh(h)
    return h


def update_habit(db: Session, habit_id: int, data: HabitUpdate) -> Habit:
    h = get_or_404(db, Habit, habit_id)
    apply_patch(h, data.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(h)
    return h


def delete_habit(db: Session, habit_id: int) -> None:
    db.delete(get_or_404(db, Habit, habit_id))
    db.commit()


def logs_between(db: Session, habit_id: int, start: date, end: date) -> list[HabitLog]:
    stmt = select(HabitLog).where(HabitLog.habit_id == habit_id, HabitLog.day >= start, HabitLog.day <= end)
    return list(db.scalars(stmt.order_by(HabitLog.day)))


def log_day(db: Session, habit_id: int, day: date, data: HabitLogIn) -> HabitLog:
    """Create or update the log for one day (logging twice never duplicates)."""
    get_or_404(db, Habit, habit_id)
    log = db.scalar(select(HabitLog).where(HabitLog.habit_id == habit_id, HabitLog.day == day))
    if log is None:
        log = HabitLog(habit_id=habit_id, day=day)
        db.add(log)
    log.value = data.value
    log.note = data.note
    db.commit()
    db.refresh(log)
    return log


def unlog_day(db: Session, habit_id: int, day: date) -> None:
    log = db.scalar(select(HabitLog).where(HabitLog.habit_id == habit_id, HabitLog.day == day))
    if log is None:
        raise NotFound(f"No log for {day}")
    db.delete(log)
    db.commit()


def daily_completion(db: Session, start: date, end: date) -> list[DayCompletion]:
    """For each day: how many active daily habits were done, out of how many existed then."""
    habits = [h for h in list_habits(db) if h.frequency == HabitFrequency.daily]
    by_id = {h.id: h for h in habits}
    logs = db.scalars(select(HabitLog).where(HabitLog.habit_id.in_(by_id), HabitLog.day >= start, HabitLog.day <= end))
    done: dict[date, int] = {}
    for l in logs:
        if is_done(by_id[l.habit_id], l):
            done[l.day] = done.get(l.day, 0) + 1
    out, d = [], start
    while d <= end:
        total = sum(1 for h in habits if h.created_at.date() <= d)
        out.append(DayCompletion(day=d, completed=done.get(d, 0), total=total))
        d += timedelta(days=1)
    return out


# ---- goals ----

def list_goals(db: Session) -> list[Goal]:
    return list(db.scalars(select(Goal).order_by(Goal.completed, Goal.target_date.is_(None), Goal.target_date, Goal.id)))


def create_goal(db: Session, data: GoalCreate) -> Goal:
    g = Goal(**data.model_dump())
    if g.completed:
        g.progress = 1.0
    db.add(g)
    db.commit()
    db.refresh(g)
    return g


def update_goal(db: Session, goal_id: int, data: GoalUpdate) -> Goal:
    g = get_or_404(db, Goal, goal_id)
    patch = data.model_dump(exclude_unset=True)
    was_completed = g.completed
    apply_patch(g, patch)
    if g.completed:
        g.progress = 1.0
    elif was_completed and "progress" not in patch and g.progress >= 1.0:
        g.progress = 0.9  # reopened without a new value: not 100% any more, so it can't look finished
    db.commit()
    db.refresh(g)
    return g


def delete_goal(db: Session, goal_id: int) -> None:
    db.delete(get_or_404(db, Goal, goal_id))
    db.commit()
