"""Google Calendar: status, calendar selection, manual sync, event details."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import GoogleCalendar
from app.db.session import get_db
from app.integrations.google_calendar import calendar_service as cal_svc
from app.integrations.google_calendar import event_service as ev_svc
from app.services import schedule as schedule_svc
from app.services.common import user_tz

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)):
    auth, sync = request.app.state.google, request.app.state.gsync
    cals = cal_svc.list_calendars(db)
    return {"connected": auth.connected, "needs_reauth": auth.needs_reauth, "client_configured": auth.client is not None,
            "synced_at": sync.state.synced_at, "error": sync.state.error or auth.last_error,
            "calendars": len(cals), "selected": sum(1 for c in cals if c.selected)}


@router.get("/calendars")
async def calendars(request: Request, db: Session = Depends(get_db)):
    await request.app.state.gsync.ensure_fresh()
    return [cal_svc.calendar_out(c) for c in cal_svc.list_calendars(db)]


class SelectIn(BaseModel):
    id: str
    selected: bool


@router.patch("/calendars")
async def select_calendar(data: SelectIn, request: Request, db: Session = Depends(get_db)):
    cal = db.get(GoogleCalendar, data.id)
    if cal is None:
        raise HTTPException(404, "Calendar not found")
    cal.selected = data.selected
    db.commit()
    sync = request.app.state.gsync
    if data.selected:
        await sync.ensure_fresh(force=True)
    else:
        sync.forget_calendar_events(db, cal.id)
    db.refresh(cal)
    return cal_svc.calendar_out(cal)


@router.post("/sync")
async def sync_now(request: Request):
    sync = request.app.state.gsync
    if not request.app.state.google.connected:
        raise HTTPException(400, "Google Calendar isn't connected. Connect it in Settings → Google Calendar.")
    await sync.ensure_fresh(force=True)
    return {"synced_at": sync.state.synced_at, "changes": sync.state.changes, "error": sync.state.error}


@router.get("/events/{ref}")
async def event(ref: int, request: Request, db: Session = Depends(get_db)):
    return await cal_svc.event_detail(db, request.app.state.gcal, ref)


def _connected(request: Request):
    if not request.app.state.google.connected:
        raise HTTPException(400, "Google Calendar isn't connected. Connect it in Settings → Google Calendar.")
    return request.app.state.gcal


@router.post("/events", status_code=201)
async def create_event(data: ev_svc.EventCreateIn, request: Request, db: Session = Depends(get_db)):
    client = _connected(request)
    await request.app.state.gsync.ensure_fresh()
    item = await ev_svc.create_event(db, client, data)
    await request.app.state.gsync.ensure_fresh(force=True)  # cheap incremental sync (fills repeating occurrences)
    return {"event_id": item["id"], "calendar_id": item["_calendar_id"], "html_link": item.get("htmlLink")}


@router.patch("/events/{ref}")
async def update_event(ref: int, data: ev_svc.EventFields, request: Request,
                       scope: Literal["this", "series"] | None = None, db: Session = Depends(get_db)):
    client = _connected(request)
    item = await ev_svc.update_event(db, client, ref, data, scope)
    await request.app.state.gsync.ensure_fresh(force=True)
    return {"event_id": item["id"], "calendar_id": item["_calendar_id"]}


@router.delete("/events/{ref}")
async def delete_event(ref: int, request: Request, scope: Literal["this", "series"] | None = None,
                       db: Session = Depends(get_db)):
    client = _connected(request)
    result = await ev_svc.delete_event(db, client, ref, scope)
    await request.app.state.gsync.ensure_fresh(force=True)
    return result


@router.get("/conflicts")
async def conflicts(start: datetime, end: datetime, request: Request, exclude_ref: int | None = None,
                    db: Session = Depends(get_db)):
    """What's already scheduled in [start, end) (local events, classes, Google events)."""
    if end <= start:
        raise HTTPException(422, "end must be after start")
    await request.app.state.gsync.ensure_fresh()
    items = schedule_svc.get_schedule(db, start, end, user_tz(db))
    return [{"title": i.title, "start_at": i.start_at, "end_at": i.end_at, "kind": i.kind}
            for i in items if schedule_svc.is_busy(i) and i.google_ref != exclude_ref
            and i.start_at < end and i.end_at > start]


# ---------- availability (works without Google too: local events and classes only) ----------

from datetime import date as _date  # noqa: E402

from app.integrations.google_calendar.availability_service import google_busy  # noqa: E402
from app.services import scheduling_engine as engine  # noqa: E402


@router.get("/free-busy")
async def free_busy(start: datetime, end: datetime, request: Request, db: Session = Depends(get_db)):
    if end <= start:
        raise HTTPException(422, "end must be after start")
    busy, source = await google_busy(db, request.app.state.gcal, start, end)
    return {"busy": [{"start": s, "end": e} for s, e in engine.merge(busy)], "source": source}


@router.get("/availability")
async def availability(request: Request, start_date: _date, end_date: _date,
                       duration: int = Query(ge=5, le=720), activity: Literal["study", "gym", "any"] | None = None,
                       count: int = Query(default=3, ge=1, le=10), earliest: str | None = None, latest: str | None = None,
                       db: Session = Depends(get_db)):
    if (end_date - start_date).days > 31:
        raise HTTPException(422, "Search at most 31 days at once")
    await request.app.state.gsync.ensure_fresh()
    return await engine.find_slots(db, request.app.state.gcal, start_date=start_date, end_date=end_date,
                                   duration_min=duration, activity=None if activity == "any" else activity,
                                   earliest=earliest, latest=latest, count=count)


@router.get("/free")
async def free(request: Request, day: _date, after: str | None = None, before: str | None = None,
               db: Session = Depends(get_db)):
    await request.app.state.gsync.ensure_fresh()
    return await engine.free_periods(db, request.app.state.gcal, day, after, before)


@router.get("/analysis")
async def analysis(request: Request, start_date: _date | None = None, days: int = Query(default=7, ge=1, le=31),
                   db: Session = Depends(get_db)):
    from app.services.common import local_today
    await request.app.state.gsync.ensure_fresh()
    return engine.analyze(db, start_date or local_today(user_tz(db)), days)



@router.get("/week-overview")
async def week_overview(request: Request, start_date: _date | None = None, days: int = Query(default=7, ge=3, le=14),
                        db: Session = Depends(get_db)):
    from app.services.common import local_today
    from app.services.week_planner import week_overview as overview
    await request.app.state.gsync.ensure_fresh()
    return await overview(db, request.app.state.gcal, start_date or local_today(user_tz(db)), days)
