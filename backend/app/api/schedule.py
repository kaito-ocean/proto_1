from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.schedule import EventCreate, EventOut, EventUpdate, ScheduleItem
from app.services import schedule as svc
from app.services.common import day_bounds, get_or_404, local_today, user_tz
from app.db.models import Event

router = APIRouter(tags=["schedule"])


def _range(db: Session, start: date | None, end: date | None):
    tz = user_tz(db)
    start = start or local_today(tz)
    end = end or start
    if end < start:
        raise HTTPException(422, "end must be on or after start")
    if (end - start).days > 62:
        raise HTTPException(422, "Range too large (max 62 days)")
    return tz, day_bounds(start, tz)[0], day_bounds(end, tz)[1]


@router.get("/schedule", response_model=list[ScheduleItem])
async def schedule(request: Request, start: date | None = None, end: date | None = None, db: Session = Depends(get_db)):
    """Local events + class meetings + Google events for local dates start..end (inclusive), overlaps marked."""
    await request.app.state.gsync.ensure_fresh()
    tz, s, e = _range(db, start, end)
    return svc.get_schedule(db, s, e, tz)


@router.get("/events", response_model=list[EventOut])
def list_events(start: date | None = None, end: date | None = None, db: Session = Depends(get_db)):
    _, s, e = _range(db, start, end)
    return svc.list_events(db, s, e)


@router.post("/events", response_model=EventOut, status_code=201)
def create_event(data: EventCreate, db: Session = Depends(get_db)):
    return svc.create_event(db, data)


@router.get("/events/{event_id}", response_model=EventOut)
def get_event(event_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, Event, event_id)


@router.patch("/events/{event_id}", response_model=EventOut)
def update_event(event_id: int, data: EventUpdate, db: Session = Depends(get_db)):
    return svc.update_event(db, event_id, data)


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: int, db: Session = Depends(get_db)):
    svc.delete_event(db, event_id)
    return Response(status_code=204)
