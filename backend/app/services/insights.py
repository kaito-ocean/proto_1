"""Dashboard insights: useful observations from your own data, never academic.

Two layers, kept apart:
- `facts()` computes a small, deterministic fact sheet (numbers only, from tasks, focus sessions, habits, the
  calendar and goals; academic items are filtered out or anonymous). `rules()` turns it into plain insights, each
  with the numbers behind it ("why"). These are instant and always available.
- `generate()` asks the local AI (Ollama) to interpret the same fact sheet into a few insights. It runs in the
  background in the morning and evening (and when you press Refresh), never while the Dashboard draws; the result
  is cached. Anything that doesn't pass validation (missing "why", academic words, too long) is dropped; if nothing
  is left, or the AI is off, the rule insights are shown instead.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DailySnapshot, Goal, HabitFrequency, Setting, Task, TaskStatus, utcnow
from app.services import academic_filter
from app.services import focus as focus_svc
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import settings as settings_svc
from app.services import tasks as tasks_svc
from app.services.common import day_bounds, local_today, user_tz

log = logging.getLogger(__name__)

CACHE_KEY = "dashboard_insights"
MAX_ITEMS = 4
MORNING_HOUR, EVENING_HOUR = 6, 17
RETRY_AFTER = timedelta(minutes=30)
# Belt and braces: the fact sheet has no academic data, but an AI line that mentions school anyway is dropped.
ACADEMIC_WORDS = re.compile(r"\b(class(es)?|course|lecture|exam|midterm|final|assignment|homework|syllabus|gpa|grade|"
                            r"canvas|semester|professor|quiz|study|studying|university|school)\b", re.I)

FIELD_NAME = re.compile(r"\b[a-z]+_[a-z_]+\b")  # "tracked_days_this_week": a raw key leaked into the text

Kind = Literal["positive", "attention", "suggestion"]
# What an insight can show under it (interactive, OpenUI). The backend builds it from live data; the AI only picks.
Show = Literal["overdue_tasks", "due_today", "tomorrow", "tasks_week", "focus_week", "completion_times"]
SHOWS = set(Show.__args__)


class Insight(BaseModel):
    text: str
    why: str
    kind: Kind
    show: Show | None = None
    ui: dict | None = None  # the rendered OpenUI tree for `show`, filled in when served (never cached)


class InsightSet(BaseModel):
    source: Literal["ai", "rules"]
    generated_at: datetime | None = None
    slot: str | None = None          # morning | evening | manual (AI only)
    model: str | None = None
    items: list[Insight]
    note: str | None = None          # e.g. why the AI wasn't used this time


# ---------- facts ----------

def _busy_minutes(db: Session, d: date, tz) -> int:
    from app.services.productivity import busy_minutes
    s, e = day_bounds(d, tz)
    return busy_minutes(academic_filter.anonymize(schedule_svc.get_schedule(db, s, e, tz), db), s, e)


def facts(db: Session) -> dict:
    """Numbers only. Every value here is computed from stored data; unknown values are left out, never guessed."""
    tz = user_tz(db)
    general = settings_svc.get_general(db)
    now = utcnow()
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    tasks = academic_filter.non_academic_tasks(list(db.scalars(select(Task))))
    open_tasks = [t for t in tasks if t.status != TaskStatus.completed]
    overdue = sorted((t for t in open_tasks if tasks_svc.overdue(t, now)), key=lambda t: t.due_at)

    ws = habits_svc.week_start(today, general.week_start)
    ws_dt, _ = day_bounds(ws, tz)
    elapsed = (today - ws).days + 1
    prev_ws_dt, _ = day_bounds(ws - timedelta(days=7), tz)
    prev_cut, _ = day_bounds(ws - timedelta(days=7) + timedelta(days=elapsed), tz)
    f: dict = {
        "now": now.astimezone(tz).strftime("%A %d %B %Y, %H:%M"),
        "tasks": {
            "open": len(open_tasks),
            "overdue": len(overdue),
            "oldest_overdue": ({"title": overdue[0].title, "due": overdue[0].due_at.astimezone(tz).strftime("%a %d %b")}
                               if overdue else None),
            "due_today": sum(1 for t in open_tasks if t.due_at and start <= t.due_at < end),
            "completed_today": sum(1 for t in tasks if t.completed_at and start <= t.completed_at < end),
            "completed_this_week_so_far": sum(1 for t in tasks if t.completed_at and t.completed_at >= ws_dt),
            "completed_same_days_last_week": sum(1 for t in tasks if t.completed_at and prev_ws_dt <= t.completed_at < prev_cut),
            "days_into_week": elapsed,
        },
    }
    snap = db.get(DailySnapshot, today - timedelta(days=1))
    if snap is not None:
        f["yesterday"] = {"completed": snap.tasks_completed, "carried_over": snap.tasks_carried_over,
                          "due": snap.tasks_due}

    # Focus: only days since tracking started count (earlier days are unknown, not zero).
    hist = focus_svc.days(db, ws - timedelta(days=7), today)
    this_week = [d for d in hist.days if d.day >= ws and d.tracked]
    last_week = [d for d in hist.days if d.day < ws and d.day < ws - timedelta(days=7) + timedelta(days=elapsed) and d.tracked]
    if this_week:
        f["focus"] = {"timer_minutes_this_week_so_far": sum(d.total_seconds for d in this_week) // 60}
        if len(last_week) == elapsed:
            f["focus"]["timer_minutes_same_days_last_week"] = sum(d.total_seconds for d in last_week) // 60

    habits = []
    for h in habits_svc.list_habits(db):
        logs = habits_svc.logs_between(db, h.id, today - timedelta(days=60), today)
        done = sorted(l.day for l in logs if habits_svc.is_done(h, l))
        st = habits_svc.compute_stats(h, logs, today, general.week_start)
        created = h.created_at.astimezone(tz).date() if h.created_at else today
        habits.append({"name": h.name.strip(), "frequency": h.frequency.value, "streak": st.current_streak,
                       "done_today": st.done_today, "last_done": done[-1].isoformat() if done else None,
                       "days_since_last_done": (today - done[-1]).days if done else None,
                       "age_days": (today - created).days,
                       "done_on_percent_of_days_this_month": round(st.completion_rate_month * 100)})
    f["habits"] = habits

    tomorrow = today + timedelta(days=1)
    past = [_busy_minutes(db, today - timedelta(days=i), tz) for i in range(1, 8)]
    f["schedule"] = {"busy_minutes_tomorrow": _busy_minutes(db, tomorrow, tz),
                     "average_busy_minutes_last_7_days": round(sum(past) / len(past)),
                     "tasks_due_tomorrow": sum(1 for t in open_tasks if t.due_at and end <= t.due_at < end + timedelta(days=1))}

    month_ago, _ = day_bounds(today - timedelta(days=30), tz)
    recent = [t.completed_at.astimezone(tz).hour for t in tasks if t.completed_at and t.completed_at >= month_ago]
    if len(recent) >= 15:  # enough to talk about a pattern
        f["completion_by_time_of_day_last_30_days"] = {
            "morning_before_12": sum(1 for h in recent if h < 12), "afternoon_12_17": sum(1 for h in recent if 12 <= h < 17),
            "evening_after_17": sum(1 for h in recent if h >= 17)}

    from app.agent.daily import _behind
    behind = [g.title for g in db.scalars(select(Goal).where(Goal.completed.is_(False))) if _behind(g, today)]
    if behind:
        f["goals_behind_pace"] = behind
    return f


# ---------- rules ----------

def _h(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{m} min" if not h else f"{h} h" if not m else f"{h} h {m} min"


def rules(f: dict) -> list[Insight]:
    out: list[Insight] = []
    t = f["tasks"]
    if t["overdue"]:
        o = t["oldest_overdue"]
        out.append(Insight(kind="attention",
                           text=f"{t['overdue']} overdue task{'s' if t['overdue'] != 1 else ''} waiting.",
                           why=f"The oldest is “{o['title']}”, due {o['due']}.", show="overdue_tasks"))
    y = f.get("yesterday")
    if y and y["carried_over"] >= 2:
        out.append(Insight(kind="attention", text=f"{y['carried_over']} tasks were carried over from yesterday.",
                           why=f"{y['due']} were due yesterday and {y['completed']} tasks were completed.",
                           show="overdue_tasks"))
    for h in f["habits"]:
        gap = h["days_since_last_done"]
        if h["frequency"] == "daily" and h["age_days"] >= 3 and not h["done_today"] and (gap is None or gap >= 3):
            when = f"last done {gap} days ago" if gap is not None else "not logged yet"
            out.append(Insight(kind="attention", text=f"“{h['name']}” hasn't been logged recently.",
                               why=f"It's a daily habit, {when}; this month it was done on "
                                   f"{h['done_on_percent_of_days_this_month']}% of days."))
            break  # one habit nudge is enough
    s = f["schedule"]
    if s["busy_minutes_tomorrow"] >= s["average_busy_minutes_last_7_days"] + 120:
        out.append(Insight(kind="suggestion", text="Tomorrow looks busier than usual.",
                           why=f"{_h(s['busy_minutes_tomorrow'])} scheduled vs. a {_h(s['average_busy_minutes_last_7_days'])} "
                               f"average over the last 7 days" + (f", and {s['tasks_due_tomorrow']} tasks are due." if s['tasks_due_tomorrow'] else "."),
                           show="tomorrow"))
    done, before = t["completed_this_week_so_far"], t["completed_same_days_last_week"]
    if done + before >= 3 and abs(done - before) >= 2:
        up = done > before
        out.append(Insight(kind="positive" if up else "attention",
                           text=f"You've completed {'more' if up else 'fewer'} tasks than at this point last week.",
                           why=f"{done} so far this week vs. {before} by the same day last week.", show="tasks_week"))
    fo = f.get("focus")
    if fo and "timer_minutes_same_days_last_week" in fo \
            and fo["timer_minutes_this_week_so_far"] + fo["timer_minutes_same_days_last_week"] >= 60:
        a, b = fo["timer_minutes_this_week_so_far"], fo["timer_minutes_same_days_last_week"]
        if abs(a - b) >= 30:
            out.append(Insight(kind="positive" if a > b else "attention",
                               text=f"Your focus time is {'up' if a > b else 'down'} on last week.",
                               why=f"{_h(a)} recorded with timers so far vs. {_h(b)} by the same day last week.",
                               show="focus_week"))
    p = f.get("completion_by_time_of_day_last_30_days")
    if p:
        best = max(p, key=p.get)
        if p[best] >= 0.5 * sum(p.values()):
            label = {"morning_before_12": "mornings", "afternoon_12_17": "afternoons", "evening_after_17": "evenings"}[best]
            out.append(Insight(kind="suggestion", text=f"You finish most tasks in the {label}.",
                               why=f"{p[best]} of {sum(p.values())} tasks completed in the last 30 days.",
                               show="completion_times"))
    for g in f.get("goals_behind_pace", [])[:1]:
        out.append(Insight(kind="attention", text=f"Goal “{g}” is behind pace.",
                           why="Its progress is behind an even pace toward its target date."))
    order = {"attention": 0, "suggestion": 1, "positive": 2}
    return sorted(out, key=lambda i: order[i.kind])[:MAX_ITEMS]


# ---------- AI ----------

PROMPT = """You write short, useful observations for a personal dashboard, from the user's own data (JSON below).
Rules:
- Use ONLY the facts given. Never invent numbers, events, people or tasks. If something isn't in the facts, don't say it.
- Prefer specific patterns, problems and practical improvements over generic motivation. No pep talk.
- Each item: "text" (one sentence, max 120 characters), "why" (the numbers from the facts behind it, max 160
  characters), "kind": "positive", "attention" or "suggestion".
- Write "why" in plain words for a person, e.g. "6 this week vs. 1 by the same day last week" or "done on 0% of
  days this month". Never show field names, underscores or raw decimals.
- Don't comment on how much data exists or how long tracking has run; only on what the data shows.
- At most 4 items, most useful first. Never mention school, classes or studying.
- Optional "show": what the app should display under the item, one of "overdue_tasks", "due_today", "tomorrow"
  (tomorrow's calendar), "tasks_week" (tasks done per day vs last week), "focus_week" (timer hours per day vs last
  week), "completion_times" (when tasks get done). Only when it matches the item; the app fills in the real data.
Reply with JSON only: {"insights": [{"text": "...", "why": "...", "kind": "attention", "show": "overdue_tasks"}]}"""


def validate(raw) -> list[Insight]:
    items = raw.get("insights") if isinstance(raw, dict) else None
    out: list[Insight] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        text = " ".join(str(it.get("text") or "").split())
        why = " ".join(str(it.get("why") or "").split())
        kind = str(it.get("kind") or "").lower()
        if not text or not why or kind not in ("positive", "attention", "suggestion"):
            continue
        if len(text) > 160 or len(why) > 220 or ACADEMIC_WORDS.search(text + " " + why) or FIELD_NAME.search(text + " " + why):
            continue
        show = it.get("show")
        out.append(Insight(text=text, why=why, kind=kind, show=show if show in SHOWS else None))
    return out[:MAX_ITEMS]


# ---------- what an insight shows (OpenUI, from live data) ----------

def _show_source(db: Session, key: str) -> str | None:
    tz = user_tz(db)
    now = utcnow()
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    q = lambda x: json.dumps(str(x), ensure_ascii=False)
    if key in ("overdue_tasks", "due_today"):
        open_tasks = [t for t in academic_filter.non_academic_tasks(list(db.scalars(select(Task))), db)
                      if t.status != TaskStatus.completed]
        if key == "overdue_tasks":
            picked = sorted((t for t in open_tasks if tasks_svc.overdue(t, now)), key=lambda t: t.due_at)
        else:
            picked = sorted((t for t in open_tasks if t.due_at and start <= t.due_at < end), key=lambda t: t.due_at)
        if not picked:
            return None
        names = [f"t{i}" for i in range(min(3, len(picked)))]
        lines = [f"t{i} = TaskCard({t.id})" for i, t in enumerate(picked[:3])]
        if len(picked) > 3:
            names.append("more")
            lines.append(f'more = Buttons([Button("All {len(picked)} in the To-Do List", @OpenTask({picked[0].id}))])')
        return f"root = Stack([{', '.join(names)}])\n" + "\n".join(lines)
    if key == "tomorrow":
        d = today + timedelta(days=1)
        s, e = day_bounds(d, tz)
        items = [i for i in academic_filter.anonymize(schedule_svc.get_schedule(db, s, e, tz), db)
                 if not i.id.startswith("busy-") and not i.all_day][:4]
        due = sorted((t for t in academic_filter.non_academic_tasks(list(db.scalars(select(Task))), db)
                      if t.status != TaskStatus.completed and t.due_at and s <= t.due_at < e), key=lambda t: t.due_at)[:3]
        lines = [f"e{n} = EventCard({q(i.id)})" for n, i in enumerate(items)]
        lines += [f"t{n} = TaskCard({t.id})" for n, t in enumerate(due)]
        lines.append(f'open = Buttons([Button("Open tomorrow in the Calendar", @OpenCalendar({q(d.isoformat())}))])')
        names = [f"e{n}" for n in range(len(items))] + [f"t{n}" for n in range(len(due))] + ["open"]
        return f"root = Stack([{', '.join(names)}])\n" + "\n".join(lines)
    general = settings_svc.get_general(db)
    ws = habits_svc.week_start(today, general.week_start)
    days = [ws + timedelta(days=i) for i in range((today - ws).days + 1)]
    labels = ", ".join(q(d.strftime("%a")) for d in days)
    if key == "tasks_week":
        tasks = academic_filter.non_academic_tasks(list(db.scalars(select(Task))), db)

        def done_on(d):
            s, e = day_bounds(d, tz)
            return sum(1 for t in tasks if t.completed_at and s <= t.completed_at < e)
        this = ", ".join(str(done_on(d)) for d in days)
        last = ", ".join(str(done_on(d - timedelta(days=7))) for d in days)
        return (f"root = Stack([c])\nc = BarChart([{labels}], [Series(\"This week\", [{this}]), "
                f"Series(\"Last week\", [{last}])], \"grouped\", \"Day\", \"Tasks done\")")
    if key == "focus_week":
        hist = {x.day: x for x in focus_svc.days(db, ws - timedelta(days=7), today).days}

        def hours(d):
            x = hist.get(d)
            return f"{x.total_seconds / 3600:.1f}" if x and x.tracked else "null"
        this = ", ".join(hours(d) for d in days)
        last = ", ".join(hours(d - timedelta(days=7)) for d in days)
        return (f"root = Stack([c])\nc = BarChart([{labels}], [Series(\"This week\", [{this}]), "
                f"Series(\"Last week\", [{last}])], \"grouped\", \"Day\", \"Hours\")")
    if key == "completion_times":
        p = facts(db).get("completion_by_time_of_day_last_30_days")
        if not p:
            return None
        return (f"root = Stack([c])\nc = PieChart([\"Mornings\", \"Afternoons\", \"Evenings\"], "
                f"[{p['morning_before_12']}, {p['afternoon_12_17']}, {p['evening_after_17']}], \"Tasks done, last 30 days\")")
    return None


def with_ui(db: Session, s: InsightSet) -> InsightSet:
    """A copy of the set with each item's `show` drawn from live data (dropped quietly if there's nothing to show)."""
    from app.services.openui import library
    items = []
    for it in s.items:
        ui = None
        if it.show:
            try:
                src = _show_source(db, it.show)
                r = library.render(db, src) if src else None
                ui = r["tree"] if r and r["ok"] else None
            except Exception:  # an attachment must never break the Dashboard
                log.exception("Insight attachment %s failed", it.show)
        items.append(it.model_copy(update={"ui": ui}))
    return s.model_copy(update={"items": items})


def cached(db: Session) -> InsightSet | None:
    row = db.get(Setting, CACHE_KEY)
    if not row or not isinstance(row.value, dict) or not row.value.get("set"):
        return None
    try:
        return InsightSet.model_validate(row.value["set"])
    except ValueError:
        return None


def _save(db: Session, s: InsightSet | None, attempt: datetime) -> None:
    row = db.get(Setting, CACHE_KEY)
    prev = row.value if row and isinstance(row.value, dict) else {}
    value = {"set": s.model_dump(mode="json") if s else prev.get("set"), "last_attempt": attempt.isoformat()}
    if row:
        row.value = value
    else:
        db.add(Setting(key=CACHE_KEY, value=value))
    db.commit()


def current(db: Session) -> InsightSet:
    """What the Dashboard shows: today's AI insights if there are any, else the rule insights (always fresh)."""
    tz = user_tz(db)
    c = cached(db)
    if c and c.generated_at and c.generated_at.astimezone(tz).date() == local_today(tz) and c.items:
        return c
    return InsightSet(source="rules", generated_at=utcnow(), items=rules(facts(db)))


async def generate(db: Session, llm, opts, slot: str) -> InsightSet:
    """Ask the local AI; cache and return the result. Falls back to rules (with a note) when the AI can't help."""
    from app.services.task_ai import AIUnavailable, _ask
    now = utcnow()
    f = facts(db)
    base = rules(f)
    try:
        raw = await _ask(llm, opts, PROMPT, json.dumps({"facts": f, "rule_based_insights": [i.model_dump() for i in base]},
                                                       default=str))
        items = validate(raw)
    except AIUnavailable as e:
        _save(db, None, now)
        return InsightSet(source="rules", generated_at=now, items=base,
                          note=f"The local AI isn't available ({e}). These are from your data.")
    if not items:
        _save(db, None, now)
        return InsightSet(source="rules", generated_at=now, items=base,
                          note="The local AI didn't give usable insights this time. These are from your data.")
    s = InsightSet(source="ai", generated_at=now, slot=slot, model=getattr(opts, "model", None), items=items)
    _save(db, s, now)
    return s


def due_slot(db: Session) -> str | None:
    """'morning' or 'evening' when that slot's insights haven't been made today (and no recent failed attempt)."""
    tz = user_tz(db)
    local = utcnow().astimezone(tz)
    slot = "evening" if local.hour >= EVENING_HOUR else "morning" if local.hour >= MORNING_HOUR else None
    if slot is None:
        return None
    row = db.get(Setting, CACHE_KEY)
    v = row.value if row and isinstance(row.value, dict) else {}
    last = v.get("last_attempt")
    if last and utcnow() - datetime.fromisoformat(last) < RETRY_AFTER:
        return None
    c = cached(db)
    if c and c.generated_at and c.generated_at.astimezone(tz).date() == local.date() and c.slot in (slot, "manual") \
            and (slot == "morning" or c.generated_at.astimezone(tz).hour >= EVENING_HOUR):
        return None
    return slot


# ---------- running it ----------

_lock = None


def _get_lock():
    import asyncio
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def model_options(state, db: Session):
    from app.services.llm.base import ModelOptions
    ai = settings_svc.get_ai(db, state.config)
    return ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=0.3, max_tokens=500,
                        context_length=ai.context_length, think=False)


async def refresh(state, db: Session, slot: str = "manual") -> InsightSet:
    """One generation at a time (the Refresh button and the background loop share this)."""
    async with _get_lock():
        return await generate(db, state.llm, model_options(state, db), slot)


async def tick(state) -> None:
    """Background loop step: make the morning or evening insights once they're due."""
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        slot = due_slot(db)
        if slot:
            await refresh(state, db, slot)


# ---------- agent activity preview ----------

class AgentActivity(BaseModel):
    id: int
    at: datetime
    category: str
    action: str
    status: str
    outcome: str | None = None


def agent_activity(db: Session, limit: int = 7) -> list[AgentActivity]:
    """The Agent's latest journal entries, skipping anything that mentions school or a course by name."""
    from app.db.models import AgentJournal
    courses = academic_filter.Courses.load(db)

    def academic(*texts: str | None) -> bool:
        blob = " ".join(t for t in texts if t)
        return bool(ACADEMIC_WORDS.search(blob)) or courses.in_text(blob)

    out: list[AgentActivity] = []
    seen: set[str] = set()
    for j in db.scalars(select(AgentJournal).order_by(AgentJournal.at.desc()).limit(100)):
        # "system" rows are your own settings changes, not the Agent's work; repeats are shown once (the latest).
        if j.category == "system" or j.action in seen:
            continue
        if academic(j.action, j.task_title, j.outcome, j.purpose, j.project, j.category):
            continue
        seen.add(j.action)
        out.append(AgentActivity(id=j.id, at=j.at, category=j.category, action=j.action[:200], status=j.status,
                                 outcome=(j.outcome or "")[:200] or None))
        if len(out) == limit:
            break
    return out
