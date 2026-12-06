"""Live data for the web app's OpenUI pages and dashboards.

A page is an OpenUI Lang program; its `Query("name", {...})` and `Mutation("name", {...})` statements are run by
the browser through POST /api/openui-web/data/{name}, which calls the functions here. Results are small, flat and
ready to bind to components (labels and values as lists for charts, percentages as whole numbers).

Reads are everything a dashboard may show. Writes are only small, reversible, user-initiated changes (tick off a
task or habit, set a goal's progress, add an item): never deletes, so even an AI-made dashboard can't destroy data.
The description and example output of each one are in web/src/lib/data-tools.json, which the dashboard prompt is
built from; a test keeps the two lists the same.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Habit, HabitLog, Priority, Task, TaskStatus
from app.schemas.habits import GoalCreate, GoalUpdate, HabitLogIn
from app.schemas.tasks import TaskCreate
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import tasks as tasks_svc
from app.services.common import day_bounds, local_today, user_tz


class DataError(Exception):
    """A readable problem with the request (unknown id, bad value)."""


def _int(args: dict, key: str, default: int, lo: int, hi: int) -> int:
    """Lenient: an unpicked filter arrives as "" or null; numbers may come as strings. Clamped, never rejected."""
    try:
        v = int(float(args.get(key) or default))
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


def _id(args: dict) -> int:
    try:
        return int(args.get("id"))
    except (TypeError, ValueError):
        raise DataError("Missing or invalid id")


def _text(args: dict, key: str, limit: int = 300) -> str:
    v = str(args.get(key) or "").strip()
    if not v:
        raise DataError(f"“{key}” is empty")
    return v[:limit]


def _when(dt: datetime | None, tz, today: date, has_time: bool | None = True) -> str:
    if dt is None:
        return ""
    local = dt.astimezone(tz)
    day = local.date()
    label = ("Today" if day == today else "Tomorrow" if day == today + timedelta(days=1)
             else "Yesterday" if day == today - timedelta(days=1) else local.strftime("%a %b %-d"))
    return label if has_time is False else f"{label} {local.strftime('%-I:%M %p')}"


# ---------------------------------------------------------------- reads

def tasks_overview(db: Session, args: dict) -> dict:
    o = tasks_svc.overview(db)
    return {"greeting": o["greeting"], "remaining_today": o["remaining_today"], "overdue": o["overdue"],
            "done_today": o["done_today"], "week_done": o["week_done"], "week_total": o["week_total"],
            "open_total": o["counts"]["all"],
            "week_percent": round(100 * o["week_done"] / o["week_total"]) if o["week_total"] else 0}


def open_tasks(db: Session, args: dict) -> dict:
    tz = user_tz(db)
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    view = str(args.get("view") or "today")
    limit = _int(args, "limit", 10, 1, 50)
    rows = list(db.scalars(select(Task).where(Task.status != TaskStatus.completed)))
    if view == "today":
        rows = [t for t in rows if t.due_at and t.due_at < end]
    elif view == "overdue":
        rows = [t for t in rows if t.due_at and t.due_at < start]
    elif view == "upcoming":
        rows = [t for t in rows if t.due_at and t.due_at >= end]
    rank = {Priority.urgent: 0, Priority.high: 1, Priority.medium: 2, Priority.low: 3}
    rows.sort(key=lambda t: (t.due_at is None, t.due_at or datetime.max.replace(tzinfo=start.tzinfo),
                             rank.get(t.priority, 2)))
    return {"view": view, "count": len(rows), "tasks": [
        {"id": t.id, "title": t.title, "due": _when(t.due_at, tz, today, t.due_has_time),
         "priority": t.priority.value if hasattr(t.priority, "value") else str(t.priority),
         "project": t.project.name if t.project else "Inbox",
         "overdue": bool(t.due_at and t.due_at < start)} for t in rows[:limit]]}


def tasks_done_by_day(db: Session, args: dict) -> dict:
    tz = user_tz(db)
    today = local_today(tz)
    days = _int(args, "days", 7, 2, 60)
    first = today - timedelta(days=days - 1)
    start, _ = day_bounds(first, tz)
    _, end = day_bounds(today, tz)
    counts: dict[date, int] = {}
    for (done_at,) in db.execute(select(Task.completed_at).where(Task.completed_at >= start, Task.completed_at < end)):
        d = done_at.astimezone(tz).date()
        counts[d] = counts.get(d, 0) + 1
    labels, values = [], []
    for i in range(days):
        d = first + timedelta(days=i)
        labels.append(d.strftime("%a") if days <= 7 else d.strftime("%b %-d"))
        values.append(counts.get(d, 0))
    return {"labels": labels, "done": values, "total": sum(values)}


def _habit_rows(db: Session) -> list[dict]:
    tz = user_tz(db)
    today = local_today(tz)
    out = []
    for h in habits_svc.list_habits(db):
        logs = habits_svc.logs_between(db, h.id, today - timedelta(days=400), today)
        s = habits_svc.compute_stats(h, logs, today)
        out.append({"id": h.id, "name": h.name, "done_today": s.done_today,
                    "frequency": h.frequency.value if hasattr(h.frequency, "value") else str(h.frequency),
                    "streak": s.current_streak, "streak_unit": s.streak_unit, "best_streak": s.longest_streak,
                    "week_percent": round(100 * s.completion_rate_week),
                    "month_percent": round(100 * s.completion_rate_month)})
    return out


def habits_today(db: Session, args: dict) -> dict:
    rows = _habit_rows(db)
    done = sum(1 for r in rows if r["done_today"])
    return {"habits": rows, "done": done, "total": len(rows),
            "percent": round(100 * done / len(rows)) if rows else 0,
            "best_streak": max((r["streak"] for r in rows), default=0)}


def habit_rates(db: Session, args: dict) -> dict:
    rows = _habit_rows(db)
    key = "week_percent" if _int(args, "days", 30, 7, 30) <= 7 else "month_percent"
    return {"names": [r["name"] for r in rows], "percent": [r[key] for r in rows]}


def habit_daily(db: Session, args: dict) -> dict:
    tz = user_tz(db)
    today = local_today(tz)
    days = _int(args, "days", 14, 2, 90)
    rows = habits_svc.daily_completion(db, today - timedelta(days=days - 1), today)
    return {"labels": [r.day.strftime("%a") if days <= 7 else r.day.strftime("%b %-d") for r in rows],
            "percent": [round(100 * r.completed / r.total) if r.total else 0 for r in rows]}


def goals(db: Session, args: dict) -> dict:
    rows = habits_svc.list_goals(db)
    today = local_today(user_tz(db))
    items = [{"id": g.id, "title": g.title, "description": g.description or "",
              "percent": round(100 * (g.progress or 0)), "completed": g.completed,
              "target": g.target_date.strftime("%b %-d, %Y") if g.target_date else "",
              "target_iso": g.target_date.isoformat() if g.target_date else "",
              "days_left": (g.target_date - today).days if g.target_date else None} for g in rows]
    active = [i for i in items if not i["completed"]]
    return {"goals": items, "active": active, "active_count": len(active),
            "completed_count": len(items) - len(active),
            "titles": [i["title"] for i in active], "percents": [i["percent"] for i in active]}


def schedule(db: Session, args: dict) -> dict:
    tz = user_tz(db)
    today = local_today(tz)
    days = _int(args, "days", 1, 1, 14)
    start, _ = day_bounds(today, tz)
    _, end = day_bounds(today + timedelta(days=days - 1), tz)
    items = schedule_svc.get_schedule(db, start, end, tz)
    out = [{"title": i.title, "kind": i.kind, "location": i.location or "",
            "when": ("All day" if i.all_day else
                     f"{i.start_at.astimezone(tz).strftime('%-I:%M')}–{i.end_at.astimezone(tz).strftime('%-I:%M %p')}"),
            "day": _when(i.start_at, tz, today, False)} for i in items]
    hours = round(sum((i.end_at - i.start_at).total_seconds() for i in items if not i.all_day) / 3600, 1)
    return {"items": out, "count": len(out), "busy_hours": hours}


# ---------------------------------------------------------------- writes (small, reversible, never delete)

def complete_task(db: Session, args: dict) -> dict:
    t = tasks_svc.complete_task(db, _id(args))
    return {"ok": True, "title": t.title}


def reopen_task(db: Session, args: dict) -> dict:
    t = tasks_svc.reopen_task(db, _id(args))
    return {"ok": True, "title": t.title}


def add_task(db: Session, args: dict) -> dict:
    t = tasks_svc.create_task(db, TaskCreate(title=_text(args, "title")))
    return {"ok": True, "id": t.id, "title": t.title}


def _habit(db: Session, args: dict) -> Habit:
    h = db.get(Habit, _id(args))
    if h is None:
        raise DataError("That habit doesn't exist any more")
    return h


def check_habit(db: Session, args: dict) -> dict:
    h = _habit(db, args)
    today = local_today(user_tz(db))
    habits_svc.log_day(db, h.id, today, HabitLogIn(value=h.target_value))
    return {"ok": True, "name": h.name}


def uncheck_habit(db: Session, args: dict) -> dict:
    h = _habit(db, args)
    habits_svc.unlog_day(db, h.id, local_today(user_tz(db)))
    return {"ok": True, "name": h.name}


def toggle_habit(db: Session, args: dict) -> dict:
    h = _habit(db, args)
    today = local_today(user_tz(db))
    log = db.scalar(select(HabitLog).where(HabitLog.habit_id == h.id, HabitLog.day == today))
    if log is not None and habits_svc.is_done(h, log):
        return uncheck_habit(db, args)
    return check_habit(db, args)


def set_goal_progress(db: Session, args: dict) -> dict:
    pct = _int(args, "percent", 0, 0, 100)
    g = habits_svc.update_goal(db, _id(args), GoalUpdate(progress=pct / 100, completed=pct >= 100))
    return {"ok": True, "title": g.title, "percent": round(100 * g.progress)}


def add_goal(db: Session, args: dict) -> dict:
    target = None
    if args.get("target_date"):
        try:
            target = date.fromisoformat(str(args["target_date"])[:10])
        except ValueError:
            raise DataError("Use a date like 2026-12-31")
    g = habits_svc.create_goal(db, GoalCreate(title=_text(args, "title"), target_date=target))
    return {"ok": True, "id": g.id, "title": g.title}


READS: dict[str, Callable[[Session, dict], dict]] = {
    "tasks_overview": tasks_overview, "open_tasks": open_tasks, "tasks_done_by_day": tasks_done_by_day,
    "habits_today": habits_today, "habit_rates": habit_rates, "habit_daily": habit_daily,
    "goals": goals, "schedule": schedule,
}
WRITES: dict[str, Callable[[Session, dict], dict]] = {
    "complete_task": complete_task, "reopen_task": reopen_task, "add_task": add_task,
    "check_habit": check_habit, "uncheck_habit": uncheck_habit, "toggle_habit": toggle_habit,
    "set_goal_progress": set_goal_progress, "add_goal": add_goal,
}


def run(db: Session, name: str, args: dict[str, Any] | None) -> dict:
    fn = READS.get(name) or WRITES.get(name)
    if fn is None:
        raise KeyError(name)
    return fn(db, args if isinstance(args, dict) else {})


def add_habit(db: Session, args: dict) -> dict:
    from app.schemas.habits import HabitCreate
    h = habits_svc.create_habit(db, HabitCreate(name=_text(args, "name", 200)))
    return {"ok": True, "id": h.id, "name": h.name}


WRITES["add_habit"] = add_habit


# ---------------------------------------------------------------- built-in pages only
# Editing and deleting, used by sudoAI's own pages (web/src/pages). AI dashboards can't call these: the browser
# only gives them the tools in data-tools.json, and these live behind a separate route.

def update_goal(db: Session, args: dict) -> dict:
    patch: dict[str, Any] = {"title": _text(args, "title"), "description": str(args.get("description") or "")[:5000]}
    raw = str(args.get("target_date") or "").strip()
    try:
        patch["target_date"] = date.fromisoformat(raw[:10]) if raw else None
    except ValueError:
        raise DataError("Use a date like 2026-12-31")
    g = habits_svc.update_goal(db, _id(args), GoalUpdate(**patch))
    return {"ok": True, "title": g.title}


def delete_goal(db: Session, args: dict) -> dict:
    gid = _id(args)
    habits_svc.delete_goal(db, gid)
    return {"ok": True, "id": gid}


PAGE_ACTIONS: dict[str, Callable[[Session, dict], dict]] = {"update_goal": update_goal, "delete_goal": delete_goal}


def _home_actions() -> dict:
    from app.services.openui import dashboard3, home
    return {**home.ACTIONS, **dashboard3.ACTIONS}


PAGE_ACTIONS.update(_home_actions())
