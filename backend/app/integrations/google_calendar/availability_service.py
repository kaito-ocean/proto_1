"""Free/busy from Google (freeBusy endpoint), with the local copy as offline fallback."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import GoogleCalendar, GoogleEvent
from app.integrations.google_calendar.auth import GoogleAuthError
from app.integrations.google_calendar.client import GoogleApiError, GoogleCalendarClient
from app.integrations.google_calendar.sync_service import parse_rfc3339


async def google_busy(db: Session, client: GoogleCalendarClient | None, start: datetime, end: datetime,
                      calendar_ids: list[str] | None = None) -> tuple[list[tuple[datetime, datetime]], str]:
    """Busy intervals across the selected Google calendars. Returns (intervals, source)."""
    if client is None or not client.auth.connected:
        return [], "not_connected"
    ids = calendar_ids or [c.id for c in db.scalars(select(GoogleCalendar).where(GoogleCalendar.selected.is_(True)))]
    if not ids:
        # Nothing synced yet (e.g. just connected): ask about the primary calendar rather than nothing.
        ids = ["primary"]
    try:
        r = await client.request("POST", "/freeBusy", json={
            "timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": [{"id": i} for i in ids[:50]]})
        busy = [(parse_rfc3339(b["start"]), parse_rfc3339(b["end"]))
                for cal in r.get("calendars", {}).values() for b in cal.get("busy", [])]
        return busy, "google"
    except (GoogleApiError, GoogleAuthError):
        # Offline / temporary failure: use the last synced copy (marked as such for the caller).
        rows = db.scalars(select(GoogleEvent).where(GoogleEvent.calendar_id.in_(ids), GoogleEvent.start_at < end,
                                                    GoogleEvent.end_at > start, GoogleEvent.all_day.is_(False),
                                                    GoogleEvent.transparent.is_(False)))
        return [(e.start_at, e.end_at) for e in rows], "cached"
