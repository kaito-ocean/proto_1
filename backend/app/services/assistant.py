"""The background assistant: works through the day while sudoAI is open.

Every minute `tick()` decides, with plain rules, whether anything is due:
- Morning and evening briefings at the times set in Settings → Daily Assistant (written by the local model from
  facts gathered here; a plain-text version is used if the model is unavailable).
- Suggestions ("nudges") when something happens: a deadline is close and nothing is planned for it (with a
  ready-made study block to confirm), Canvas changed (new work, moved deadlines, grades), or two plans overlap.
- Check-ins every N hours (N set in Settings) inside a time window: the model looks at a short snapshot and says
  one useful thing, or stays silent.

Rules
- Nothing is changed without you: suggestions are proposals with Confirm / Skip (in the app chat and Telegram).
- Quiet hours and a daily limit apply to suggestions and check-ins; briefings come at the times you chose.
- Learning: if you skip or ignore the last 5 study suggestions, they pause for a week (you're told, and can resume).
- Everything is delivered to the bell; also to Telegram and macOS notifications if those are on.

Existing reminders (assignment due, overdue task, event soon, habit) keep their own settings; with Telegram on they
are forwarded there too (outside quiet hours).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (ActionStatus, Assignment, Conversation, Habit, Message, Notification, PendingAction, Setting,
                           Task, TaskStatus, utcnow)
from app.db.session import SessionLocal
from app.services import settings as settings_svc
from app.services.common import day_bounds, user_tz

log = logging.getLogger(__name__)

SETTINGS_KEY = "assistant"
STATE_KEY = "assistant_state"
CONVERSATION_CHANNEL = "assistant"
NUDGE_KINDS = ("study", "canvas", "conflict")
ASSISTANT_KINDS = ("briefing_morning", "briefing_evening", "checkin", "nudge_study", "nudge_canvas",
                   "nudge_conflict", "assistant_info", "academic_reminder", "academic_report")
FORWARDED_REMINDERS = ("assignment_due", "task_overdue", "task_reminder", "event_soon", "habit")
BRIEFING_WINDOW = timedelta(hours=3)  # a briefing missed by more than this (Mac asleep, app closed) is skipped
SKIP_PAUSE_AFTER = 5
PAUSE_DAYS = 7


def _hhmm(v: str) -> str:
    time.fromisoformat(v)
    return v


class AssistantSettings(BaseModel):
    enabled: bool = True
    morning_on: bool = True
    morning_time: str = "07:30"
    evening_on: bool = True
    evening_time: str = "21:00"
    checkin_on: bool = True
    checkin_hours: float = Field(default=3.0, ge=0.5, le=12, description="Hours between check-ins")
    checkin_start: str = "09:00"
    checkin_end: str = "20:00"
    quiet_start: str = "22:30"
    quiet_end: str = "07:00"
    max_per_day: int = Field(default=12, ge=1, le=50, description="Suggestions + check-ins per day")
    nudge_study: bool = True
    nudge_canvas: bool = True
    nudge_conflict: bool = True
    deadline_hours: int = Field(default=48, ge=6, le=168)
    telegram: bool = True
    telegram_pictures: bool = True  # briefings, reports and interactive replies also come as a picture
    desktop: bool = True

    @field_validator("morning_time", "evening_time", "checkin_start", "checkin_end", "quiet_start", "quiet_end")
    @classmethod
    def _times(cls, v: str) -> str:
        return _hhmm(v)

    @field_validator("checkin_hours")
    @classmethod
    def _half_hours(cls, v: float) -> float:
        return round(v * 2) / 2  # 0.5-hour steps

    @model_validator(mode="after")
    def _window(self):
        if time.fromisoformat(self.checkin_end) <= time.fromisoformat(self.checkin_start):
            raise ValueError("Check-ins must end after they start")
        return self


def get_settings(db: Session) -> AssistantSettings:
    row = db.get(Setting, SETTINGS_KEY)
    try:
        return AssistantSettings(**(row.value if row and isinstance(row.value, dict) else {}))
    except ValueError:
        return AssistantSettings()


def save_settings(db: Session, patch: dict) -> AssistantSettings:
    merged = AssistantSettings(**{**get_settings(db).model_dump(), **patch})
    _put(db, SETTINGS_KEY, merged.model_dump())
    return merged


def _put(db: Session, key: str, value) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))
    db.commit()


def get_state(db: Session) -> dict:
    row = db.get(Setting, STATE_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def set_state(db: Session, **kw) -> dict:
    value = {**get_state(db), **kw}
    _put(db, STATE_KEY, value)
    return value


# ---------- time helpers ----------

def _at(day: date, hhmm: str, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), tzinfo=tz)


def in_quiet_hours(local: datetime, s: AssistantSettings) -> bool:
    t, a, b = local.time(), time.fromisoformat(s.quiet_start), time.fromisoformat(s.quiet_end)
    return (a <= t or t < b) if a > b else (a <= t < b)


def checkin_slots(day: date, s: AssistantSettings, tz: ZoneInfo) -> list[datetime]:
    """Check-in times for a day: every `checkin_hours` after the window start, up to the window end."""
    start, end = _at(day, s.checkin_start, tz), _at(day, s.checkin_end, tz)
    step = timedelta(hours=s.checkin_hours)
    out, t = [], start + step
    while t <= end:
        out.append(t)
        t += step
    return out


def schedule_status(db: Session, now: datetime | None = None) -> dict:
    """Next briefing / check-in times for the Settings screen."""
    s = get_settings(db)
    tz = user_tz(db)
    local = (now or utcnow()).astimezone(tz)
    st = get_state(db)

    def next_at(hhmm: str, done_key: str) -> str | None:
        t = _at(local.date(), hhmm, tz)
        if t <= local or st.get(done_key) == local.date().isoformat():
            t = _at(local.date() + timedelta(days=1), hhmm, tz)
        return t.strftime("%a %H:%M")

    upcoming = [t for d in (local.date(), local.date() + timedelta(days=1)) for t in checkin_slots(d, s, tz) if t > local]
    paused = {k: v for k, v in (st.get("paused") or {}).items() if v and datetime.fromisoformat(v) > local}
    return {
        "next_morning": next_at(s.morning_time, "morning_done") if s.enabled and s.morning_on else None,
        "next_evening": next_at(s.evening_time, "evening_done") if s.enabled and s.evening_on else None,
        "next_checkin": upcoming[0].strftime("%a %H:%M") if s.enabled and s.checkin_on and upcoming else None,
        "checkins_per_day": len(checkin_slots(local.date(), s, tz)) if s.checkin_on else 0,
        "sent_today": _count_today(db, local),
        "paused": {k: datetime.fromisoformat(v).strftime("%a %b %-d") for k, v in paused.items()},
        "quiet_now": in_quiet_hours(local, s),
    }


def _count_today(db: Session, local: datetime) -> int:
    c = get_state(db).get("sent") or {}
    return int(c.get("count", 0)) if c.get("date") == local.date().isoformat() else 0


def _bump(db: Session, local: datetime, n: int) -> None:
    if n:
        set_state(db, sent={"date": local.date().isoformat(), "count": _count_today(db, local) + n})


# ---------- delivery ----------

class Outbox:
    """Telegram messages waiting to be sent by the async loop (reminder channels run in a worker thread)."""

    def __init__(self):
        self._q: deque = deque(maxlen=50)
        self._lock = threading.Lock()

    def put(self, text_html: str, buttons=None, picture: dict | None = None) -> None:
        """picture: a render request (openui.text.picture_request), drawn and sent after the text."""
        with self._lock:
            self._q.append((text_html, buttons, picture))

    def drain(self) -> list:
        with self._lock:
            items = list(self._q)
            self._q.clear()
        return items


OUTBOX = Outbox()


class TelegramForward:
    """notifications.Channel: also sends the regular reminders to the owner's Telegram (if on, outside quiet hours)."""

    def deliver(self, n: Notification) -> None:
        if n.kind not in FORWARDED_REMINDERS:
            return
        with SessionLocal() as db:
            s = get_settings(db)
            if not (s.enabled and s.telegram) or in_quiet_hours(utcnow().astimezone(user_tz(db)), s):
                return
        from app.channels.telegram.format import esc
        OUTBOX.put(f"🔔 <b>{esc(n.title)}</b>" + (f"\n{esc(n.body)}" if n.body else ""))


def assistant_conversation(db: Session) -> Conversation:
    conv = db.scalar(select(Conversation).where(Conversation.channel == CONVERSATION_CHANNEL,
                                                Conversation.assistant_user_id.is_(None)))
    if conv is None:
        conv = Conversation(title="Daily assistant", channel=CONVERSATION_CHANNEL)
        db.add(conv)
        db.commit()
    return conv


def deliver(db: Session, kind: str, key: str, title: str, body: str, *, action: dict | None = None,
            telegram: bool = True, picture: dict | None = None) -> Notification | None:
    """Bell + the 'Daily assistant' chat (with an optional proposed action) + Telegram. Deduplicated by key."""
    if db.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
        return None
    conv = assistant_conversation(db)
    msg = Message(conversation_id=conv.id, role="assistant", content=f"**{title}**\n\n{body}")
    db.add(msg)
    db.flush()
    pa = None
    if action:
        pa = PendingAction(conversation_id=conv.id, message_id=msg.id, tool_name=action["tool"],
                           arguments=action["arguments"], summary=action["summary"][:500])
        db.add(pa)
    n = Notification(kind=kind, dedupe_key=key, title=title[:300], body=body, link="assistant")
    db.add(n)
    conv.updated_at = utcnow()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    s = get_settings(db)
    if telegram and s.telegram:
        from app.channels.telegram.format import esc, md_to_html
        buttons = ([[{"text": "✅ Add", "callback_data": f"act:{pa.id}:c"},
                     {"text": "Skip", "callback_data": f"act:{pa.id}:x"}]] if pa else None)
        from app.services.openui.lang import plain_text
        OUTBOX.put(f"<b>{esc(title)}</b>\n{md_to_html(plain_text(body))}", buttons,
                   picture=picture_for(db, picture, title))
    n.action_id = pa.id if pa else None  # (plain attribute, for callers that track suggestions)
    return n


def picture_for(db: Session, tree: dict | None, title: str | None = None) -> dict | None:
    """A picture request for Telegram, if pictures are on and there's something to draw."""
    if not tree or not get_settings(db).telegram_pictures:
        return None
    from app.services.openui import text as openui_text
    return openui_text.picture_request(db, tree, title)


async def flush_telegram(app_state) -> int:
    items = OUTBOX.drain()
    bot = getattr(app_state, "telegram", None)
    if not items or bot is None:
        return 0
    from app.services.openui import text as openui_text
    sent = 0
    for text, buttons, picture in items:
        if await bot.send_owner(text, buttons):
            sent += 1
            if picture:
                png = await openui_text.render_png(picture)
                if png:
                    await bot.send_owner_photo(png)
    return sent


# ---------- the model ----------

async def write(app_state, system: str, facts: str, max_tokens: int = 400) -> str | None:
    """Ask the local model to phrase something. None if it's unavailable (callers then use plain text)."""
    from app.services.llm.base import ModelOptions
    with SessionLocal() as db:
        ai = settings_svc.get_ai(db, app_state.config)
    opts = ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=0.4, max_tokens=max_tokens,
                        context_length=ai.context_length, think=False)
    parts: list[str] = []

    async def run():
        async for chunk in app_state.llm.stream_chat(
                [{"role": "system", "content": system}, {"role": "user", "content": facts}], opts):
            if chunk.content:
                parts.append(chunk.content)
    try:
        await asyncio.wait_for(run(), timeout=180)
    except Exception as e:
        log.info("Assistant writing skipped: %s", type(e).__name__)
        return None
    text = "".join(parts).strip()
    return text or None


# ---------- facts ----------

def _fmt(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%a %H:%M")


def day_facts(db: Session, day: date, tz: ZoneInfo, now: datetime, evening: bool = False) -> dict:
    from app.services import schedule as schedule_svc
    s, e = day_bounds(day, tz)
    items = [i for i in schedule_svc.get_schedule(db, s, e, tz) if not i.all_day]
    sched = [f"{i.start_at.astimezone(tz):%H:%M}–{i.end_at.astimezone(tz):%H:%M} {i.title}"
             + (f" ({i.location})" if i.location else "") for i in items]
    horizon = now + timedelta(hours=48)
    due = list(db.scalars(select(Assignment).where(Assignment.completed.is_(False), Assignment.due_at.is_not(None),
                                                   Assignment.due_at >= now, Assignment.due_at <= horizon)
                          .order_by(Assignment.due_at)))
    exams = list(db.scalars(select(Assignment).where(Assignment.completed.is_(False), Assignment.kind == "exam",
                                                     Assignment.due_at > horizon,
                                                     Assignment.due_at <= now + timedelta(days=7))
                            .order_by(Assignment.due_at)))
    open_tasks = list(db.scalars(select(Task).where(Task.status != TaskStatus.completed)))
    tasks_today = [t for t in open_tasks if t.due_at and t.due_at < e and t.due_at >= now]
    overdue = [t for t in open_tasks if t.due_at and t.due_at < now]
    from app.services import habits as habits_svc
    habits = []
    for h in db.scalars(select(Habit).where(Habit.active.is_(True))):
        logs = habits_svc.logs_between(db, h.id, day, day + timedelta(days=1))
        habits.append((h.name, any(habits_svc.is_done(h, l) for l in logs)))
    done_today = [t.title for t in db.scalars(select(Task).where(Task.completed_at >= s, Task.completed_at < e))]
    return {
        "date": day.strftime("%A, %B %-d"),
        "schedule": sched,
        "due_soon": [f"{a.title} ({a.course_name}) — due {_fmt(a.due_at, tz)}" for a in due[:8]],
        "exams_this_week": [f"{a.title} ({a.course_name}) — {_fmt(a.due_at, tz)}" for a in exams[:5]],
        "tasks_due_today": [t.title for t in tasks_today[:8]],
        "overdue_tasks": [t.title for t in overdue[:5]],
        "habits_done": [n for n, d in habits if d],
        "habits_left": [n for n, d in habits if not d],
        **({"completed_today": done_today[:10]} if evening else {}),
    }


def agent_facts(db: Session, day: date, evening: bool) -> dict:
    """Extra briefing facts from the agent's analysis (Settings → Agent → briefing insights). All computed."""
    from app.agent import daily, settings as agent_settings
    if not agent_settings.get(db).briefing_insights:
        return {}
    a = daily.analyze(db, 2)
    target = (day + timedelta(days=1)) if evening else day
    out = {"conflicts": [c["conflict"] for c in a["conflicts"] if c["date"] == target.isoformat()],
           "suggestions": a["suggestions"][:3],
           "neglected_habits": [h["name"] for h in a["habits"] if h.get("neglected")]}
    if evening:
        t = daily.time_allocation(db, day)
        alloc = [f"{k}: {v} min" for k, v in list(t["calendar_minutes_by_category"].items())[:4]]
        alloc += [f"{k} sessions: {v} min" for k, v in t["habit_session_minutes"].items()]
        out["time_allocation"] = alloc
        if t["calendar_minutes_by_category"]:
            top = next(iter(t["calendar_minutes_by_category"]))
            out["observations"] = [f"Most scheduled time today went to {top}."]
    else:
        from app.db.models import Discovery
        since = utcnow() - timedelta(days=2)
        out["discoveries"] = [f"{d.topic} — {d.description[:100]}" for d in db.scalars(
            select(Discovery).where(Discovery.dismissed.is_(False), Discovery.created_at >= since)
            .order_by(Discovery.score.desc()).limit(2))]
    return {k: v for k, v in out.items() if v}


def facts_text(f: dict) -> str:
    lines = [f"Date: {f['date']}"]
    for key, label in (("schedule", "Schedule"), ("due_soon", "Due in the next 48 hours"),
                       ("exams_this_week", "Exams later this week"), ("tasks_due_today", "Tasks due today"),
                       ("overdue_tasks", "Overdue tasks"), ("completed_today", "Completed today"),
                       ("habits_done", "Habits done"), ("habits_left", "Habits not done yet"),
                       ("conflicts", "Schedule conflicts"), ("time_allocation", "Where time went today"),
                       ("observations", "Observations"), ("neglected_habits", "Habits slipping lately"),
                       ("suggestions", "Suggested priorities (computed)"),
                       ("discoveries", "Recent discoveries by the agent")):
        if key in f:
            lines.append(f"{label}: " + ("; ".join(f[key]) if f[key] else "none"))
    return "\n".join(lines)


def plain_briefing(f: dict, evening: bool) -> str:
    """Used when the model is unavailable: the same facts as a list."""
    out = []
    if f["schedule"]:
        out.append(("**Tomorrow:** " if evening else "**Today:** ") + "; ".join(f["schedule"][:6]))
    if f["due_soon"]:
        out.append("**Due soon:** " + "; ".join(f["due_soon"][:5]))
    if f["exams_this_week"]:
        out.append("**Exams this week:** " + "; ".join(f["exams_this_week"]))
    if f["overdue_tasks"]:
        out.append("**Overdue:** " + "; ".join(f["overdue_tasks"]))
    if evening and f.get("completed_today"):
        out.append("**Done today:** " + "; ".join(f["completed_today"]))
    if f["habits_left"]:
        out.append(("**Habits still open today:** " if evening else "**Habits:** ") + ", ".join(f["habits_left"]))
    if f.get("conflicts"):
        out.append("**Conflicts:** " + "; ".join(f["conflicts"]))
    if evening and f.get("time_allocation"):
        out.append("**Time today:** " + "; ".join(f["time_allocation"]))
    if f.get("suggestions"):
        out.append("**Suggested:** " + " ".join(f["suggestions"][:2]))
    if f.get("discoveries"):
        out.append("**Discovered:** " + "; ".join(f["discoveries"]))
    return "\n".join(f"- {x}" for x in out) or "- Nothing scheduled or due. Enjoy the free time."


# ---------- briefings ----------

BRIEFING_PROMPT = (
    "You write {name}'s {which} briefing for a phone notification. Use ONLY the facts given; never invent events, "
    "times, tasks or advice about things not listed. Under 120 words. Format: one short greeting line, then 3-6 "
    "Markdown bullet points (most important first, keep times exactly as written), then one line starting with "
    "'Focus:' giving a single concrete suggestion based on the facts. {extra}")


def briefing_picture(db: Session, day: date, evening: bool) -> dict | None:
    """The briefing as a picture (OpenUI tree, from live data): the day's events and the tasks that matter, and in
    the evening a chart of tasks done this week."""
    from app.services import insights
    from app.services import schedule as schedule_svc
    from app.services.openui import library
    tz = user_tz(db)
    s, e = day_bounds(day, tz)
    now = utcnow()
    items = [i for i in schedule_svc.get_schedule(db, s, e, tz) if not i.all_day and (evening or i.end_at > now)][:6]
    tasks = [t for t in db.scalars(select(Task).where(Task.status != TaskStatus.completed, Task.due_at.is_not(None),
                                                      Task.due_at < e).order_by(Task.due_at))][:4]
    q = lambda x: json.dumps(str(x), ensure_ascii=False)
    names, lines = [], []
    if items:
        names.append("evTitle")
        lines.append(f'evTitle = TextContent({q("Tomorrow" if evening else "Today")}, "large")')
        for n, i in enumerate(items):
            names.append(f"e{n}")
            lines.append(f"e{n} = EventCard({q(i.id)})")
    if tasks:
        names.append("tTitle")
        lines.append(f'tTitle = TextContent({q("Due by tomorrow night" if evening else "Due today or overdue")}, "large")')
        for n, t in enumerate(tasks):
            names.append(f"t{n}")
            lines.append(f"t{n} = TaskCard({t.id})")
    if evening:
        week = insights._show_source(db, "tasks_week")
        if week:
            names.append("week")
            lines.append("week = " + week.split("c = ", 1)[1])
    if not names:
        return None
    r = library.render(db, f"root = Stack([{', '.join(names)}])\n" + "\n".join(lines))
    return r["tree"] if r["ok"] else None


async def briefing(app_state, which: str, now: datetime | None = None, force: bool = False) -> dict | None:
    now = now or utcnow()
    with SessionLocal() as db:
        s = get_settings(db)
        tz = user_tz(db)
        local = now.astimezone(tz)
        evening = which == "evening"
        day = local.date() + timedelta(days=1) if evening else local.date()
        f = day_facts(db, local.date(), tz, now, evening=evening)
        if evening:
            tomorrow = day_facts(db, day, tz, now)
            f["schedule"] = tomorrow["schedule"]  # what tomorrow looks like
        name = settings_svc.get_general(db).user_name or "the user"
        try:
            f.update(agent_facts(db, local.date(), evening))
        except Exception:
            log.exception("Agent briefing insights failed")
    extra = ("It's the evening: briefly acknowledge what got done, mention habits still open today, then what "
             "tomorrow looks like and what to prepare tonight. The Schedule is tomorrow's." if evening else
             "It's the morning: what today looks like and what to do first.")
    extra += (" If schedule conflicts or suggested priorities are listed, include them; if a recent discovery is "
              "listed, mention one in a short line. Use the time-allocation facts only as given.")
    text = await write(app_state, BRIEFING_PROMPT.format(name=name, which=which, extra=extra), facts_text(f)) \
        or plain_briefing(f, evening)
    # Weather Today (morning) / Tomorrow's Weather (evening), from the real forecast; skipped if unavailable.
    from app.integrations.weather import service as weather
    with SessionLocal() as db:
        wx_text = await weather.briefing_section(
            app_state, db, which, ai_write=lambda sys, facts: write(app_state, sys, facts, max_tokens=90))
    if wx_text:
        text = f"{text}\n\n{wx_text}"
    title = "Good evening — your day in review" if evening else "Good morning — here's your day"
    key = f"briefing:{which}:{local.date().isoformat()}" + (f":{now.timestamp():.0f}" if force else "")
    with SessionLocal() as db:
        try:
            picture = briefing_picture(db, day, evening)
        except Exception:  # a picture must never stop the briefing
            log.exception("Briefing picture failed")
            picture = None
        n = deliver(db, f"briefing_{which}", key, title, text, picture=picture)
        set_state(db, **{f"{which}_done": local.date().isoformat()})
        if evening and not force:
            academic_reports(db, local)
    return {"title": title, "body": text} if n else None


def academic_reports(db: Session, local: datetime) -> None:
    """With the evening review: the weekly report on Sundays, the monthly report on the 1st (if switched on)."""
    try:
        from app.academic import analytics
        from app.academic import settings as acad
        s = acad.get(db)
        tz = local.tzinfo
        if s.weekly_report and local.weekday() == 6:
            r = analytics.weekly(db, tz)
            deliver(db, "academic_report", f"report:weekly:{local.date().isoformat()}", "Your academic week",
                    analytics.report_text("weekly", r))
        if s.monthly_report and local.day == 1:
            r = analytics.monthly(db, tz)
            deliver(db, "academic_report", f"report:monthly:{local:%Y-%m}", "Your academic month",
                    analytics.report_text("monthly", r))
    except Exception:
        log.exception("Academic report failed")


# ---------- nudges ----------

def _paused(db: Session, kind: str, local: datetime) -> bool:
    until = (get_state(db).get("paused") or {}).get(kind)
    return bool(until and datetime.fromisoformat(until) > local)


def _planned(db: Session, a: Assignment, now: datetime, tz: ZoneInfo) -> bool:
    """Is there already something in the calendar for this work before it's due?"""
    from app.services import schedule as schedule_svc
    if a.due_at <= now:
        return True
    items = schedule_svc.get_schedule(db, now, a.due_at, tz)
    words = {w for w in (a.title or "").lower().split() if len(w) > 3} | {(a.course_name or "").lower()}
    for i in items:
        t = i.title.lower()
        if (a.title or "").lower()[:20] in t or (a.course_name and a.course_name.lower() in t and "study" in t) or \
                (words and sum(1 for w in words if w and w in t) >= 2):
            return True
    return False


async def study_nudges(app_state, s: AssistantSettings, now: datetime, budget: int) -> int:
    from app.ai.tools import TOOLS, ToolContext, describe, parse_args
    from app.services import scheduling_engine as engine
    from app.services.week_planner import _points, estimate_minutes
    made = 0
    with SessionLocal() as db:
        tz = user_tz(db)
        local = now.astimezone(tz)
        if _paused(db, "study", local):
            return 0
        rows = list(db.scalars(select(Assignment).where(
            Assignment.completed.is_(False), Assignment.due_at.is_not(None), Assignment.due_at > now,
            Assignment.due_at <= now + timedelta(hours=s.deadline_hours)).order_by(Assignment.due_at)))
        points = _points(db, rows)
        gcal = getattr(app_state, "gcal", None)
        google_on = bool(gcal is not None and gcal.auth.connected)
        for a in rows:
            if made >= budget:
                break
            if a.course and a.course.archived:
                continue
            key = f"nudge:study:{a.id}:{a.due_at:%Y%m%d%H%M}"
            if db.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
                continue
            est = estimate_minutes(a.kind, points.get(a.canvas_assignment_id))
            if est <= 30 or _planned(db, a, now, tz):
                continue
            minutes = min(est, 120)
            last_day = min(a.due_at.astimezone(tz).date(), local.date() + timedelta(days=2))
            r = await engine.find_slots(db, gcal if google_on else None, start_date=local.date(), end_date=last_day,
                                        duration_min=minutes, activity="study", count=1)
            due_text = a.due_at.astimezone(tz).strftime("%a %b %-d, %H:%M")
            head = f"Plan time for {a.title}?"
            if not r["slots"]:
                deliver(db, "nudge_study", key, head,
                        f"**{a.title}** ({a.course_name}) is due {due_text} and nothing is planned for it, but "
                        f"I found no free {minutes}-minute block before then in your study hours. Consider moving "
                        "something or starting in a shorter session.")
                made += 1
                continue
            slot = r["slots"][0]
            name = "create_calendar_event" if google_on else "create_event"
            raw = {"title": f"Study: {a.title}"[:300], "start": slot["start"], "end": slot["end"]}
            if name == "create_event":
                raw["category"] = "study"
            tool = TOOLS[name]
            ctx = ToolContext(db=db, tz=tz, gcal=gcal, gsync=getattr(app_state, "gsync", None))
            try:
                summary = describe(tool, ctx, parse_args(tool, raw, tz))
            except Exception as e:
                log.info("Study suggestion skipped: %s", type(e).__name__)
                continue
            n = deliver(db, "nudge_study", key, head,
                        f"**{a.title}** ({a.course_name}) is due {due_text} and nothing is planned for it yet. "
                        f"Free slot: **{slot['label']}** ({minutes} min). Add a study block?",
                        action={"tool": name, "arguments": raw, "summary": summary})
            if n:
                st = get_state(db)
                set_state(db, study_actions=(st.get("study_actions") or [])[-30:] + [n.action_id])
                made += 1
    return made


def canvas_nudge(s: AssistantSettings, now: datetime) -> int:
    from app.db.models import CanvasSyncRun
    with SessionLocal() as db:
        st = get_state(db)
        last = st.get("canvas_run_seen")
        runs = list(db.scalars(select(CanvasSyncRun).where(CanvasSyncRun.status.in_(("ok", "partial")))
                               .order_by(CanvasSyncRun.id)))
        if not runs:
            return 0
        if last is None:  # first time: start from now, don't announce everything already synced
            set_state(db, canvas_run_seen=runs[-1].id)
            return 0
        new = [r for r in runs if r.id > last]
        if not new:
            return 0
        set_state(db, canvas_run_seen=new[-1].id)
        if _paused(db, "canvas", now.astimezone(user_tz(db))):
            return 0
        tz = user_tz(db)
        added, moved, graded = [], [], []
        for r in new:
            if r.kind == "full":
                continue
            ch = r.changes or {}
            added += ch.get("new_assignment_names") or []
            graded += ch.get("graded") or []
            for d in ch.get("deadline_changes") or []:
                to = datetime.fromisoformat(d["to"]).astimezone(tz).strftime("%a %b %-d %H:%M") if d.get("to") else \
                    "no due date"
                moved.append(f"{d['name']} → {to}")
        lines = []
        if added:
            lines.append("**New:** " + "; ".join(added[:6]) + (f" (+{len(added) - 6} more)" if len(added) > 6 else ""))
        if moved:
            lines.append("**Deadline changed:** " + "; ".join(moved[:6]))
        if graded:
            lines.append("**Graded:** " + "; ".join(graded[:6]))
        if not lines:
            return 0
        return 1 if deliver(db, "nudge_canvas", f"nudge:canvas:{new[-1].id}", "Canvas update",
                            "\n".join(f"- {l}" for l in lines)) else 0


def conflict_nudge(s: AssistantSettings, now: datetime) -> int:
    from app.services import schedule as schedule_svc
    made = 0
    with SessionLocal() as db:
        tz = user_tz(db)
        local = now.astimezone(tz)
        if _paused(db, "conflict", local):
            return 0
        for day in (local.date(), local.date() + timedelta(days=1)):
            s_, e_ = day_bounds(day, tz)
            items = [i for i in schedule_svc.get_schedule(db, max(s_, now), e_, tz) if schedule_svc.is_busy(i)]
            by_id = {i.id: i for i in items}
            pairs = sorted({tuple(sorted((i.id, j))) for i in items for j in i.conflicts_with if j in by_id})
            if not pairs:
                continue
            text = [f"{by_id[a].title} ({by_id[a].start_at.astimezone(tz):%H:%M}) overlaps {by_id[b].title} "
                    f"({by_id[b].start_at.astimezone(tz):%H:%M})" for a, b in pairs[:4]]
            key = f"nudge:conflict:{day.isoformat()}:" + "|".join(f"{a},{b}" for a, b in pairs)[:150]
            when = "today" if day == local.date() else "tomorrow"
            if deliver(db, "nudge_conflict", key, f"Schedule clash {when}", "\n".join(f"- {t}" for t in text)):
                made += 1
    return made


def academic_reminders(now: datetime) -> int:
    """Deadline/exam reminders at your chosen days, overdue steps, flashcards due — one combined message."""
    try:
        from app.academic import analytics
        from app.services import notifications as notif
        with SessionLocal() as db:
            tz = user_tz(db)
            lines = analytics.due_reminders(db, tz, now, daily_plan_reminder_on=notif.get_settings(db).assignments)
            if lines:
                deliver(db, "academic_reminder", f"academic:digest:{now:%Y%m%d%H%M}", "Academic reminders",
                        "\n".join(f"- {x}" for x in lines))
            return len(lines)
    except Exception:
        log.exception("Academic reminders failed")
        return 0


def learn(now: datetime) -> None:
    """Pause study suggestions for a week if the last 5 were skipped or ignored (ignored = no answer in 24 h)."""
    with SessionLocal() as db:
        st = get_state(db)
        ids = [i for i in (st.get("study_actions") or []) if i]
        if len(ids) < SKIP_PAUSE_AFTER:
            return
        tz = user_tz(db)
        last = [db.get(PendingAction, i) for i in ids[-SKIP_PAUSE_AFTER:]]
        def declined(pa):
            if pa is None:
                return False
            if pa.status == ActionStatus.rejected:
                return True
            return pa.status == ActionStatus.pending and now - pa.created_at > timedelta(hours=24)
        if all(declined(pa) for pa in last):
            until = (now.astimezone(tz) + timedelta(days=PAUSE_DAYS)).isoformat()
            set_state(db, paused={**(st.get("paused") or {}), "study": until}, study_actions=[])
            deliver(db, "assistant_info", f"assistant:paused:study:{now.date().isoformat()}",
                    "Pausing study suggestions for a week",
                    "You skipped the last few study-time suggestions, so I'll stop suggesting them for a week. "
                    "Turn them back on anytime in Settings → Daily Assistant.")


# ---------- check-ins ----------

CHECKIN_PROMPT = (
    "You are {name}'s personal assistant, checking in during the day. Look at the snapshot. If there is something "
    "genuinely useful and timely to say (e.g. a free block now and work due soon, something starting soon that needs "
    "preparation, an open habit with time left), write ONE short message of at most 2 sentences, directly to {name}, "
    "using only the snapshot's facts and times exactly as written. If nothing is worth interrupting for, reply with "
    "exactly: NOTHING")


def _dur(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m} min" if h and m else (f"{h} h" if h else f"{m} min")


async def checkin(app_state, now: datetime | None = None, force: bool = False) -> dict:
    from app.services import scheduling_engine as engine
    now = now or utcnow()
    with SessionLocal() as db:
        tz = user_tz(db)
        local = now.astimezone(tz)
        f = day_facts(db, local.date(), tz, now)
        upcoming = [x for x in f["schedule"] if x[:5] >= local.strftime("%H:%M")][:4]
        gcal = getattr(app_state, "gcal", None)
        free = await engine.free_periods(db, gcal if gcal is not None and gcal.auth.connected else None,
                                         local.date(), now=local)
        name = settings_svc.get_general(db).user_name or "the user"
    snapshot = "\n".join([
        f"Now: {local:%A %H:%M}",
        "Coming up today: " + ("; ".join(upcoming) or "nothing"),
        "Free time left today: " + ("; ".join(f"{x['start']}–{x['end']} ({_dur(x['minutes'])})" for x in free["free"][:4])
                                    or "none"),
        "Due in the next 48 hours: " + ("; ".join(f["due_soon"]) or "none"),
        "Tasks due today: " + ("; ".join(f["tasks_due_today"]) or "none"),
        "Overdue tasks: " + ("; ".join(f["overdue_tasks"]) or "none"),
        "Habits not done yet today: " + (", ".join(f["habits_left"]) or "none"),
    ])
    reply = await write(app_state, CHECKIN_PROMPT.format(name=name), snapshot, max_tokens=160)
    if not reply or reply.strip().strip(".").upper().startswith("NOTHING"):
        return {"said": None}
    with SessionLocal() as db:
        key = f"checkin:{local:%Y-%m-%dT%H:%M}" + (f":{now.timestamp():.0f}" if force else "")
        deliver(db, "checkin", key, "Check-in", reply.strip())
    return {"said": reply.strip()}


# ---------- the tick ----------

_tick_lock = asyncio.Lock()


async def tick(app_state, now: datetime | None = None) -> dict:
    """One pass, every minute. Returns what happened (for tests and logs)."""
    if _tick_lock.locked():
        return {"skipped": "busy"}
    async with _tick_lock:
        now = now or utcnow()
        done: dict = {}
        with SessionLocal() as db:
            s = get_settings(db)
            tz = user_tz(db)
            st = get_state(db)
        local = now.astimezone(tz)
        if s.enabled:
            today = local.date().isoformat()
            for which, on, at in (("morning", s.morning_on, s.morning_time), ("evening", s.evening_on, s.evening_time)):
                due_at = _at(local.date(), at, tz)
                if on and st.get(f"{which}_done") != today and due_at <= local < due_at + BRIEFING_WINDOW:
                    done[which] = bool(await briefing(app_state, which, now))
            if not in_quiet_hours(local, s):
                with SessionLocal() as db:
                    left = s.max_per_day - _count_today(db, local)
                if left > 0 and s.nudge_canvas:
                    done["canvas"] = canvas_nudge(s, now)
                    left -= done["canvas"]
                if left > 0 and s.nudge_conflict:
                    done["conflict"] = conflict_nudge(s, now)
                    left -= done["conflict"]
                if left > 0 and s.nudge_study:
                    done["study"] = await study_nudges(app_state, s, now, budget=min(left, 2))
                    left -= done["study"]
                with SessionLocal() as db:
                    _bump(db, local, sum(done.get(k, 0) for k in ("canvas", "conflict", "study")))
                done["academic_reminders"] = academic_reminders(now)
                slots = [t for t in checkin_slots(local.date(), s, tz) if t <= local < t + timedelta(minutes=30)]
                if left > 0 and s.checkin_on and slots:
                    key = slots[-1].isoformat()
                    with SessionLocal() as db:
                        if get_state(db).get("last_checkin") != key:
                            set_state(db, last_checkin=key)
                            done["checkin"] = (await checkin(app_state, now))["said"]
                    if done.get("checkin"):
                        with SessionLocal() as db:
                            _bump(db, local, 1)
            learn(now)
        done["telegram_sent"] = await flush_telegram(app_state)
        return done


def desktop_feed(db: Session, after_id: int | None, now: datetime | None = None) -> dict:
    """New notifications for macOS banners (the Mac app polls this). after_id=None: first poll, nothing old shown."""
    last = db.scalar(select(Notification.id).order_by(Notification.id.desc()).limit(1)) or 0
    s = get_settings(db)
    if after_id is None or not (s.enabled and s.desktop):
        return {"items": [], "last_id": last}
    local = (now or utcnow()).astimezone(user_tz(db))
    quiet = in_quiet_hours(local, s)
    rows = db.scalars(select(Notification).where(Notification.id > after_id).order_by(Notification.id).limit(20))
    items = []
    for n in rows:
        from app.agent.notify import PUSH_KINDS  # agent kinds were already filtered (priority, quiet hours, cap)
        if n.kind.startswith("briefing") or n.kind in PUSH_KINDS or \
                (not quiet and (n.kind in ASSISTANT_KINDS or n.kind in FORWARDED_REMINDERS)):
            body = (n.body or "").replace("**", "")
            items.append({"id": n.id, "title": n.title, "body": body[:400]})
    return {"items": items, "last_id": last}
