"""Weather settings, location, caching, and the reports used by the dashboard and the briefings."""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.integrations.weather import analysis as an
from app.integrations.weather.provider import Forecast, NationalWeatherService, NWSAlerts, OpenMeteo, WeatherError
from app.services.common import day_bounds, user_tz
from app.services.settings import _load, _save

log = logging.getLogger(__name__)
KEY = "weather"
FRESH = 15 * 60          # refetch after 15 minutes
STALE_OK = 3 * 3600      # if the service is down, show data up to 3 hours old (clearly marked)


class Place(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class WeatherSettings(BaseModel):
    enabled: bool = True
    units: str = "imperial"                 # imperial (°F, mph) | metric (°C, km/h)
    use_device_location: bool = True        # the Mac's location when allowed; else the manual place
    manual: Place | None = None
    device: Place | None = None             # last location reported by the Mac (rounded)
    device_updated: str | None = None
    in_morning: bool = True
    in_evening: bool = True
    calendar_warnings: bool = True
    provider: str = "open-meteo"

    @field_validator("units")
    @classmethod
    def _units(cls, v: str) -> str:
        if v not in ("imperial", "metric"):
            raise ValueError("units must be imperial or metric")
        return v


def get_settings(db: Session) -> WeatherSettings:
    return WeatherSettings(**_load(db, KEY))


def save_settings(db: Session, patch: dict) -> WeatherSettings:
    merged = WeatherSettings(**{**get_settings(db).model_dump(), **patch})
    _save(db, KEY, merged.model_dump())
    return merged


def location(s: WeatherSettings) -> tuple[Place, str] | None:
    """(place, source). Device location first when allowed, then the manual place."""
    if s.use_device_location and s.device:
        return s.device, "device"
    if s.manual:
        return s.manual, "manual"
    if s.device:  # device location known but the switch is off: don't use it
        return None
    return None


class WeatherService:
    def __init__(self, transport=None):
        self.provider = OpenMeteo(transport)
        self.backup = NationalWeatherService(transport)   # used when Open-Meteo can't be reached (US only)
        self.alerts = NWSAlerts(transport)
        self._cache: dict[tuple, tuple[float, Forecast]] = {}

    async def aclose(self) -> None:
        await self.provider.aclose()
        await self.backup.aclose()
        await self.alerts.aclose()

    async def forecast(self, place: Place) -> tuple[Forecast, bool]:
        """(forecast, stale). Raises WeatherError if nothing usable is available — never makes data up."""
        key = (round(place.latitude, 2), round(place.longitude, 2))
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < FRESH:
            return hit[1], False
        try:
            try:
                f = await self.provider.forecast(place.latitude, place.longitude)
            except WeatherError as first:
                log.info("Open-Meteo unavailable (%s); trying the National Weather Service", first)
                try:
                    f = await self.backup.forecast(place.latitude, place.longitude)
                except (WeatherError, KeyError, ValueError, TypeError, IndexError):  # incl. unexpected answers
                    raise first
            f.alerts = await self.alerts.active(place.latitude, place.longitude)
            self._cache[key] = (time.time(), f)
            return f, False
        except WeatherError:
            if hit and time.time() - hit[0] < STALE_OK:
                return hit[1], True
            raise

    async def search(self, q: str) -> list[dict]:
        return await self.provider.search(q)


def _events(db: Session, day: date, tz_user: ZoneInfo, tz_loc: ZoneInfo, hide_academic: bool = False) -> list[dict]:
    from app.services import academic_filter
    from app.services import schedule as schedule_svc
    s, e = day_bounds(day, tz_user)
    out = []
    courses = academic_filter.Courses.load(db) if hide_academic else None
    for it in schedule_svc.get_schedule(db, s, e, tz_user):
        if it.all_day or (hide_academic and academic_filter.is_academic_item(it, courses)):
            continue
        out.append({"title": it.title, "location": it.location,
                    "start": it.start_at.astimezone(tz_loc).replace(tzinfo=None)})
    return out


def _hour_out(h, u: an.Units) -> dict:
    return {"time": h.time.isoformat(), "temp": u.deg(h.temp), "feels": u.deg(h.feels), "precip_prob": h.precip_prob,
            "condition": an.condition(h.code), "symbol": an.symbol(h.code, h.is_day), "wind": u.wind(h.wind),
            "windy": h.gust >= 45 or h.wind >= 30}


async def report(svc: WeatherService, db: Session, which: str = "today", hide_academic: bool = False) -> dict:
    """Everything the dashboard shows: current, next 24 hours, 3 days, analysis for today or tomorrow."""
    s = get_settings(db)
    if not s.enabled:
        return {"enabled": False}
    loc = location(s)
    if loc is None:
        return {"enabled": True, "needs_location": True,
                "message": "Set your location in Settings → Weather (or allow location access)."}
    place, source = loc
    f, stale = await svc.forecast(place)
    u = an.Units(s.units)
    tz_loc = ZoneInfo(f.timezone)
    now = datetime.now(tz_loc).replace(tzinfo=None, second=0, microsecond=0)
    day = now.date() + timedelta(days=1 if which == "tomorrow" else 0)
    events = _events(db, day, user_tz(db), tz_loc, hide_academic) if s.calendar_warnings else []
    a = an.analyse(f, day, u, now=now if which == "today" else None, events=events)
    c = f.current
    d0 = an.day_of(f, now.date())
    upcoming = [h for h in f.hours if h.time >= now.replace(minute=0)][:24]
    return {
        "enabled": True, "stale": stale, "provider": f.provider, "units": s.units,
        "location": {"name": place.name, "source": source},
        "current": {"temp": u.deg(c.temp), "feels": u.deg(c.feels), "condition": an.condition(c.code),
                    "symbol": an.symbol(c.code, c.is_day), "humidity": c.humidity, "wind": u.wind(c.wind),
                    "gust": u.wind(c.gust), "uv": None if c.uv is None else round(c.uv, 1),
                    "high": u.deg(d0.high) if d0 else None, "low": u.deg(d0.low) if d0 else None,
                    "precip_prob": d0.precip_prob if d0 else None, "unit": "°F" if u.imperial else "°C"},
        "hourly": [_hour_out(h, u) for h in upcoming],
        "daily": [{"date": d.date, "high": u.deg(d.high), "low": u.deg(d.low), "condition": an.condition(d.code),
                   "symbol": an.symbol(d.code), "precip_prob": d.precip_prob} for d in f.days],
        "alerts": f.alerts, "day": which, "analysis": a,
    }


async def briefing_section(app_state, db: Session, which: str, ai_write=None) -> str:
    """'Weather Today' (morning) or 'Tomorrow's Weather' (evening) for the briefings. Empty if switched off or
    unavailable — the briefing then simply has no weather section (nothing is guessed)."""
    s = get_settings(db)
    if not s.enabled or (which == "morning" and not s.in_morning) or (which == "evening" and not s.in_evening):
        return ""
    loc = location(s)
    svc: WeatherService | None = getattr(app_state, "weather", None)
    if loc is None or svc is None:
        return ""
    place, _ = loc
    try:
        f, _stale = await svc.forecast(place)
    except WeatherError as e:
        log.info("Weather for the briefing unavailable: %s", e)
        return ""
    u = an.Units(s.units)
    tz_loc = ZoneInfo(f.timezone)
    now = datetime.now(tz_loc).replace(tzinfo=None)
    day = now.date() + timedelta(days=1 if which == "evening" else 0)
    events = _events(db, day, user_tz(db), tz_loc) if s.calendar_warnings else []
    a = an.analyse(f, day, u, now=now if which == "morning" else None, events=events)
    title = "Weather Today" if which == "morning" else "Tomorrow's Weather"
    text = an.briefing_section(f, day, u, place.name.split(",")[0], title, a)
    if text and ai_write is not None and a.get("available"):
        # The model only rephrases the analysis into one friendly sentence; the numbers stay as computed.
        facts = "\n".join([f"Summary: {a['summary']}", "Changes: " + ("; ".join(c["text"] for c in a["changes"]) or "none"),
                           "Wear: " + " ".join(a["wear"])])
        line = await ai_write(
            "Rewrite these weather facts as ONE short, friendly sentence (max 30 words) about how the day will feel "
            "and the single most important thing to prepare. Use only the facts; keep numbers exactly as written; "
            "no greetings, no lists.", facts)
        if line and len(line) < 300:
            text = text.replace("\n", f"\n{line.strip()}\n", 1)
    return text
