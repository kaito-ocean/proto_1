"""Calendar discovery/selection and event details (read side)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import GoogleCalendar, GoogleEvent
from app.integrations.google_calendar.client import GoogleApiError, GoogleCalendarClient, GoogleNotFound
from app.integrations.google_calendar.sync_service import _quote, apply_event
from app.services.common import NotFound, user_tz

WEEKDAYS = {"MO": "Monday", "TU": "Tuesday", "WE": "Wednesday", "TH": "Thursday", "FR": "Friday",
            "SA": "Saturday", "SU": "Sunday"}


def calendar_out(c: GoogleCalendar) -> dict:
    return {"id": c.id, "summary": c.summary, "color": c.color, "primary": c.primary,
            "access_role": c.access_role, "writable": c.writable, "selected": c.selected, "synced_at": c.synced_at}


def list_calendars(db: Session) -> list[GoogleCalendar]:
    return list(db.scalars(select(GoogleCalendar).order_by(GoogleCalendar.primary.desc(), GoogleCalendar.summary)))


def describe_rrule(rules: list[str] | None) -> str | None:
    """Plain-English summary of simple RRULEs ('Weekly on Monday, Wednesday', 'Daily, 10 times')."""
    rule = next((r for r in rules or [] if r.startswith("RRULE:")), None)
    if not rule:
        return None
    parts = dict(p.split("=", 1) for p in rule[6:].split(";") if "=" in p)
    freq = {"DAILY": "Daily", "WEEKLY": "Weekly", "MONTHLY": "Monthly", "YEARLY": "Yearly"}.get(parts.get("FREQ", ""), "Repeats")
    interval = parts.get("INTERVAL")
    text = f"Every {interval} {freq.lower().removesuffix('ly').replace('dai', 'day')}s" if interval and interval != "1" else freq
    if parts.get("BYDAY"):
        text += " on " + ", ".join(WEEKDAYS.get(d[-2:], d) for d in parts["BYDAY"].split(","))
    if parts.get("COUNT"):
        text += f", {parts['COUNT']} times"
    elif parts.get("UNTIL"):
        u = parts["UNTIL"]
        text += f", until {u[:4]}-{u[4:6]}-{u[6:8]}"
    return text


def event_out(e: GoogleEvent, cal: GoogleCalendar | None, recurrence: list[str] | None = None) -> dict:
    return {
        "ref": e.id, "calendar_id": e.calendar_id, "calendar_name": cal.summary if cal else None,
        "color": cal.color if cal else None, "writable": bool(cal and cal.writable),
        "event_id": e.event_id, "recurring_event_id": e.recurring_event_id, "title": e.summary,
        "description": e.description, "location": e.location, "start_at": e.start_at, "end_at": e.end_at,
        "all_day": e.all_day, "start_date": e.start_date, "end_date": e.end_date, "attendees": e.attendees or [],
        "organizer": e.organizer, "transparent": e.transparent, "html_link": e.html_link,
        "recurrence": recurrence, "recurrence_text": describe_rrule(recurrence),
    }


async def event_detail(db: Session, client: GoogleCalendarClient | None, ref: int) -> dict:
    """Event details; refreshed live from Google when possible (the local copy is used offline)."""
    e = db.get(GoogleEvent, ref)
    if e is None:
        raise NotFound(f"Calendar event {ref} not found (try syncing)")
    cal = db.get(GoogleCalendar, e.calendar_id)
    recurrence = None
    if client and client.auth.connected:
        try:
            item = await client.request("GET", f"/calendars/{_quote(e.calendar_id)}/events/{_quote(e.event_id)}")
            fresh = apply_event(db, e.calendar_id, item, user_tz(db))
            db.commit()
            if fresh is None:
                raise NotFound("This event was deleted in Google Calendar.")
            e = fresh
            if e.recurring_event_id:
                master = await client.request("GET", f"/calendars/{_quote(e.calendar_id)}/events/{_quote(e.recurring_event_id)}")
                recurrence = master.get("recurrence")
        except GoogleNotFound:
            db.delete(e)
            db.commit()
            raise NotFound("This event no longer exists in Google Calendar.")
        except GoogleApiError:
            pass  # offline: show the local copy
    return event_out(e, cal, recurrence)
