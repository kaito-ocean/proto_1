"""Calendar tools for the assistant (Google Calendar + local schedule + availability engine).

Reading tools return short integer `event_ref`s so the model never handles Google's long ids.
Changing tools are confirm-first (except creating events when the user turned confirmation off).
Repeating events: without scope ('this' or 'series') the tool refuses and tells the model to ask the user.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import Field
from sqlalchemy import select

from app.ai.tools import Tool, ToolArgs, ToolContext, ToolError, _fuzzy
from app.db.models import GoogleCalendar, GoogleEvent
from app.integrations.google_calendar import event_service as ev_svc
from app.integrations.google_calendar.calendar_service import describe_rrule
from app.services import schedule as schedule_svc
from app.services import scheduling_engine as engine
from app.services import settings as settings_svc
from app.services.common import day_bounds

DayCode = Literal["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


async def _fresh(ctx: ToolContext) -> None:
    if ctx.gsync is not None:
        await ctx.gsync.ensure_fresh()


def _calendar_id(ctx: ToolContext, name: str | None) -> str | None:
    if not name:
        return None
    cals = list(ctx.db.scalars(select(GoogleCalendar)))
    for c in cals:
        if name.lower() in (c.id.lower(), c.summary.lower()):
            return c.id
    match = [c for c in cals if name.lower() in c.summary.lower()]
    if len(match) == 1:
        return match[0].id
    raise ToolError(f"No calendar called '{name}'. Calendars: " + ", ".join(c.summary for c in cals))


def _event(ctx: ToolContext, ref: int) -> GoogleEvent:
    e = ctx.db.get(GoogleEvent, ref)
    if e is None:
        raise ToolError(f"No calendar event with event_ref {ref}. Call get_calendar_events to find it.")
    return e


def _when(ctx: ToolContext, start: datetime, end: datetime) -> str:
    return f"{ctx.fmt(start)}–{ctx.fmt(end, False)}"


def _rrule(repeat: str | None, days: list[str] | None, until: date | None, start: datetime | date) -> list[str] | None:
    if not repeat:
        return None
    rule = {"daily": "RRULE:FREQ=DAILY", "weekdays": "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
            "monthly": "RRULE:FREQ=MONTHLY"}.get(repeat)
    if repeat == "weekly":
        codes = days or [["MO", "TU", "WE", "TH", "FR", "SA", "SU"][start.weekday()]]
        rule = "RRULE:FREQ=WEEKLY;BYDAY=" + ",".join(codes)
    if until:
        rule += f";UNTIL={until:%Y%m%d}T235959Z"
    return [rule]


def _conflicts(ctx: ToolContext, start: datetime, end: datetime, exclude_ref: int | None = None) -> list[str]:
    items = schedule_svc.get_schedule(ctx.db, start, end, ctx.tz)
    return [i.title for i in items if schedule_svc.is_busy(i) and i.google_ref != exclude_ref
            and i.start_at < end and i.end_at > start]


# ---------- reading ----------

class GetCalendarEventsArgs(ToolArgs):
    start_date: date | None = Field(default=None, description="YYYY-MM-DD; default today")
    end_date: date | None = Field(default=None, description="YYYY-MM-DD inclusive; default = start_date")
    search: str | None = Field(default=None, description="Words in the event title, e.g. 'dentist'. Without dates, "
                                                         "searches the past week and next 30 days")
    calendar: str | None = Field(default=None, description="Calendar name to limit to")


async def get_calendar_events(ctx: ToolContext, a: GetCalendarEventsArgs) -> dict:
    await _fresh(ctx)
    if a.search and not a.start_date and not a.end_date:
        # Looking for a named event without dates ("move my dentist appointment"): look around now.
        start, end = ctx.today - timedelta(days=7), ctx.today + timedelta(days=30)
    else:
        start = a.start_date or ctx.today
        end = a.end_date or start
    if end < start or (end - start).days > 37:
        raise ToolError("end_date must be within 31 days after start_date")
    items = schedule_svc.get_schedule(ctx.db, day_bounds(start, ctx.tz)[0], day_bounds(end, ctx.tz)[1], ctx.tz)
    if a.calendar:
        cid = _calendar_id(ctx, a.calendar)
        items = [i for i in items if i.calendar_id == cid]
    if a.search:
        items = _fuzzy(items, lambda i: f"{i.title} {i.location or ''}", a.search, 50)
    cals = list(ctx.db.scalars(select(GoogleCalendar).order_by(GoogleCalendar.primary.desc())))
    return {
        "calendars": [{"name": c.summary, "primary": c.primary, "can_edit": c.writable, "shown": c.selected} for c in cals],
        "events": [{
            **({"event_ref": i.google_ref} if i.google_ref else {}),
            **({"event_id": i.event_id} if i.event_id else {}),  # proto_1's own events: update_event/delete_event
            "title": i.title,
            # Ready-to-quote text: small models copy this reliably instead of re-deriving dates.
            "when": (f"{i.start_at.astimezone(ctx.tz):%a %b %-d}, all day" if i.all_day else
                     f"{i.start_at.astimezone(ctx.tz):%a %b %-d}, {ctx.fmt(i.start_at, False)}–{ctx.fmt(i.end_at, False)}"),
            "date": i.start_at.astimezone(ctx.tz).date().isoformat(),
            **({"all_day": True} if i.all_day else {"start": ctx.fmt(i.start_at, False), "end": ctx.fmt(i.end_at, False)}),
            "calendar": i.calendar_name or ("Class (from School)" if i.kind == "class" else "This Mac only"),
            **({"location": i.location} if i.location else {}),
            **({"repeating": True} if i.recurring else {}),
            **({"conflict": True} if i.conflicts_with else {}),
            **({"read_only": True} if (i.kind == "google" and not i.writable) or i.kind == "canvas" else {}),
        } for i in items[:80]],
        "count": len(items),
    }


class FindSlotsArgs(ToolArgs):
    duration_minutes: int = Field(ge=5, le=720)
    start_date: date | None = Field(default=None, description="Default today")
    end_date: date | None = Field(default=None, description="Default 6 days after start_date")
    activity: Literal["study", "gym", "any"] = Field(default="any", description="Uses the user's study/gym hours")
    earliest: str | None = Field(default=None, pattern=HHMM, description="Only after this time, HH:MM")
    latest: str | None = Field(default=None, pattern=HHMM, description="Only before this time, HH:MM")
    count: int = Field(default=3, ge=1, le=6)


async def find_available_slots(ctx: ToolContext, a: FindSlotsArgs) -> dict:
    await _fresh(ctx)
    start = a.start_date or ctx.today
    end = a.end_date or start + timedelta(days=6)
    if (end - start).days > 31:
        raise ToolError("Search at most 31 days at once")
    r = await engine.find_slots(ctx.db, ctx.gcal, start_date=start, end_date=end, duration_min=a.duration_minutes,
                                activity=None if a.activity == "any" else a.activity, earliest=a.earliest,
                                latest=a.latest, count=a.count)
    return {"slots": [{"option": n + 1, "when": s["label"], "date": s["date"], "start": s["start"][11:16],
                       "end": s["end"][11:16], "why": ", ".join(s["reasons"])} for n, s in enumerate(r["slots"])],
            **({"note": r["note"]} if r["note"] else {}),
            "buffer_minutes_around_events": r["buffer_min"],
            **({"warning": "Google Calendar unreachable: based on last synced events"} if r["source"] == "cached" else {})}


class FreeTimeArgs(ToolArgs):
    day: date | None = Field(default=None, description="YYYY-MM-DD; default today")
    after: str | None = Field(default=None, pattern=HHMM, description="Only free time after HH:MM")
    before: str | None = Field(default=None, pattern=HHMM, description="Only free time before HH:MM")


async def get_free_time(ctx: ToolContext, a: FreeTimeArgs) -> dict:
    await _fresh(ctx)
    return await engine.free_periods(ctx.db, ctx.gcal, a.day or ctx.today, a.after, a.before)


class AnalyzeArgs(ToolArgs):
    start_date: date | None = Field(default=None, description="Default today")
    days: int = Field(default=1, ge=1, le=14, description="1 = one day, 7 = a week")


async def analyze_schedule(ctx: ToolContext, a: AnalyzeArgs) -> dict:
    await _fresh(ctx)
    return engine.analyze(ctx.db, a.start_date or ctx.today, a.days)


class PlanWeekArgs(ToolArgs):
    start_date: date | None = Field(default=None, description="Default today")
    days: int = Field(default=7, ge=3, le=14)


async def plan_week(ctx: ToolContext, a: PlanWeekArgs) -> dict:
    from app.services.week_planner import week_overview
    await _fresh(ctx)
    return await week_overview(ctx.db, ctx.gcal, a.start_date or ctx.today, a.days)


# ---------- changing ----------

class CreateCalendarEventArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=300)
    start: datetime | None = Field(default=None, description="Local date-time, e.g. 2026-11-27T18:00")
    end: datetime | None = Field(default=None, description="Local date-time; or give duration_minutes")
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    all_day_date: date | None = Field(default=None, description="For all-day events instead of start/end")
    all_day_end_date: date | None = Field(default=None, description="Last day of a multi-day all-day event")
    calendar: str | None = Field(default=None, description="Calendar name; default calendar if omitted")
    location: str | None = None
    description: str | None = None
    guests: list[str] = Field(default=[], description="Email addresses ONLY if the user gave them; Google emails invites")
    repeat: Literal["daily", "weekdays", "weekly", "monthly"] | None = None
    repeat_days: list[DayCode] | None = Field(default=None, description="For weekly, e.g. ['MO','WE']")
    repeat_until: date | None = None
    reminder_minutes: int | None = Field(default=None, ge=0, le=40320)


def _create_input(ctx: ToolContext, a: CreateCalendarEventArgs) -> ev_svc.EventCreateIn:
    prefs = settings_svc.get_scheduling(ctx.db)
    if a.all_day_date:
        return ev_svc.EventCreateIn(title=a.title, all_day=True, start_date=a.all_day_date, end_date=a.all_day_end_date,
                                    calendar_id=_calendar_id(ctx, a.calendar), location=a.location,
                                    description=a.description, attendees=a.guests or None,
                                    recurrence=_rrule(a.repeat, a.repeat_days, a.repeat_until, a.all_day_date),
                                    reminder_minutes=[a.reminder_minutes] if a.reminder_minutes is not None else None)
    if a.start is None:
        raise ToolError("Missing start time. Ask the user when it should be.")
    end = a.end or a.start + timedelta(minutes=a.duration_minutes or prefs.default_duration_min)
    if end <= a.start:
        raise ToolError("The event must end after it starts")
    if a.start < datetime.now(ctx.tz) - timedelta(minutes=5):
        raise ToolError(f"{ctx.fmt(a.start)} is in the past. Check the date with the user.")
    return ev_svc.EventCreateIn(title=a.title, start=a.start, end=end, calendar_id=_calendar_id(ctx, a.calendar),
                                location=a.location, description=a.description, attendees=a.guests or None,
                                recurrence=_rrule(a.repeat, a.repeat_days, a.repeat_until, a.start),
                                reminder_minutes=[a.reminder_minutes] if a.reminder_minutes is not None else None)


async def create_calendar_event(ctx: ToolContext, a: CreateCalendarEventArgs) -> dict:
    data = _create_input(ctx, a)
    item = await ev_svc.create_event(ctx.db, ctx.gcal, data)
    if ctx.gsync:
        await ctx.gsync.ensure_fresh(force=True)
    cal = ctx.db.get(GoogleCalendar, item["_calendar_id"])
    when = (f"{data.start_date}" + (f" to {data.end_date}" if data.end_date else "") + " (all day)") if data.all_day \
        else _when(ctx, data.start, data.end)
    return {"created_in_google_calendar": a.title, "when": when, "calendar": cal.summary if cal else None,
            **({"repeats": describe_rrule(data.recurrence)} if data.recurrence else {}),
            **({"invited": a.guests} if a.guests else {})}


def describe_create(ctx: ToolContext, a: CreateCalendarEventArgs) -> str:
    data = _create_input(ctx, a)
    cal = ctx.db.get(GoogleCalendar, data.calendar_id or ev_svc.default_calendar_id(ctx.db))
    if data.all_day:
        when = f"{data.start_date:%a %b %-d}" + (f" – {data.end_date:%a %b %-d}" if data.end_date else "") + ", all day"
        clash = []
    else:
        when = _when(ctx, data.start, data.end)
        clash = _conflicts(ctx, data.start, data.end)
    text = f"Add “{a.title}” to Google Calendar ({cal.summary if cal else 'default'}): {when}"
    if data.recurrence:
        text += f" · {describe_rrule(data.recurrence)}"
    if a.guests:
        text += f" · invites {', '.join(a.guests)} by email"
    if clash:
        text += f" (overlaps: {', '.join(clash)})"
    return text


class UpdateCalendarEventArgs(ToolArgs):
    event_ref: int = Field(description="From get_calendar_events")
    scope: Literal["this", "series"] | None = Field(default=None, description="Repeating events only: ask the user")
    title: str | None = Field(default=None, min_length=1, max_length=300)
    new_time: str | None = Field(default=None, pattern=HHMM,
                                 description="Move to this time on the SAME day, HH:MM (e.g. 'move it to 3 PM')")
    start: datetime | None = Field(default=None, description="New local date-time, only when the date changes too")
    end: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    location: str | None = None
    description: str | None = None
    guests: list[str] | None = Field(default=None, description="Replaces the guest list")
    repeat: Literal["daily", "weekdays", "weekly", "monthly", "none"] | None = Field(
        default=None, description="Make it repeat (or 'none' to stop repeating)")
    repeat_days: list[DayCode] | None = None
    repeat_until: date | None = None


def _update_input(ctx: ToolContext, a: UpdateCalendarEventArgs) -> tuple[GoogleEvent, ev_svc.EventFields]:
    e = _event(ctx, a.event_ref)
    cal = ctx.db.get(GoogleCalendar, e.calendar_id)
    if not (cal and cal.writable):
        raise ToolError(f"“{e.summary}” is in a calendar the user can only view.")
    if e.recurring_event_id and a.scope is None:
        raise ToolError("This is a repeating event. Ask the user whether to change only this occurrence "
                        "(scope='this') or the whole series (scope='series'), then call again with scope.")
    upd: dict = {}
    for k in ("title", "location", "description"):
        if getattr(a, k) is not None:
            upd[k] = getattr(a, k)
    if a.guests is not None:
        upd["attendees"] = a.guests
    if a.new_time and not a.start:
        h, m = map(int, a.new_time.split(":"))
        upd["start"] = e.start_at.astimezone(ctx.tz).replace(hour=h, minute=m, second=0, microsecond=0)
    if a.start:
        upd["start"] = a.start
    if a.end:
        upd["end"] = a.end
    elif a.duration_minutes:
        upd["end"] = (upd.get("start") or e.start_at) + timedelta(minutes=a.duration_minutes)
    if a.repeat:
        if e.recurring_event_id and a.scope != "series":
            raise ToolError("Repeat rules can only change for the whole series (scope='series').")
        upd["recurrence"] = [] if a.repeat == "none" else _rrule(a.repeat, a.repeat_days, a.repeat_until, e.start_at)
    if not upd:
        raise ToolError("Nothing to change")
    return e, ev_svc.EventFields(**upd)


async def update_calendar_event(ctx: ToolContext, a: UpdateCalendarEventArgs) -> dict:
    e, fields = _update_input(ctx, a)
    title = e.summary
    await ev_svc.update_event(ctx.db, ctx.gcal, a.event_ref, fields, a.scope)
    if ctx.gsync:
        await ctx.gsync.ensure_fresh(force=True)
    return {"updated_in_google_calendar": title, "scope": a.scope or "single", "changed": sorted(fields.model_fields_set)}


def describe_update(ctx: ToolContext, a: UpdateCalendarEventArgs) -> str:
    e, f = _update_input(ctx, a)
    parts = []
    if f.start or f.end:
        dur = e.end_at - e.start_at
        ns = f.start or e.start_at
        ne = f.end or (ns + dur if f.start else e.end_at)
        clash = _conflicts(ctx, ns, ne, exclude_ref=e.id)
        parts.append(f"move from {_when(ctx, e.start_at, e.end_at)} to {_when(ctx, ns, ne)}"
                     + (f" (overlaps: {', '.join(clash)})" if clash else ""))
    if f.title:
        parts.append(f"rename to “{f.title}”")
    if f.location is not None:
        parts.append(f"location → {f.location or 'none'}")
    if f.attendees is not None:
        parts.append("guests → " + (", ".join(f.attendees) or "none") + (" (Google emails them)" if f.attendees else ""))
    if f.recurrence is not None:
        parts.append("repeat → " + (describe_rrule(f.recurrence) or "doesn't repeat"))
    if f.description is not None:
        parts.append("update notes")
    scope = {"this": " (this occurrence only)", "series": " (all occurrences)"}.get(a.scope or "", "")
    return f"Change “{e.summary}”{scope}: " + "; ".join(parts)


class DeleteCalendarEventArgs(ToolArgs):
    event_ref: int
    scope: Literal["this", "series"] | None = Field(default=None, description="Repeating events only: ask the user")


def _delete_check(ctx: ToolContext, a: DeleteCalendarEventArgs) -> GoogleEvent:
    e = _event(ctx, a.event_ref)
    cal = ctx.db.get(GoogleCalendar, e.calendar_id)
    if not (cal and cal.writable):
        raise ToolError(f"“{e.summary}” is in a calendar the user can only view.")
    if e.recurring_event_id and a.scope is None:
        raise ToolError("This is a repeating event. Ask the user whether to delete only this occurrence "
                        "(scope='this') or the whole series (scope='series'), then call again with scope.")
    return e


async def delete_calendar_event(ctx: ToolContext, a: DeleteCalendarEventArgs) -> dict:
    _delete_check(ctx, a)
    r = await ev_svc.delete_event(ctx.db, ctx.gcal, a.event_ref, a.scope)
    if ctx.gsync:
        await ctx.gsync.ensure_fresh(force=True)
    return {"deleted_from_google_calendar": r["deleted"], "scope": r["scope"],
            **({"note": "It had already been deleted in Google Calendar"} if r["already_deleted"] else {})}


def describe_delete(ctx: ToolContext, a: DeleteCalendarEventArgs) -> str:
    e = _delete_check(ctx, a)
    what = {"series": " and all its repeats", "this": " (this occurrence only)"}.get(a.scope or "", "")
    guests = " Guests are notified." if e.attendees else ""
    return f"Delete “{e.summary}” ({ctx.fmt(e.start_at)}){what} from Google Calendar.{guests}"


def _auto_create(ctx: ToolContext) -> bool:
    return not settings_svc.get_scheduling(ctx.db).confirm_before_creating


CALENDAR_TOOLS = [
    Tool("get_calendar_events", "Calendar events in a date range (Google + local + classes), with event_ref ids, "
         "the user's calendars, and conflicts. Use search to find a specific event.",
         GetCalendarEventsArgs, "read", get_calendar_events, needs_google=True),
    Tool("find_available_slots", "Find free time slots of a given length in the user's preferred hours "
         "(uses study/gym hours for those activities). Never invent free time; use this.",
         FindSlotsArgs, "read", find_available_slots),
    Tool("get_free_time", "Free periods on one day (optionally after/before a time) and the longest free block.",
         FreeTimeArgs, "read", get_free_time),
    Tool("analyze_schedule", "How busy a day or week is: events, busy and free hours, longest free block, "
         "busiest/lightest days, conflicts, big free blocks.", AnalyzeArgs, "read", analyze_schedule),
    Tool("plan_week", "Analyze the upcoming week for planning: calendar load, tasks and deadlines due, overdue work, "
         "habits, goals, whether the work fits, and suggested free slots before each deadline.",
         PlanWeekArgs, "read", plan_week),
    Tool("create_calendar_event", "Propose adding an event to Google Calendar (user confirms).",
         CreateCalendarEventArgs, "write", create_calendar_event, describe_create, needs_google=True,
         auto_execute=_auto_create),
    Tool("update_calendar_event", "Propose changing/moving a Google Calendar event by event_ref (user confirms).",
         UpdateCalendarEventArgs, "write", update_calendar_event, describe_update, needs_google=True),
    Tool("delete_calendar_event", "Propose deleting a Google Calendar event by event_ref (user confirms).",
         DeleteCalendarEventArgs, "write", delete_calendar_event, describe_delete, destructive=True, needs_google=True),
]
