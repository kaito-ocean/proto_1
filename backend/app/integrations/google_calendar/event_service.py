"""Create, change and delete Google Calendar events.

Safety:
- Creates send a client-generated event id. If a request is retried after a network glitch, Google answers
  409 "already exists" and we use the existing event instead of creating a duplicate.
- Only calendars you can write to are accepted.
- Repeating events: a change must say scope="this" (just that occurrence) or scope="series" (all of them).
  Without it we raise NeedsScope instead of guessing.
- Guests are only emailed (sendUpdates=all) when the event has guests.
- Times are sent with the user's time zone name, so repeating events keep their local time across DST.
- Success is only reported after Google confirms; the local copy is updated from Google's response.
"""

import re
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import GoogleCalendar, GoogleEvent
from app.integrations.google_calendar.client import (GoogleApiError, GoogleCalendarClient, GoogleConflict,
                                                     GoogleGone, GoogleNotFound)
from app.integrations.google_calendar.sync_service import _quote, apply_event
from app.schemas.common import AwareDatetime
from app.services import settings as settings_svc
from app.services.common import Invalid, NotFound, user_tz

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class NeedsScope(Exception):
    """A repeating event was targeted without saying 'this occurrence' or 'whole series'."""


def _check_rrules(v: list[str]) -> list[str]:
    for r in v:
        if not re.match(r"^(RRULE|EXRULE|RDATE|EXDATE)[:;]", r):
            raise ValueError(f"Not a recurrence rule: {r!r} (expected e.g. RRULE:FREQ=WEEKLY;BYDAY=MO,WE)")
    return v


def _check_emails(v: list[str]) -> list[str]:
    bad = [e for e in v if not _EMAIL.match(e)]
    if bad:
        raise ValueError(f"Not valid email addresses: {', '.join(bad)}")
    return v


class EventFields(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=1000)
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    all_day: bool | None = None
    start_date: date | None = None   # all-day: first day
    end_date: date | None = None     # all-day: LAST day (inclusive); converted to Google's exclusive end
    description: str | None = Field(default=None, max_length=8000)
    location: str | None = Field(default=None, max_length=1000)
    attendees: list[str] | None = Field(default=None, max_length=100)
    recurrence: list[str] | None = Field(default=None, max_length=10)
    reminder_minutes: list[int] | None = None  # None: keep/calendar default; []: no reminders
    show_as_free: bool | None = None

    _rr = field_validator("recurrence")(classmethod(lambda cls, v: _check_rrules(v) if v else v))
    _em = field_validator("attendees")(classmethod(lambda cls, v: _check_emails(v) if v else v))

    @field_validator("reminder_minutes")
    @classmethod
    def _rem(cls, v):
        if v and (len(v) > 5 or any(m < 0 or m > 40320 for m in v)):
            raise ValueError("Up to 5 reminders, each 0–40320 minutes before")
        return v


class EventCreateIn(EventFields):
    title: str = Field(min_length=1, max_length=1000)
    calendar_id: str | None = None  # default calendar if omitted

    @model_validator(mode="after")
    def _times(self):
        if self.all_day:
            if not self.start_date:
                raise ValueError("start_date is required for all-day events")
            if self.end_date and self.end_date < self.start_date:
                raise ValueError("end_date can't be before start_date")
        else:
            if not self.start or not self.end:
                raise ValueError("start and end are required (or set all_day)")
            if self.end <= self.start:
                raise ValueError("The event must end after it starts")
            if self.end - self.start > timedelta(days=14):
                raise ValueError("Events longer than 14 days aren't supported; use an all-day event")
        return self


def default_calendar_id(db: Session) -> str:
    pref = settings_svc.get_scheduling(db).default_calendar_id if hasattr(settings_svc, "get_scheduling") else None
    if pref and (c := db.get(GoogleCalendar, pref)) and c.writable:
        return pref
    primary = db.scalar(select(GoogleCalendar).where(GoogleCalendar.primary.is_(True)))
    if primary is None:
        raise Invalid("No Google calendar found yet. Sync Google Calendar first.")
    return primary.id


def _writable(db: Session, calendar_id: str) -> GoogleCalendar:
    cal = db.get(GoogleCalendar, calendar_id)
    if cal is None:
        raise NotFound(f"Calendar {calendar_id} not found (try syncing)")
    if not cal.writable:
        raise Invalid(f"You can only view '{cal.summary}', not add or change events in it.")
    return cal


def _time_body(f: EventFields, tz_name: str) -> dict:
    out = {}
    if f.all_day:
        last = f.end_date or f.start_date
        out["start"] = {"date": f.start_date.isoformat()}
        out["end"] = {"date": (last + timedelta(days=1)).isoformat()}  # Google's end date is exclusive
    else:
        tz = ZoneInfo(tz_name)
        if f.start:
            out["start"] = {"dateTime": f.start.astimezone(tz).isoformat(), "timeZone": tz_name}
        if f.end:
            out["end"] = {"dateTime": f.end.astimezone(tz).isoformat(), "timeZone": tz_name}
    return out


def _body(f: EventFields, tz_name: str, fields: set[str]) -> dict:
    body: dict = {}
    if "title" in fields:
        body["summary"] = f.title
    if "description" in fields:
        body["description"] = f.description or ""
    if "location" in fields:
        body["location"] = f.location or ""
    if fields & {"start", "end", "all_day", "start_date", "end_date"}:
        body |= _time_body(f, tz_name)
    if "attendees" in fields:
        body["attendees"] = [{"email": e} for e in (f.attendees or [])]
    if "recurrence" in fields:
        body["recurrence"] = f.recurrence or []
    if "reminder_minutes" in fields and f.reminder_minutes is not None:
        body["reminders"] = {"useDefault": False,
                             "overrides": [{"method": "popup", "minutes": m} for m in f.reminder_minutes]}
    if "show_as_free" in fields and f.show_as_free is not None:
        body["transparency"] = "transparent" if f.show_as_free else "opaque"
    return body


async def create_event(db: Session, client: GoogleCalendarClient, data: EventCreateIn,
                       event_id: str | None = None) -> dict:
    """Create an event; returns Google's event resource. `event_id` makes retries duplicate-safe."""
    cal_id = data.calendar_id or default_calendar_id(db)
    _writable(db, cal_id)
    tz_name = settings_svc.get_general(db).timezone
    body = {"id": event_id or uuid.uuid4().hex, **_body(data, tz_name, set(EventCreateIn.model_fields))}
    if data.reminder_minutes is None:
        body["reminders"] = {"useDefault": True}
    params = {"sendUpdates": "all" if data.attendees else "none"}
    path = f"/calendars/{_quote(cal_id)}/events"
    try:
        item = await client.request("POST", path, params=params, json=body)
    except GoogleConflict:
        # Same id already exists: an earlier attempt succeeded. Use it instead of creating a duplicate.
        item = await client.request("GET", f"{path}/{body['id']}")
    if item.get("recurrence"):
        await refresh_series(db, client, cal_id, item["id"])
    else:
        apply_event(db, cal_id, item, user_tz(db))
        db.commit()
    return {**item, "_calendar_id": cal_id}


def _target(db: Session, ref: int, scope: str | None) -> tuple[GoogleEvent, str]:
    e = db.get(GoogleEvent, ref)
    if e is None:
        raise NotFound(f"Calendar event {ref} not found (try syncing)")
    _writable(db, e.calendar_id)
    if e.recurring_event_id:
        if scope not in ("this", "series"):
            raise NeedsScope("This is a repeating event. Change only this occurrence, or the whole series?")
        return e, (e.recurring_event_id if scope == "series" else e.event_id)
    return e, e.event_id


async def refresh_series(db: Session, client: GoogleCalendarClient, calendar_id: str, series_id: str) -> None:
    """Replace the local copy of a repeating series with Google's current occurrences.

    Occurrence ids include their start time, so changing a series' time gives the occurrences new ids;
    incremental sync wouldn't report the old ones as gone. Re-reading the series avoids stale duplicates.
    """
    from app.integrations.google_calendar.sync_service import HISTORY_DAYS
    from app.db.models import utcnow
    for row in db.scalars(select(GoogleEvent).where(
            GoogleEvent.calendar_id == calendar_id,
            (GoogleEvent.recurring_event_id == series_id) | (GoogleEvent.event_id == series_id))):
        db.delete(row)  # through the session, so objects already loaded don't go stale
    db.flush()
    time_min = (utcnow() - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items, _ = await client.paged(f"/calendars/{_quote(calendar_id)}/events/{_quote(series_id)}/instances",
                                  {"timeMin": time_min, "maxResults": 250})
    tz = user_tz(db)
    for it in items:
        apply_event(db, calendar_id, it, tz)
    db.commit()


async def update_event(db: Session, client: GoogleCalendarClient, ref: int, data: EventFields,
                       scope: str | None = None) -> dict:
    e, target = _target(db, ref, scope)
    fields = set(data.model_fields_set)
    if not fields:
        raise Invalid("Nothing to change")
    if "recurrence" in fields and e.recurring_event_id and scope != "series":
        raise Invalid("Repeat rules belong to the whole series (scope 'series').")
    tz_name = settings_svc.get_general(db).timezone
    tz = ZoneInfo(tz_name)
    path = f"/calendars/{_quote(e.calendar_id)}/events/{_quote(target)}"

    if fields & {"start", "end", "all_day", "start_date", "end_date"}:
        if data.all_day is True or (e.all_day and data.all_day is not False):
            start_d = data.start_date or (date.fromisoformat(e.start_date) if e.start_date else e.start_at.astimezone(tz).date())
            end_d = data.end_date or ((date.fromisoformat(e.end_date) - timedelta(days=1)) if e.end_date else start_d)
            if end_d < start_d:
                raise Invalid("The last day can't be before the first day")
            data = data.model_copy(update={"all_day": True, "start_date": start_d, "end_date": end_d})
        else:
            if e.all_day and not (data.start and data.end):
                raise Invalid("Give a start and end time to turn an all-day event into a timed one")
            dur = e.end_at - e.start_at
            if data.start and not data.end:      # moved: keep the length
                start, end = data.start, data.start + dur
            elif data.end and not data.start:    # new end: keep the start
                start, end = e.start_at, data.end
            else:
                start, end = data.start, data.end
            if end <= start:
                raise Invalid("The event must end after it starts")
            if scope == "series":                 # new time of day for every occurrence
                start, end = await _series_times(client, path, start, end, tz)
            data = data.model_copy(update={"all_day": False, "start": start, "end": end})
        fields |= {"start", "end", "all_day"}

    body = _body(data, tz_name, fields)
    params = {"sendUpdates": "all" if e.attendees or data.attendees else "none"}
    item = await client.request("PATCH", path, params=params, json=body)
    if scope == "series" or item.get("recurrence"):
        await refresh_series(db, client, e.calendar_id, item["id"])
    else:
        apply_event(db, e.calendar_id, item, user_tz(db))
        db.commit()
    return {**item, "_calendar_id": e.calendar_id}


async def _series_times(client, path: str, start: datetime, end: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Keep the series' first date; apply the new time of day and length."""
    master = await client.request("GET", path)
    if "dateTime" not in master.get("start", {}):
        raise Invalid("Change all-day repeating events in Google Calendar")
    first = datetime.fromisoformat(master["start"]["dateTime"].replace("Z", "+00:00")).astimezone(tz).date()
    new_start = datetime.combine(first, start.astimezone(tz).time(), tzinfo=tz)
    return new_start, new_start + (end - start)


async def delete_event(db: Session, client: GoogleCalendarClient, ref: int, scope: str | None = None) -> dict:
    e, target = _target(db, ref, scope)
    title, cal_id = e.summary, e.calendar_id
    path = f"/calendars/{_quote(cal_id)}/events/{_quote(target)}"
    params = {"sendUpdates": "all" if e.attendees else "none"}
    already = False
    try:
        await client.request("DELETE", path, params=params)
    except (GoogleGone, GoogleNotFound):
        already = True  # deleted elsewhere already: nothing left to do
    if scope == "series" and e.recurring_event_id:
        for row in db.scalars(select(GoogleEvent).where(GoogleEvent.calendar_id == cal_id,
                                                        GoogleEvent.recurring_event_id == e.recurring_event_id)):
            db.delete(row)
    else:
        db.delete(e)
    db.commit()
    return {"deleted": title, "scope": scope or "single", "already_deleted": already}
