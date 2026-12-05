"""Settings → Daily Assistant: briefing times, check-in frequency, quiet hours, suggestions, delivery."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.channels.telegram import delivery
from app.db.session import get_db
from app.services import assistant as svc

router = APIRouter(prefix="/assistant", tags=["assistant"])


def _out(db: Session) -> dict:
    return {"settings": svc.get_settings(db).model_dump(), "status": svc.schedule_status(db)}


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return _out(db)


@router.put("/settings")
def update_settings(patch: dict, db: Session = Depends(get_db)):
    unknown = set(patch) - set(svc.AssistantSettings.model_fields)
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
    try:
        svc.save_settings(db, patch)
    except ValueError as e:
        raise HTTPException(422, str(e).split("\n")[-1] if "\n" in str(e) else str(e))
    return _out(db)


@router.post("/run/{what}")
async def run_now(what: Literal["morning", "evening", "checkin"], request: Request):
    """Send a briefing or a check-in right now (for trying out the settings). Delivered like the real thing."""
    state = request.app.state
    if what == "checkin":
        r = await svc.checkin(state, force=True)
        await delivery.flush(getattr(state, "telegram", None))
        return {"title": "Check-in", "body": r["said"] or "Nothing worth interrupting you for right now."}
    r = await svc.briefing(state, what, force=True)
    await delivery.flush(getattr(state, "telegram", None))
    return r or {"title": "", "body": ""}


@router.post("/resume/{kind}")
def resume(kind: Literal["study", "canvas", "conflict"], db: Session = Depends(get_db)):
    paused = dict(svc.get_state(db).get("paused") or {})
    paused.pop(kind, None)
    svc.set_state(db, paused=paused)
    return _out(db)


@router.get("/desktop_feed")
def desktop_feed(after_id: int | None = None, db: Session = Depends(get_db)):
    return svc.desktop_feed(db, after_id)
