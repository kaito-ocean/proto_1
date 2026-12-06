"""Data for "Dashboard (OpenUI)": the native Dashboard's page, rebuilt as an OpenUI Lang program.

It reads exactly what the native Dashboard reads (dashboard_data.build, productivity.report, weather, AI and
Telegram status) and turns it into flat, ready-to-show text and lists, because OpenUI Lang can only bind values,
not format dates or filter lists. Nothing academic: the services it calls already leave that out.

Page-only (POST /api/openui-web/page-reads/{name}); AI dashboards can't call these.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Task, TaskStatus
from app.services import academic_filter
from app.services import dashboard_data
from app.services import productivity as productivity_svc
from app.services import settings as settings_svc
from app.services.common import user_tz


def hours(minutes: int) -> str:
    """Like the Mac app: 45m, 2h, 1h 20m."""
    minutes = max(0, int(minutes))
    if minutes < 60:
        return f"{minutes}m"
    h, m = divmod(minutes, 60)
    return f"{h}h" if m == 0 else f"{h}h {m}m"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _time(dt: datetime, tz) -> str:
    return _aware(dt).astimezone(tz).strftime("%-I:%M %p")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _greeting(local: datetime, name: str | None) -> str:
    h = local.hour
    text = "Good morning" if 5 <= h < 12 else "Good afternoon" if 12 <= h < 17 else "Good evening" if 17 <= h < 22 else "Hello"
    if name:
        return f"{text}, {name}"
    return text + (", night owl" if not 5 <= h < 22 else "")


def _countdown(start: datetime, now: datetime, tz) -> str:
    mins = int((_aware(start) - now).total_seconds() // 60)
    return "starting" if mins < 1 else f"in {hours(mins)}" if mins < 180 else f"at {_time(start, tz)}"


def _free_left(slots, now: datetime) -> int:
    total = 0
    for f in slots:
        a, b = _aware(datetime.fromisoformat(f.start_at)), _aware(datetime.fromisoformat(f.end_at))
        total += max(0, int((b - max(a, now)).total_seconds() // 60))
    return total


_DOT = {"done": "✓", "missed": "×", "today": "○", "future": "·"}
_TONE = {"overdue": "danger", "due_today": "warning", "in_progress": "info", "high": "warning", "due_soon": "info",
         "overlooked": "neutral"}


async def home(request, db: Session, args: dict) -> dict:
    """Everything above "Your productivity" on the native Dashboard, as display-ready text and lists."""
    d = dashboard_data.build(db)
    tz = user_tz(db)
    now = datetime.now(timezone.utc)
    local = now.astimezone(tz)
    general = settings_svc.get_general(db)

    # Header and the four numbers
    c = d.task_counts
    free_left = _free_left(d.free_slots, now)
    timed = [i for i in d.schedule if not i.all_day]
    upcoming = [i for i in timed if _aware(i.end_at) > now]
    earlier = [i for i in timed if _aware(i.end_at) <= now]
    events_left = sum(1 for i in timed if _aware(i.start_at) > now and not i.transparent)
    parts = []
    if c.due_today:
        parts.append(_plural(c.due_today, "task") + " due today")
    if c.overdue:
        parts.append(f"{c.overdue} overdue")
    if events_left:
        parts.append(_plural(events_left, "event") + " left")
    if free_left >= 30:
        parts.append(f"{hours(free_left)} free")
    summary = " · ".join(parts)
    habits_done = sum(1 for h in d.habits if h.stats.done_today)
    f = d.focus_today

    # Today's priorities and the suggested next task
    nxt = d.next_action
    running = bool(nxt) and any(p.task.id == nxt.task_id and p.task.status == TaskStatus.in_progress for p in d.priorities)
    prio = [{"id": p.task.id, "title": p.task.title, "reason": p.reason, "tone": _TONE.get(p.kind, "neutral")}
            for p in d.priorities if p.kind != "overlooked"]
    overlooked = [{"id": p.task.id, "title": p.task.title, "reason": p.reason}
                  for p in d.priorities if p.kind == "overlooked"]

    # Today (calendar)
    def event(i, next_one: bool) -> dict:
        past = _aware(i.end_at) <= now
        length = hours(max(0, int((i.end_at - i.start_at).total_seconds() // 60)))
        when = f"{_time(i.start_at, tz)} – {_time(i.end_at, tz)} · {length}" + (f" · {i.location}" if i.location else "")
        status = ("Done" if past else "Now" if _aware(i.start_at) <= now
                  else _countdown(i.start_at, now, tz) if next_one else "")
        if i.conflicts_with and not past:
            status = ("Overlaps · " + status) if status else "Overlaps"
        return {"title": i.title, "when": when, "status": status}

    overlaps = sum(1 for i in timed if i.conflicts_with and _aware(i.end_at) > now)
    t = d.tomorrow
    tomorrow = ""
    if local.hour >= 17 or not upcoming:
        bits = ["nothing scheduled" if t.events == 0 else _plural(t.events, "event")
                + (f", from {_time(t.first_event_at, tz)}" if t.first_event_at else "")]
        if t.tasks_due:
            bits.append(_plural(t.tasks_due, "task") + " due")
        tomorrow = " · ".join(bits)
        tomorrow = tomorrow[:1].upper() + tomorrow[1:]

    # Insights
    ins = d.insights
    source = (f"Local AI · {_time(ins.generated_at, tz)}" if ins.source == "ai" and ins.generated_at
              else "Local AI" if ins.source == "ai" else "From your data")
    insight_rows = [{"text": i.text, "why": "Why: " + i.why,
                     "tone": {"attention": "warning", "positive": "success"}.get(i.kind, "info")} for i in ins.items]

    # Habits and goals
    weeks = {w.id: w for w in d.habit_weeks}
    habit_rows = []
    for h in d.habits:
        w = weeks.get(h.id)
        habit_rows.append({
            "id": h.id, "name": h.name, "done_today": h.stats.done_today,
            "streak": _plural(h.stats.current_streak, h.stats.streak_unit.rstrip("s")) if h.stats.current_streak else "—",
            "week": " ".join(_DOT.get(m, "·") for m in w.week_days) if w else "",
            "week_count": f"{w.week_done}/{w.week_target}" if w else "",
            "timer": hours(w.week_seconds // 60) if w and w.week_seconds else "",
        })
    at_risk = [f"{w.name}: {w.risk}" for w in d.habit_weeks if w.at_risk and w.risk]
    goal_rows = []
    for g in d.goals[:4]:
        left = ("" if g.days_left is None else "Target date passed" if g.days_left < 0 else "Due today"
                if g.days_left == 0 else _plural(g.days_left, "day") + " left")
        goal_rows.append({"id": g.id, "title": g.title, "percent": g.percent,
                          "status": "Behind pace" if g.behind else "On track", "left": left})

    # Weather, Agent, status strip (each optional: one failing never blanks the page)
    weather = await _weather(request, db)
    agent = [{"action": a.action, "outcome": a.outcome or "",
              "meta": f"{a.category.capitalize()} · {_time(a.at, tz)}", "status": a.status.replace("_", " ")}
             for a in d.agent_activity]

    return {
        "greeting": _greeting(local, general.user_name),
        "date": local.strftime("%A, %B %-d"),
        "summary": (summary[:1].upper() + summary[1:] + ".") if summary else "",
        "done_today": str(c.completed_today),
        "focus": hours(f.total_seconds // 60),
        "focus_label": "Focus today · timer on" if f.timer_running else "Focus today",
        "habits": f"{habits_done}/{len(d.habits)}" if d.habits else "–",
        "habits_percent": round(100 * habits_done / len(d.habits)) if d.habits else 0,
        "free_left": hours(free_left),
        "open_tasks": c.open,
        "next": {"has": nxt is not None, "id": nxt.task_id if nxt else 0, "title": nxt.title if nxt else "",
                 "reason": nxt.reason if nxt else "", "running": running,
                 "label": "Working on" if running else "Suggested next", "tip": (nxt.tip or "") if nxt else ""},
        "priorities": prio, "priority_count": len(prio),
        "overlooked": overlooked, "overlooked_count": len(overlooked),
        "priorities_empty": "No open tasks." if c.open == 0 else "Nothing urgent today. Nice work.",
        "today_line": f"{hours(d.time_today.busy_minutes)} scheduled · {hours(d.time_today.free_minutes)} free today",
        "overlaps": ("" if overlaps == 0 else "An upcoming event overlaps another" if overlaps == 1
                     else f"{overlaps} upcoming events overlap"),
        "tip": (nxt.tip or "") if nxt else "",
        "schedule_count": len(d.schedule),
        "upcoming": [event(i, n == 0) for n, i in enumerate(upcoming[:8])], "upcoming_count": len(upcoming),
        "earlier": [event(i, False) for i in earlier[-6:]], "earlier_count": len(earlier),
        "free_left_text": f"{hours(free_left)} free left" if free_left > 0 else "",
        "tomorrow": tomorrow,
        "insight_source": source, "insight_note": ins.note or "",
        "insights": insight_rows, "insight_count": len(insight_rows),
        "weather": weather,
        "agent": agent, "agent_count": len(agent),
        "habit_list": habit_rows, "habit_count": len(habit_rows), "at_risk": at_risk, "at_risk_count": len(at_risk),
        "goals": goal_rows, "goal_count": len(d.goals),
        "goals_more": f"{len(d.goals) - 4} more in Goals" if len(d.goals) > 4 else "",
        "status": await _status(request, db),
        "updated": "Updated " + local.strftime("%-I:%M %p"),
    }


async def _weather(request, db: Session) -> dict:
    empty = {"ok": False, "title": "", "detail": "", "place": "", "message": ""}
    try:
        from app.integrations.weather import service as wx
        w = await wx.report(request.app.state.weather, db, "today", hide_academic=True)
    except Exception:  # noqa: BLE001 - weather is optional; show a note instead
        return {**empty, "message": "Weather isn’t available right now."}
    if not w.get("enabled"):
        return {**empty, "message": "Weather is turned off in Settings → Weather."}
    if w.get("needs_location"):
        return {**empty, "message": w.get("message", "Set your location in Settings → Weather.")}
    cur = w["current"]
    unit = cur.get("unit", "")
    detail = []
    if cur.get("high") is not None and cur.get("low") is not None:
        detail.append(f"High {cur['high']}° · Low {cur['low']}°")
    if cur.get("precip_prob") is not None:
        detail.append(f"Rain {cur['precip_prob']}%")
    detail.append(f"Feels like {cur['feels']}°")
    return {"ok": True, "title": f"{cur['temp']}{unit} · {cur['condition']}", "detail": " · ".join(detail),
            "place": w.get("location", {}).get("name", ""), "message": ""}


async def _status(request, db: Session) -> dict:
    ai_text, tg_text = "Local AI", "Telegram"
    try:
        from app.api.ai import status as ai_status
        a = await ai_status(request, db)
        if not a["reachable"]:
            ai_text = "Local AI idle" if a.get("idle") else "Local AI off"
        else:
            running = a["model"] in (a.get("loaded") or [])
            ai_text = f"{a['model']} · " + ("running" if running else "ready" if a["model_available"] else "not installed")
    except Exception:  # noqa: BLE001 - a status chip, never worth failing the page for
        pass
    try:
        t = request.app.state.telegram.status()
        tg_text = ("Telegram not set up" if not t["configured"] else
                   ("Telegram paused" if t["paused"] else "Telegram connected") if t["running"] else "Telegram disconnected")
    except Exception:  # noqa: BLE001
        pass
    return {"ai": ai_text, "telegram": tg_text}


def productivity(db: Session, args: dict) -> dict:
    """"Your productivity" (last 7, 30 or 90 days): focus, tasks, where the time goes, next 7 days, open tasks."""
    try:
        days = int(float(args.get("days") or 7))
    except (TypeError, ValueError):
        days = 7
    days = days if days in productivity_svc.RANGES else 7
    p = productivity_svc.report(db, days)
    short = "%a" if days <= 7 else "%b %-d"

    tracked = [f for f in p.focus if f.tracked]
    focus_note = f"{hours(p.focus_total_seconds // 60)} recorded with timers"
    if p.focus_tracked_days < p.days:
        focus_note += f" · {p.focus_tracked_days} of {p.days} days have data"
    if p.focus_previous_seconds is not None:
        prev = p.focus_previous_seconds
        word = "same as" if prev == p.focus_total_seconds else "up from" if p.focus_total_seconds > prev else "down from"
        focus_note += f" · {word} {hours(prev // 60)} the {p.days} days before"

    task_note = [f"{p.tasks_completed} done ({p.tasks_completed_previous} the {p.days} days before)", f"{p.tasks_created} added"]
    if p.on_time_rate is not None:
        task_note.append(f"{round(p.on_time_rate * 100)}% of {p.tasks_due} due were done on time")

    t = p.time
    slices = [s for s in t.slices if s.minutes > 0]
    busiest = max(p.workload, key=lambda w: w.busy_minutes, default=None)
    work_note = ""
    if busiest and busiest.busy_minutes > 0:
        work_note = (f"Busiest: {busiest.day.strftime('%A, %b %-d')}, {hours(busiest.busy_minutes)} scheduled"
                     + (f", {_plural(busiest.tasks_due, 'task')} due" if busiest.tasks_due else ""))

    tasks = [x for x in academic_filter.non_academic_tasks(list(db.scalars(select(Task))))
             if x.status != TaskStatus.completed]
    by_priority = [(name, sum(1 for x in tasks if x.priority.value == key))
                   for key, name in (("urgent", "Urgent"), ("high", "High"), ("medium", "Medium"), ("low", "Low"))]
    by_priority = [(n, v) for n, v in by_priority if v]
    with_date = sum(1 for x in tasks if x.due_at)

    return {
        "days": days,
        "focus_has": any(f.total_seconds for f in tracked), "focus_note": focus_note,
        "focus_labels": [f.day.strftime(short) for f in tracked],
        "focus_tasks": [round(f.task_seconds / 3600, 1) for f in tracked],
        "focus_habits": [round(f.habit_seconds / 3600, 1) for f in tracked],
        "tasks_has": bool(p.tasks_completed or p.tasks_created or p.tasks_due), "tasks_note": " · ".join(task_note),
        "task_labels": [x.day.strftime(short) for x in p.tasks],
        "task_done": [x.completed for x in p.tasks],
        "task_carried": [x.carried_over or 0 for x in p.tasks],
        "time_note": (f"Your calendar over the last {days} days: {hours(t.busy_minutes)} scheduled · "
                      f"{hours(t.free_minutes)} free. All-day and “free” events aren’t counted."),
        "time_labels": [s.label for s in slices],
        "time_hours": [round(s.minutes / 60, 1) for s in slices],
        "time_rows": [{"label": s.label, "time": hours(s.minutes),
                       "share": f"{round(100 * s.minutes / max(1, t.total_minutes))}%"} for s in slices],
        "work_note": work_note,
        "work_labels": [w.day.strftime("%a") for w in p.workload],
        "work_hours": [round(w.busy_minutes / 60, 1) for w in p.workload],
        "work_due": [w.tasks_due for w in p.workload],
        "open_count": len(tasks),
        "open_labels": [n for n, _ in by_priority], "open_values": [v for _, v in by_priority],
        "open_note": f"{with_date} with a due date · {len(tasks) - with_date} without",
    }


def start_task(db: Session, args: dict) -> dict:
    """Start a task's timer (the Dashboard's "Start" on the suggested next task)."""
    from app.services import tasks as tasks_svc
    from app.services.openui.page_data import _id
    t = tasks_svc.start_task(db, _id(args))
    return {"ok": True, "title": t.title}


ASYNC_READS = {"home": home}
READS = {"home_productivity": productivity}
ACTIONS = {"start_task": start_task}
