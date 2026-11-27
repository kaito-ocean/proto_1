"""Google Calendar: status, calendar selection, manual sync, event details."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import GoogleCalendar
from app.db.session import get_db
from app.integrations.google_calendar import calendar_service as cal_svc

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
