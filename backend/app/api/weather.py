"""Weather Intelligence API (Mac app only)."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.integrations.weather import service as wx
from app.integrations.weather.provider import WeatherError

router = APIRouter(prefix="/weather", tags=["weather"])


def _svc(request: Request) -> wx.WeatherService:
    return request.app.state.weather


@router.get("")
async def weather(request: Request, day: str = Query("today", pattern="^(today|tomorrow)$"),
                  dashboard: bool = False, db: Session = Depends(get_db)):
    """dashboard=true: the weather notes leave out classes and other academic events."""
    try:
        return await wx.report(_svc(request), db, day, hide_academic=dashboard)
    except WeatherError as e:
        raise HTTPException(503, str(e))  # no data rather than made-up data


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return wx.get_settings(db)


@router.patch("/settings")
def patch_settings(patch: dict, db: Session = Depends(get_db)):
    allowed = {"enabled", "units", "use_device_location", "manual", "in_morning", "in_evening", "calendar_warnings"}
    unknown = set(patch) - allowed
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
    try:
        return wx.save_settings(db, patch)
    except ValueError as e:
        raise HTTPException(422, str(e))


class DeviceLocation(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    name: str | None = Field(default=None, max_length=200)


@router.put("/device-location")
def device_location(data: DeviceLocation, db: Session = Depends(get_db)):
    """The Mac's location (from Location Services, when allowed). Stored rounded to ~1 km."""
    from datetime import datetime, timezone
    place = {"name": data.name or f"{data.latitude:.2f}, {data.longitude:.2f}",
             "latitude": round(data.latitude, 2), "longitude": round(data.longitude, 2)}
    return wx.save_settings(db, {"device": place, "device_updated": datetime.now(timezone.utc).isoformat(timespec="minutes")})


@router.delete("/device-location")
def forget_device_location(db: Session = Depends(get_db)):
    return wx.save_settings(db, {"device": None, "device_updated": None})


@router.get("/search")
async def search(request: Request, q: str = Query(min_length=2, max_length=100)):
    try:
        return await _svc(request).search(q)
    except WeatherError as e:
        raise HTTPException(503, str(e))
