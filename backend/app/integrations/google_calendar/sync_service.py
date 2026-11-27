"""Keeps the local copy of Google calendars and events up to date.

- Calendar list: refreshed on every sync.
- Events (selected calendars only), expanded per occurrence (singleEvents=true):
  * first sync: everything from 30 days ago onward; Google returns a sync token on the last page;
  * later syncs: only changes since that token (incl. deletions), so repeated syncs are cheap;
  * 410 Gone (token expired): wipe that calendar's copy and do a full sync again.
- ensure_fresh(): syncs only if the copy is older than max_age, never raises (the app keeps working
  offline with the last copy), and records the last error for the UI.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import GoogleCalendar, GoogleEvent, utcnow
from app.db.session import SessionLocal
from app.integrations.google_calendar.auth import GoogleAuth, GoogleAuthError
from app.integrations.google_calendar.client import GoogleApiError, GoogleCalendarClient, GoogleGone
from app.services.common import user_tz

log = logging.getLogger(__name__)
HISTORY_DAYS = 30


def parse_rfc3339(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def apply_event(db: Session, calendar_id: str, item: dict, tz) -> GoogleEvent | None:
    """Insert/update/delete the local copy of one Google event resource."""
    row = db.scalar(select(GoogleEvent).where(GoogleEvent.calendar_id == calendar_id,
                                              GoogleEvent.event_id == item["id"]))
    if item.get("status") == "cancelled":
        if row:
            db.delete(row)
        return None
    start, end = item.get("start", {}), item.get("end", {})
    if row is None:
        row = GoogleEvent(calendar_id=calendar_id, event_id=item["id"])
        db.add(row)
    if "date" in start:  # all-day: dates in the user's time zone, end exclusive
        sd, ed = start["date"], end.get("date", start["date"])
        row.all_day, row.start_date, row.end_date = True, sd, ed
        row.start_at = datetime.combine(datetime.fromisoformat(sd).date(), time.min, tzinfo=tz)
        row.end_at = datetime.combine(datetime.fromisoformat(ed).date(), time.min, tzinfo=tz)
    else:
        row.all_day, row.start_date, row.end_date = False, None, None
        row.start_at = parse_rfc3339(start["dateTime"])
        row.end_at = parse_rfc3339(end["dateTime"])
    row.time_zone = start.get("timeZone")
    row.recurring_event_id = item.get("recurringEventId")
    row.status = item.get("status", "confirmed")
    row.summary = (item.get("summary") or "(No title)")[:1000]
    row.description = item.get("description")
    row.location = (item.get("location") or None) and item["location"][:1000]
    row.attendees = [{"email": a.get("email"), "name": a.get("displayName"), "response": a.get("responseStatus"),
                      **({"self": True} if a.get("self") else {})}
                     for a in item.get("attendees", [])] or None
    row.organizer = (item.get("organizer") or {}).get("email")
    row.transparent = item.get("transparency") == "transparent"
    row.html_link = item.get("htmlLink")
    row.etag = item.get("etag")
    row.updated = parse_rfc3339(item["updated"]) if item.get("updated") else None
    return row


@dataclass
class SyncState:
    synced_at: datetime | None = None
    error: str | None = None
    changes: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class CalendarSync:
    def __init__(self, auth: GoogleAuth, client: GoogleCalendarClient):
        self.auth = auth
        self.client = client
        self.state = SyncState()

    async def ensure_fresh(self, max_age: float = 60, force: bool = False) -> None:
        """Bring the local copy up to date if it's stale. Never raises."""
        if not self.auth.connected:
            return
        last = self.state.synced_at
        if not force and last and (utcnow() - last).total_seconds() < max_age:
            return
        try:
            await self.sync()
        except (GoogleApiError, GoogleAuthError) as e:
            self.state.error = str(e)
            log.warning("Google Calendar sync failed: %s", type(e).__name__)

    async def sync(self) -> int:
        async with self.state.lock:
            changes = 0
            with SessionLocal() as db:
                tz = user_tz(db)
                await self._sync_calendar_list(db)
                for cal in db.scalars(select(GoogleCalendar).where(GoogleCalendar.selected.is_(True))):
                    changes += await self._sync_events(db, cal, tz)
            self.state.synced_at, self.state.error, self.state.changes = utcnow(), None, changes
            return changes

    async def _sync_calendar_list(self, db: Session) -> None:
        items, _ = await self.client.paged("/users/me/calendarList", {"maxResults": 250})
        seen = set()
        for it in items:
            if it.get("deleted"):
                continue
            seen.add(it["id"])
            cal = db.get(GoogleCalendar, it["id"])
            if cal is None:
                # New calendars: shown if they're visible in Google Calendar itself (or the primary one).
                cal = GoogleCalendar(id=it["id"], selected=bool(it.get("selected") or it.get("primary")))
                db.add(cal)
            cal.summary = it.get("summaryOverride") or it.get("summary") or it["id"]
            cal.description = it.get("description")
            cal.time_zone = it.get("timeZone")
            cal.color = it.get("backgroundColor")
            cal.primary = bool(it.get("primary"))
            cal.access_role = it.get("accessRole", "reader")
        for cal in db.scalars(select(GoogleCalendar)):
            if cal.id not in seen:
                db.delete(cal)  # unsubscribed in Google: its events go too (cascade)
        db.commit()

    async def _sync_events(self, db: Session, cal: GoogleCalendar, tz, retry: bool = True) -> int:
        if cal.access_role == "freeBusyReader":
            return 0  # no event details available; free/busy is queried live when needed
        params: dict = {"singleEvents": "true", "maxResults": 250}
        full = cal.sync_token is None
        if full:
            params["timeMin"] = (utcnow() - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            params["syncToken"] = cal.sync_token  # can't be combined with timeMin & co.
        path = f"/calendars/{_quote(cal.id)}/events"
        try:
            items, last = await self.client.paged(path, params)
        except GoogleGone:
            if not retry:
                raise
            log.info("Sync token expired for a calendar; doing a full resync")
            cal.sync_token = None
            db.execute(delete(GoogleEvent).where(GoogleEvent.calendar_id == cal.id))
            db.commit()
            return await self._sync_events(db, cal, tz, retry=False)
        if full:
            db.execute(delete(GoogleEvent).where(GoogleEvent.calendar_id == cal.id))
        for it in items:
            apply_event(db, cal.id, it, tz)
        cal.sync_token = last.get("nextSyncToken")
        cal.synced_at = utcnow()
        db.commit()
        return len(items)

    def forget_calendar_events(self, db: Session, calendar_id: str) -> None:
        cal = db.get(GoogleCalendar, calendar_id)
        db.execute(delete(GoogleEvent).where(GoogleEvent.calendar_id == calendar_id))
        if cal:
            cal.sync_token = None
        db.commit()

    @staticmethod
    def clear_all(db: Session) -> None:
        db.execute(delete(GoogleEvent))
        db.execute(delete(GoogleCalendar))
        db.commit()


def _quote(calendar_id: str) -> str:
    from urllib.parse import quote
    return quote(calendar_id, safe="")
