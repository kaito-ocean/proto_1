"""Week overview: calendar + tasks + deadlines + habits + goals, with concrete suggestions.

The assistant uses this for "analyze my week / help me plan it". Suggested slots are computed here by the
availability engine (never invented by the model), and nothing is scheduled automatically.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, Goal, Priority, Task, TaskStatus, utcnow
from app.services import habits as habits_svc
from app.services import scheduling_engine as engine
from app.services import settings as settings_svc
from app.services.common import day_bounds, user_tz

_RANK = {Priority.urgent: 0, Priority.high: 1, Priority.medium: 2, Priority.low: 3}
DEFAULT_ASSIGNMENT_MIN = 90  # assumed work time when nothing better is known


def estimate_minutes(kind: str, points: float | None) -> int:
    """Rough work/study time for an assignment from its type and (for Canvas items) its points, so a 5-point
    reading quiz doesn't weigh as much as a 100-point project."""
    if kind == "exam":
        return 180
    if kind == "project":
        return 240
    if kind == "quiz":
        return 30 if (points or 0) <= 10 else 60
    if points is None:
        return DEFAULT_ASSIGNMENT_MIN
    if points <= 10:
        return 45
    if points <= 30:
        return 90
    if points <= 60:
        return 150
    return 240


def _points(db: Session, assignments: list) -> dict[int, float | None]:
    ids = [a.canvas_assignment_id for a in assignments if a.canvas_assignment_id]
    if not ids:
        return {}
    from app.db.models import CanvasAssignment
    return {c.id: c.points_possible for c in db.scalars(select(CanvasAssignment).where(CanvasAssignment.id.in_(ids)))}


async def week_overview(db: Session, client, start_date: date, days: int = 7, suggest: int = 5) -> dict:
    tz = user_tz(db)
    prefs = settings_svc.get_scheduling(db)
    end_date = start_date + timedelta(days=days - 1)
    range_start, range_end = day_bounds(start_date, tz)[0], day_bounds(end_date, tz)[1]
    now = utcnow()

    cal = engine.analyze(db, start_date, days)

    open_tasks = list(db.scalars(select(Task).where(Task.status != TaskStatus.completed)))
    due = sorted([t for t in open_tasks if t.due_at and now <= t.due_at < range_end],
                 key=lambda t: (_RANK[t.priority], t.due_at))
    overdue = [t for t in open_tasks if t.due_at and t.due_at < now]
    undated_important = [t for t in open_tasks if not t.due_at and t.priority in (Priority.high, Priority.urgent)]
    assignments = list(db.scalars(select(Assignment).where(Assignment.completed.is_(False), Assignment.due_at.is_not(None),
                                                         Assignment.due_at >= now, Assignment.due_at < range_end)
                                  .order_by(Assignment.due_at)))

    points = _points(db, assignments)
    est = {a.id: estimate_minutes(a.kind, points.get(a.canvas_assignment_id)) for a in assignments}
    work_min = sum(t.estimated_minutes or 0 for t in due) + sum(est.values())
    free_min = int(cal["total_free_hours"] * 60)

    # Concrete suggestions: earliest suitable slot before each deadline (most important first).
    suggestions = []
    work_items = ([("task", t.title, t.estimated_minutes or prefs.default_duration_min, t.due_at, t.priority.value)
                   for t in due] +
                  [("assignment", f"{a.title} ({a.course_name})", est[a.id], a.due_at, a.priority.value)
                   for a in assignments])
    work_items.sort(key=lambda w: (_RANK[Priority(w[4])], w[3]))
    taken: list[tuple[datetime, datetime]] = []
    for kind, title, minutes, due_at, prio in work_items[:suggest]:
        last_day = min(due_at.astimezone(tz).date(), end_date)
        r = await engine.find_slots(db, client, start_date=start_date, end_date=last_day,
                                    duration_min=min(minutes, 180), activity="study" if kind == "assignment" else None,
                                    count=6)
        slot = next((s for s in r["slots"] if not any(
            datetime.fromisoformat(s["start"]) < b and datetime.fromisoformat(s["end"]) > a for a, b in taken)), None)
        if slot:
            taken.append((datetime.fromisoformat(slot["start"]), datetime.fromisoformat(slot["end"])))
        suggestions.append({
            "for": title, "type": kind, "priority": prio, "minutes": minutes,
            "due": due_at.astimezone(tz).strftime("%a %b %-d %H:%M"),
            "suggested_slot": slot["label"] if slot else None,
            **({"slot_start": slot["start"], "slot_end": slot["end"]} if slot else {}),
            **({"note": "no free slot before the deadline in your preferred hours"} if not slot else {}),
            **({"note": f"needs {minutes} min; suggested a first {min(minutes, 180)}-minute block"} if slot and minutes > 180 else {}),
        })

    week_start = habits_svc.week_start(start_date, settings_svc.get_general(db).week_start)
    habits = []
    for h in habits_svc.list_habits(db):
        logs = habits_svc.logs_between(db, h.id, week_start, start_date + timedelta(days=days))
        st = habits_svc.compute_stats(h, logs, start_date, settings_svc.get_general(db).week_start)
        target = f"{h.target_per_period}× per week" if h.frequency.value == "weekly" else "daily"
        habits.append({"name": h.name, "target": target, "this_week_so_far": st.period_progress if h.frequency.value == "weekly"
                       else sum(1 for l in logs if habits_svc.is_done(h, l)), "streak": f"{st.current_streak} {st.streak_unit}"})

    goals = [{"title": g.title, "progress": f"{round(g.progress * 100)}%", "target_date": g.target_date.isoformat()}
             for g in db.scalars(select(Goal).where(Goal.completed.is_(False)))
             if g.target_date and g.target_date <= end_date + timedelta(days=30)]

    load = round(work_min / free_min, 2) if free_min else None
    return {
        "week": f"{start_date:%a %b %-d} – {end_date:%a %b %-d}",
        "calendar": {"days": [{k: d[k] for k in ("weekday", "date", "events", "busy_minutes", "free_minutes",
                                                 "longest_free", "conflicts", "big_free_blocks")} for d in cal["days"]],
                     "busiest_day": cal["busiest_day"], "lightest_day": cal["lightest_day"],
                     "total_busy_hours": cal["total_busy_hours"], "total_free_hours": cal["total_free_hours"],
                     "conflicts": cal["conflict_count"]},
        "tasks_due": [{"title": t.title, "due": t.due_at.astimezone(tz).strftime("%a %b %-d %H:%M"),
                       "priority": t.priority.value, **({"estimate_min": t.estimated_minutes} if t.estimated_minutes else {})}
                      for t in due],
        "overdue_tasks": [t.title for t in overdue],
        "important_tasks_without_date": [t.title for t in undated_important],
        "deadlines": [{"title": a.title, "course": a.course_name, "type": a.kind,
                       "due": a.due_at.astimezone(tz).strftime("%a %b %-d %H:%M"), "estimate_min": est[a.id]}
                      for a in assignments],
        "habits": habits,
        "goals_due_soon": goals,
        "workload": {"estimated_work_hours": round(work_min / 60, 1), "free_hours": cal["total_free_hours"],
                     "fits": load is not None and load <= 0.7,
                     "load_ratio": load,
                     "note": ("Estimated work is more than your free time this week." if load and load > 1 else
                              "Tight week: most free time is needed for this work." if load and load > 0.7 else
                              "The work fits with room to spare.")},
        "suggestions": suggestions,
        "guidance": ("Only the suggested_slot values above are checked free times. Don't offer any other times; "
                     "to find time for something else, call find_available_slots. Suggestions are options, not a plan "
                     "to fill every free block. Leave breaks and buffer time."),
    }
