"""Data for Dashboard 3, the personal command center (web/src/dashboard3/).

Dashboard 3 is an OpenUI Lang program drawn with sudoAI's own OpenUI components. These functions are its data
tools: they reuse the services the other dashboards use (dashboard_data, productivity, weather, insights, the Agent)
and return flat, display-ready values, because OpenUI Lang only binds values; it can't format times or durations.

Rules: only real data (a missing source is reported as such, never filled in), and nothing academic: classes become
anonymous "Busy" time (academic_filter), course tasks and school reminders are left out, and Agent work that
mentions school or a course is skipped.

Reads are served by POST /api/openui-web/page-reads/{name}, actions by /page-actions/{name}. Neither is offered to
AI-made dashboards.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AgentTask, Notification, Task, TaskStatus
from app.services import academic_filter
from app.services import dashboard_data
from app.services import habits as habits_svc
from app.services import insights as insights_svc
from app.services import productivity as productivity_svc
from app.services import settings as settings_svc
from app.services import tasks as tasks_svc
from app.services.common import local_today, user_tz
from app.services.openui.home import _aware, _greeting, _plural, _status, _time, hours

# The data palette (macos/.../Shared/Theme.swift EventColor), in the app's order.
PALETTE = ["#3478F6", "#00A6A6", "#34A853", "#F5B800", "#FF7A24", "#F04452", "#A855F7", "#EC4899", "#6366F1", "#84CC16"]
KIND_COLOR = {"event": PALETTE[0], "google": PALETTE[1], "class": PALETTE[8], "canvas": PALETTE[8]}
OPEN_AGENT = ("running", "queued", "paused", "waiting_approval")
DONE_AGENT = ("completed", "failed", "canceled")
SCHOOL_NOTICES = {"assignment_due"}  # reminders that belong to the Academics section


def _minutes(dt: datetime, tz, day: date) -> int:
    """Minutes since local midnight of `day` (negative before it, over 1440 after it)."""
    local = _aware(dt).astimezone(tz)
    return int((local.date() - day).days * 1440 + local.hour * 60 + local.minute)


def _ago(dt: datetime, now: datetime, tz) -> str:
    mins = int((now - _aware(dt)).total_seconds() // 60)
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    if mins < 24 * 60:
        return f"{mins // 60} h ago"
    return _aware(dt).astimezone(tz).strftime("%b %-d, %-I:%M %p")


def _academic(db: Session):
    courses = academic_filter.Courses.load(db)

    def check(*texts: str | None) -> bool:
        blob = " ".join(t for t in texts if t)
        return bool(insights_svc.ACADEMIC_WORDS.search(blob)) or courses.in_text(blob)
    return check


# ---------- overview: header, numbers, notifications, day, tasks, insights, habits, Agent ----------

async def overview(request, db: Session, args: dict) -> dict:
    d = dashboard_data.build(db)
    tz = user_tz(db)
    now = datetime.now(timezone.utc)
    local = now.astimezone(tz)
    today = local.date()
    general = settings_svc.get_general(db)
    academic = _academic(db)

    # The day: timed events as blocks on a timeline, free time still ahead, what's next.
    timed = [i for i in d.schedule if not i.all_day]
    starts = [_minutes(i.start_at, tz, today) for i in timed] or [8 * 60]
    ends = [_minutes(i.end_at, tz, today) for i in timed] or [20 * 60]
    from_h = max(0, min(7, min(starts) // 60))
    to_h = min(24, max(22, -(-max(ends) // 60)))
    blocks = [{"title": i.title, "start": max(0, _minutes(i.start_at, tz, today)),
               "end": min(1440, _minutes(i.end_at, tz, today)),
               "time": f"{_time(i.start_at, tz)} – {_time(i.end_at, tz)}",
               "color": i.color if (i.color or "").startswith("#") else KIND_COLOR.get(i.kind, PALETTE[0]),
               "busy": not i.transparent, "past": _aware(i.end_at) <= now,
               "conflict": bool(i.conflicts_with)} for i in timed]
    free = [{"start": _minutes(datetime.fromisoformat(f.start_at), tz, today),
             "end": _minutes(datetime.fromisoformat(f.end_at), tz, today)} for f in d.free_slots]
    free = [f for f in free if f["end"] - max(f["start"], _minutes(now, tz, today)) >= 15]
    now_min = _minutes(now, tz, today)
    free_rows = [{"label": hours(f["end"] - max(f["start"], now_min)),
                  "time": f"{'now' if f['start'] <= now_min else _hm(f['start'])} – {_hm(f['end'])}"} for f in free]
    free_left = sum(f["end"] - max(f["start"], now_min) for f in free)

    upcoming = [i for i in timed if _aware(i.end_at) > now]
    events = []
    for n, i in enumerate(upcoming[:6]):
        started = _aware(i.start_at) <= now
        mins = int((_aware(i.start_at) - now).total_seconds() // 60)
        events.append({
            "title": i.title,
            "time": f"{_time(i.start_at, tz)} – {_time(i.end_at, tz)}",
            "meta": hours(int((i.end_at - i.start_at).total_seconds() // 60)) + (f" · {i.location}" if i.location else ""),
            "badge": "Now" if started else (f"in {hours(mins)}" if n == 0 and mins < 180 else ""),
            "color": i.color if (i.color or "").startswith("#") else KIND_COLOR.get(i.kind, PALETTE[0]),
            "conflict": bool(i.conflicts_with)})
    next_event = upcoming[0] if upcoming else None
    if next_event is None:
        next_text, next_sub = "Nothing left", "on the calendar today"
    elif _aware(next_event.start_at) <= now:
        next_text, next_sub = "Now", next_event.title
    else:
        next_text = hours(int((_aware(next_event.start_at) - now).total_seconds() // 60))
        next_sub = "until " + next_event.title

    # Tasks: today's priorities (in progress, overdue, due today/tomorrow, urgent), with timers.
    c = d.task_counts
    rows, est_left = [], 0
    for p in d.priorities:
        t = p.task
        spent = (t.actual_seconds or 0) // 60
        if t.estimated_minutes:
            est_left += max(0, t.estimated_minutes - spent)
        running = t.timer_started_at is not None
        rows.append({
            "id": t.id, "title": t.title, "reason": p.reason, "kind": p.kind,
            "priority": t.priority.value,
            "estimate": f"~{hours(t.estimated_minutes)}" if t.estimated_minutes else "",
            "spent": hours(spent) if spent else "",
            "progress": min(100, round(100 * spent / t.estimated_minutes)) if t.estimated_minutes else 0,
            "state": "running" if running else "paused" if (t.status == TaskStatus.in_progress or t.first_started_at) else "open",
        })
    planned = c.completed_today + len([r for r in rows if r["kind"] != "overlooked"])

    # AI insights, plus what only the calendar knows: overlaps ahead, and a free slot that fits the next task.
    ins = d.insights
    insight_rows = [{"kind": i.kind, "text": i.text, "why": i.why} for i in ins.items]
    # One line for all overlaps (each event is already flagged in the Today list).
    clashes = [i for i in upcoming if i.conflicts_with]
    if clashes:
        first = clashes[0]
        insight_rows.append({
            "kind": "attention",
            "text": (f"{len(clashes)} events ahead overlap, starting with “{first.title}” at {_time(first.start_at, tz)}."
                     if len(clashes) > 1 else f"“{first.title}” at {_time(first.start_at, tz)} overlaps another event."),
            "why": "Why: they share the same time on your calendar. Move one, or decide which to skip.",
        })
    if d.next_action and d.next_action.tip:
        insight_rows.append({"kind": "suggestion", "text": d.next_action.tip, "why": "Why: " + d.next_action.reason})

    # Habits: this week as marks, streaks, 30-day rate.
    weeks = {w.id: w for w in d.habit_weeks}
    week_start = habits_svc.week_start(today, general.week_start)
    day_letters = [(week_start + timedelta(days=k)).strftime("%a")[:2] for k in range(7)]
    habit_rows = []
    for h in d.habits:
        w = weeks.get(h.id)
        habit_rows.append({
            "id": h.id, "name": h.name, "done": h.stats.done_today,
            "marks": w.week_days if w else ["future"] * 7,
            "streak": h.stats.current_streak, "unit": h.stats.streak_unit.rstrip("s"),
            "rate": round(100 * h.stats.completion_rate_month),
            "risk": w.risk if w and w.at_risk else "",
        })
    month = habits_svc.daily_completion(db, today - timedelta(days=29), today)
    total = sum(x.total for x in month)
    consistency = round(100 * sum(x.completed for x in month) / total) if total else None
    habits_done = sum(1 for h in d.habits if h.stats.done_today)

    # Notifications: unread, newest first; school reminders belong to Academics.
    notes = []
    for n in db.scalars(select(Notification).where(Notification.read.is_(False))
                        .order_by(Notification.created_at.desc()).limit(30)):
        if n.kind in SCHOOL_NOTICES or academic(n.title, n.body):
            continue
        notes.append({"id": n.id, "title": n.title, "body": n.body or "", "kind": n.kind,
                      "time": _ago(n.created_at, now, tz)})

    # A one-sentence read of the day, built only from the numbers above.
    parts = []
    if c.overdue:
        parts.append(_plural(c.overdue, "overdue task"))
    if c.due_today:
        parts.append(f"{_plural(c.due_today, 'task')} due today")
    left = sum(1 for i in upcoming if _aware(i.start_at) > now and not i.transparent)
    if left:
        parts.append(_plural(left, "event") + " ahead")
    if free_left >= 30:
        parts.append(f"{hours(free_left)} free")
    if d.habits and habits_done < len(d.habits):
        parts.append(f"{len(d.habits) - habits_done} habit{'s' if len(d.habits) - habits_done != 1 else ''} to go")
    day_line = (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) if parts else "A clear day."
    day_line = day_line[:1].upper() + day_line[1:] + ("" if day_line.endswith(".") else ".")

    return {
        "greeting": _greeting(local, general.user_name),
        "date": local.strftime("%A, %B %-d"),
        "day_line": day_line,
        "stats": {
            "done": c.completed_today, "planned": max(planned, c.completed_today),
            "focus": hours(d.focus_today.total_seconds // 60),
            "focus_sub": "timer running" if d.focus_today.timer_running else "recorded today",
            "habits": f"{habits_done}/{len(d.habits)}" if d.habits else "–", "habits_total": len(d.habits),
            "habits_done": habits_done,
            "free": hours(free_left), "next": next_text, "next_sub": next_sub,
        },
        "notifications": notes[:4], "notification_count": len(notes),
        "timeline": {"from": from_h, "to": to_h, "now": now_min, "blocks": blocks, "free": free},
        "events": events, "event_count": len(upcoming), "free_rows": free_rows[:4], "free_count": len(free_rows),
        "tomorrow": _tomorrow(d.tomorrow, tz),
        "tasks": rows, "task_count": len(rows), "open_total": c.open,
        "task_summary": (f"{c.completed_today} of {max(planned, c.completed_today)} done today"
                         + (f" · about {hours(est_left)} of estimated work left" if est_left else "")),
        "task_percent": round(100 * c.completed_today / planned) if planned else 0,
        "insight_source": ("Local AI" + (f" · {_time(ins.generated_at, tz)}" if ins.generated_at else "")
                           if ins.source == "ai" else "From your data · rules"),
        "insight_ai": ins.source == "ai", "insight_note": ins.note or "",
        "insights": insight_rows, "insight_count": len(insight_rows),
        "habit_days": day_letters, "habits": habit_rows, "habit_count": len(habit_rows),
        "habit_summary": (f"{habits_done} of {len(d.habits)} done today"
                          + (f" · {consistency}% consistency over 30 days" if consistency is not None else "")),
        "habit_consistency": consistency if consistency is not None else 0,
        "agent": _agent(db, now, tz, academic),
        "status": await _status(request, db),
        "updated": local.strftime("%-I:%M %p"),
    }


def _hm(minutes: int) -> str:
    h, m = divmod(minutes % 1440, 60)
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _tomorrow(t, tz) -> str:
    bits = ["Nothing scheduled" if t.events == 0 else _plural(t.events, "event")
            + (f" from {_time(t.first_event_at, tz)}" if t.first_event_at else "")]
    if t.tasks_due:
        bits.append(f"{_plural(t.tasks_due, 'task')} due")
    return " · ".join(bits)


def _agent(db: Session, now: datetime, tz, academic) -> dict:
    """What the Agent is doing now, what it finished, and its latest journal entries (nothing academic)."""
    working, results = [], []
    for t in db.scalars(select(AgentTask).where(AgentTask.status.in_(OPEN_AGENT)).order_by(AgentTask.id.desc()).limit(10)):
        if academic(t.title, t.objective, t.current_action, t.project):
            continue
        plan = t.plan or []
        done = sum(1 for s in plan if s.get("done"))
        working.append({
            "title": t.title, "status": t.status.replace("_", " "),
            "detail": t.current_action or ("Waiting for your approval" if t.status == "waiting_approval"
                                           else "Waiting to start" if t.status == "queued" else ""),
            "progress": round(100 * done / len(plan)) if plan else 0,
            "steps": f"Step {min(done + 1, len(plan))} of {len(plan)}" if plan else "",
            "time": "started " + _ago(t.started_at, now, tz) if t.started_at else "queued",
        })
    for t in db.scalars(select(AgentTask).where(AgentTask.status.in_(DONE_AGENT)).order_by(AgentTask.finished_at.desc().nullslast(), AgentTask.id.desc()).limit(10)):
        if academic(t.title, t.objective, t.result, t.project):
            continue
        summary = (t.result or t.error or "").strip().replace("\n", " ")
        results.append({"title": t.title, "status": t.status, "kind": t.kind,
                        "summary": summary[:220] + ("…" if len(summary) > 220 else ""),
                        "time": _ago(t.finished_at, now, tz) if t.finished_at else ""})
        if len(results) == 4:
            break
    history = [{"action": a.action, "outcome": a.outcome or "", "status": a.status.replace("_", " "),
                "category": a.category.capitalize(), "time": _ago(a.at, now, tz)}
               for a in insights_svc.agent_activity(db, limit=8)]
    return {"working": working, "working_count": len(working), "results": results, "result_count": len(results),
            "history": history, "history_count": len(history)}


# ---------- weather ----------

async def weather(request, db: Session, args: dict) -> dict:
    """Now, the next 12 hours, what changes, what to wear. A note instead when weather isn't available."""
    out = {"ok": False, "message": "", "place": "", "temp": "", "unit": "", "condition": "", "symbol": "",
           "high": "", "low": "", "feels": "", "wind": "", "rain": "", "humidity": "", "summary": "",
           "hours": [], "changes": [], "change_count": 0, "wear": [], "bring": "", "stale": False}
    try:
        from app.integrations.weather import service as wx
        w = await wx.report(request.app.state.weather, db, "today", hide_academic=True)
    except Exception:  # noqa: BLE001 - an outage shows a note, never made-up numbers
        return {**out, "message": "Weather isn’t available right now. It tries again on the next refresh."}
    if not w.get("enabled"):
        return {**out, "message": "Weather is turned off. Turn it on in Settings → Weather."}
    if w.get("needs_location"):
        return {**out, "message": w.get("message") or "Set your location in Settings → Weather."}
    cur, a = w["current"], w.get("analysis") or {}
    hrs = []
    for h in w.get("hourly", [])[:12]:
        t = datetime.fromisoformat(h["time"])
        hrs.append({"label": t.strftime("%-I %p"), "temp": h["temp"], "rain": h.get("precip_prob") or 0,
                    "symbol": h.get("symbol", ""), "windy": bool(h.get("windy"))})
    changes = [{"text": c["text"], "severity": c.get("severity", "info")} for c in a.get("changes", [])]
    changes += [{"text": str(x.get("title") or x.get("event") or x), "severity": "warning"}
                for x in (w.get("alerts") or [])[:2]]
    return {**out, "ok": True, "place": (w.get("location") or {}).get("name", ""),
            "temp": f"{cur['temp']}°", "unit": cur.get("unit", ""), "condition": cur.get("condition", ""),
            "symbol": cur.get("symbol", ""),
            "high": f"{cur['high']}°" if cur.get("high") is not None else "",
            "low": f"{cur['low']}°" if cur.get("low") is not None else "",
            "feels": f"{cur['feels']}°", "wind": str(cur.get("wind") or ""),
            "rain": f"{cur['precip_prob']}%" if cur.get("precip_prob") is not None else "",
            "humidity": f"{cur['humidity']}%" if cur.get("humidity") is not None else "",
            "summary": a.get("summary", ""), "hours": hrs, "changes": changes, "change_count": len(changes),
            "wear": a.get("wear", []), "bring": ", ".join(a.get("bring", [])), "stale": bool(w.get("stale"))}


# ---------- analytics (7 / 30 / 90 days) ----------

def analytics(db: Session, args: dict) -> dict:
    try:
        days = int(float(args.get("days") or 7))
    except (TypeError, ValueError):
        days = 7
    days = days if days in productivity_svc.RANGES else 7
    p = productivity_svc.report(db, days)
    tz = user_tz(db)
    today = local_today(tz)
    fmt = "%a" if days <= 7 else "%b %-d"

    tracked = [f for f in p.focus if f.tracked]
    focus_total = hours(p.focus_total_seconds // 60)
    focus_delta = ""
    if p.focus_previous_seconds is not None and (p.focus_previous_seconds or p.focus_total_seconds):
        prev = p.focus_previous_seconds
        focus_delta = ("same as before" if prev == p.focus_total_seconds else
                       f"{'up' if p.focus_total_seconds > prev else 'down'} from {hours(prev // 60)}")

    done_prev = p.tasks_completed_previous
    habit_days = habits_svc.daily_completion(db, today - timedelta(days=days - 1), today)
    known = [x for x in habit_days if x.total]
    habit_rate = round(100 * sum(x.completed for x in known) / sum(x.total for x in known)) if known else None

    t = p.time
    busy = [s for s in t.slices if s.minutes > 0 and s.kind != "free"]
    busy_total = sum(s.minutes for s in busy) or 1
    open_tasks = [x for x in academic_filter.non_academic_tasks(list(db.scalars(select(Task))))
                  if x.status != TaskStatus.completed]
    return {
        "days": days,
        "focus": {"total": focus_total, "delta": focus_delta, "has": any(f.total_seconds for f in tracked),
                  "note": f"{p.focus_tracked_days} of {days} days tracked" if p.focus_tracked_days < days else "",
                  "labels": [f.day.strftime(fmt) for f in tracked],
                  "tasks": [round(f.task_seconds / 3600, 2) for f in tracked],
                  "habits": [round(f.habit_seconds / 3600, 2) for f in tracked]},
        "tasks": {"done": p.tasks_completed, "added": p.tasks_created, "open": len(open_tasks),
                  "delta": f"{done_prev} the {days} days before",
                  "on_time": f"{round(p.on_time_rate * 100)}% on time" if p.on_time_rate is not None else "",
                  "labels": [x.day.strftime(fmt) for x in p.tasks],
                  "completed": [x.completed for x in p.tasks],
                  "carried": [x.carried_over or 0 for x in p.tasks],
                  "has_carried": any(x.carried_over for x in p.tasks)},
        "time": {"busy": hours(t.busy_minutes), "free": hours(t.free_minutes),
                 "slices": [{"label": s.label, "time": hours(s.minutes), "share": round(100 * s.minutes / busy_total),
                             "color": PALETTE[k % len(PALETTE)]} for k, s in enumerate(busy[:6])],
                 "has": bool(busy)},
        "habits": {"rate": f"{habit_rate}%" if habit_rate is not None else "–", "has": bool(known),
                   "labels": [x.day.strftime(fmt) for x in habit_days],
                   "percent": [round(100 * x.completed / x.total) if x.total else 0 for x in habit_days]},
    }


# ---------- actions ----------

def task_timer(db: Session, args: dict) -> dict:
    """start | pause | complete one task (the same service calls as the To-Do List)."""
    from app.services.openui.page_data import DataError, _id
    act = str(args.get("action") or "")
    fn = {"start": tasks_svc.start_task, "pause": tasks_svc.pause_task, "complete": tasks_svc.complete_task}.get(act)
    if fn is None:
        raise DataError("action must be start, pause or complete")
    t = fn(db, _id(args))
    return {"ok": True, "title": t.title, "action": act}


def notification_read(db: Session, args: dict) -> dict:
    """Dismiss one notification (marks it read; it stays in the app's notification list)."""
    from app.services.openui.page_data import DataError, _id
    n = db.get(Notification, _id(args))
    if n is None:
        raise DataError("That notification is gone.")
    n.read = True
    db.commit()
    return {"ok": True}


async def refresh_insights(request, db: Session, args: dict) -> dict:
    """Ask the local AI (Ollama) for fresh insights now; falls back to the rule-based ones with a note."""
    s = await insights_svc.refresh(request.app.state, db)
    return {"ok": True, "source": s.source, "note": s.note or ""}


ASYNC_READS = {"d3_overview": overview, "d3_weather": weather}
READS = {"d3_analytics": analytics}
ACTIONS = {"d3_task": task_timer, "d3_notification_read": notification_read}
ASYNC_ACTIONS = {"d3_refresh_insights": refresh_insights}
