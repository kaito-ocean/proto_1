from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from datetime import datetime
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import Notification
from app.db.session import get_db
from app.services import notifications as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: str
    title: str
    body: str | None
    link: str | None
    read: bool
    created_at: datetime


@router.get("", response_model=list[NotificationOut])
def list_notifications(unread_only: bool = False, limit: int = 50, db: Session = Depends(get_db)):
    stmt = select(Notification).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(min(limit, 200))
    if unread_only:
        stmt = stmt.where(Notification.read.is_(False))
    return db.scalars(stmt)


@router.get("/unread_count")
def unread_count(db: Session = Depends(get_db)):
    return {"count": db.scalar(select(func.count()).select_from(Notification).where(Notification.read.is_(False)))}


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, db: Session = Depends(get_db)):
    n = db.get(Notification, notification_id)
    if n is None:
        raise HTTPException(404, "Notification not found")
    n.read = True
    db.commit()
    return n


@router.post("/read_all")
def mark_all_read(db: Session = Depends(get_db)):
    db.execute(update(Notification).where(Notification.read.is_(False)).values(read=True))
    db.commit()
    return {"ok": True}


@router.post("/scan")
def scan_now(db: Session = Depends(get_db)):
    """Run the reminder scan immediately (the app also does this every minute)."""
    return {"created": svc.scan(db)}


@router.get("/settings", response_model=svc.NotificationSettings)
def get_notification_settings(db: Session = Depends(get_db)):
    return svc.get_settings(db)


@router.patch("/settings", response_model=svc.NotificationSettings)
def patch_notification_settings(patch: dict, db: Session = Depends(get_db)):
    try:
        return svc.save_settings(db, patch)
    except ValueError as e:
        raise HTTPException(422, str(e))
