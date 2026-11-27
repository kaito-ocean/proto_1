"""Helpers shared by all services."""

from datetime import date, datetime, time, timedelta
from typing import TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.services import settings as settings_svc

T = TypeVar("T")


class NotFound(Exception):
    """Raised by services; the API turns it into a 404."""


class Invalid(Exception):
    """Business-rule violation (e.g. unknown course id); the API turns it into a 422."""


def get_or_404(db: Session, model: type[T], obj_id: int) -> T:
    obj = db.get(model, obj_id)
    if obj is None:
        raise NotFound(f"{model.__name__} {obj_id} not found")
    return obj


def require(db: Session, model, obj_id: int | None, label: str) -> None:
    if obj_id is not None and db.get(model, obj_id) is None:
        raise Invalid(f"{label} {obj_id} doesn't exist")


def apply_patch(obj, data: dict) -> None:
    for field, value in data.items():
        setattr(obj, field, value)


def user_tz(db: Session) -> ZoneInfo:
    return ZoneInfo(settings_svc.get_general(db).timezone)


def local_today(tz: ZoneInfo) -> date:
    return datetime.now(tz).date()


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Start/end of a local calendar day as aware datetimes (handles DST correctly)."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return start, end
