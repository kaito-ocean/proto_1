"""Daily-life analysis from the app's own data (no AI needed, so it's fast, cheap and exact).

Used by the agent's `analyze_my_life` tool, the deadline/habit schedules, and the morning/evening briefings.
Every finding is computed from stored data; suggestions are simple, explained rules.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, Goal, Habit, HabitFrequency, HabitSession, Task, TaskStatus, utcnow
from app.services import habits as habits_svc
from app.services import scheduling_engine
from app.services.common import day_bounds, local_today, user_tz

OVERLOADED_BUSY_MIN = 8 * 60
OVERLOADED_EVENTS = 7


def analyze(db: Session, days: int = 7, now: datetime | None = None) -> dict:
    tz = user_tz(db)
    now = now or utcnow()
    today = now.astimezone(tz).date()
    week = scheduling_engine.analyze(db, today, days)
    day_rows = week.get("days", [])
    conflicts = [{"date": d["date"], "conflict": c} for d in day_rows for c in d["conflicts"]]
    overloaded = [{"date": d["date"], "weekday": d["weekday"], "busy_hours": round(d["busy_minutes"] / 60, 1),
                   "events": d["events"]}
                  for d in day_rows if d["busy_minutes"] >= OVERLOADED_BUSY_MIN or d["events"] >= OVERLOADED_EVENTS]
    free = [{"date": d["date"], "weekday": d["weekday"], "free_hours": round(d["free_minutes"] / 60, 1),
             "longest": d["longest_free"]} for d in day_rows]
    horizon = now + timedelta(days=days)
    deadlines = []
    for a in db.scalars(select(Assignment).where(Assignment.completed.is_(False), Assignment.due_at.is_not(None),
                                                 Assignment.due_at >= now - timedelta(days=1),
                                                 Assignment.due_at <= horizon).order_by(Assignment.due_at)):
        deadlines.append({"kind": a.kind or "assignment", "title": a.title, "course": a.course_name,
                          "due": a.due_at.astimezone(tz).strftime("%a %b %-d %H:%M"),
                          "hours_left": round((a.due_at - now).total_seconds() / 3600, 1)})
    for t in db.scalars(select(Task).where(Task.status != TaskStatus.completed, Task.due_at.is_not(None),
                                           Task.due_at <= horizon).order_by(Task.due_at)):
        deadlines.append({"kind": "task", "task_id": t.id, "title": t.title, "priority": t.priority.value,
                          "due": t.due_at.astimezone(tz).strftime("%a %b %-d %H:%M"),
                          "hours_left": round((t.due_at - now).total_seconds() / 3600, 1),
                          **({"overdue": True} if t.due_at < now else {})})
    deadlines.sort(key=lambda x: x["hours_left"])
    habits = habit_status(db, today)
    goals = []
    for g in db.scalars(select(Goal).where(Goal.completed.is_(False))):
        left = (g.target_date - today).days if g.target_date else None
        goals.append({"title": g.title, "progress": round(g.progress * 100), "days_left": left,
                      **({"behind": True} if left is not None and left >= 0 and _behind(g, today) else {})})
    suggestions = _suggest(conflicts, overloaded, free, deadlines, habits, goals)
    return {"from": today.isoformat(), "days": days, "conflicts": conflicts, "overloaded_days": overloaded,
            "free_time": free, "deadlines": deadlines[:15], "habits": habits, "goals": goals,
            "suggestions": suggestions}


def _behind(g: Goal, today: date) -> bool:
    if not g.target_date or not g.created_at:
        return False
    total = (g.target_date - g.created_at.date()).days
    if total <= 0:
        return g.progress < 1
    expected = min(1.0, (today - g.created_at.date()).days / total)
    return g.progress + 0.15 < expected


def habit_status(db: Session, today: date) -> list[dict]:
    out = []
    for h in db.scalars(select(Habit).where(Habit.active.is_(True))):
        logs = habits_svc.logs_between(db, h.id, today - timedelta(days=30), today)
        st = habits_svc.compute_stats(h, logs, today)
        done_days = sorted(l.day for l in logs if habits_svc.is_done(h, l))
        last = done_days[-1] if done_days else None
        gap = (today - last).days if last else None
        neglected = (h.frequency == HabitFrequency.daily and (gap is None or gap >= 3)
                     and (today - h.created_at.date()).days >= 3) or \
                    (h.frequency == HabitFrequency.weekly and st.completion_rate_week < 0.5
                     and (today - h.created_at.date()).days >= 7)
        out.append({"name": h.name, "done_today": st.done_today, "streak": st.current_streak,
                    "rate_30_days": round(st.completion_rate_month * 100), "last_done": last.isoformat() if last else None,
                    **({"neglected": True} if neglected else {})})
    return out


def _suggest(conflicts, overloaded, free, deadlines, habits, goals) -> list[str]:
    s = []
    for c in conflicts[:3]:
        s.append(f"Resolve the overlap on {c['date']}: {c['conflict']}.")
    soon = [d for d in deadlines if 0 <= d["hours_left"] <= 48]
    best = max(free[:2], key=lambda f: f["free_hours"], default=None) if free else None
    if soon and best and best["longest"]:
        s.append(f"“{soon[0]['title']}” is due {soon[0]['due']}; your longest free block is "
                 f"{best['longest']['start']}–{best['longest']['end']} on {best['weekday']}.")
    overdue = [d for d in deadlines if d.get("overdue")]
    if overdue:
        s.append(f"{len(overdue)} task(s) are overdue — reschedule or finish “{overdue[0]['title']}” first.")
    for o in overloaded[:2]:
        s.append(f"{o['weekday']} looks overloaded ({o['busy_hours']} h, {o['events']} events); move something lighter.")
    for h in [h for h in habits if h.get("neglected")][:2]:
        s.append(f"“{h['name']}” hasn't been done since {h['last_done'] or 'it was created'}; a small session today restarts it.")
    for g in [g for g in goals if g.get("behind")][:2]:
        s.append(f"Goal “{g['title']}” is at {g['progress']}% with {g['days_left']} days left — behind pace.")
    return s


def time_allocation(db: Session, day: date) -> dict:
    """Where time went on a day: tracked task time, habit sessions and calendar hours by category."""
    tz = user_tz(db)
    s, e = day_bounds(day, tz)
    task_secs = 0
    for t in db.scalars(select(Task).where(Task.tracked_seconds.is_not(None), Task.updated_at >= s)):
        task_secs += t.tracked_seconds or 0
    habit = {}
    for hs in db.scalars(select(HabitSession).where(HabitSession.status == "completed",
                                                    HabitSession.started_at >= s, HabitSession.started_at < e)):
        name = hs.habit.name if hs.habit else "Habit"
        habit[name] = habit.get(name, 0) + (hs.duration_seconds or 0)
    from app.services import schedule as schedule_svc
    cats: dict[str, float] = {}
    for i in schedule_svc.get_schedule(db, s, e, tz):
        if i.all_day or not schedule_svc.is_busy(i):
            continue
        mins = (min(i.end_at, e) - max(i.start_at, s)).total_seconds() / 60
        k = i.category or i.kind
        cats[k] = cats.get(k, 0) + mins
    return {"task_timer_minutes_total_on_tasks_worked_today": round(task_secs / 60), "habit_session_minutes": {k: round(v / 60) for k, v in habit.items()},
            "calendar_minutes_by_category": {k: round(v) for k, v in sorted(cats.items(), key=lambda x: -x[1])}}
