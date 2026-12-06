"""Weather providers. Everything is normalised to metric (°C, km/h, mm) here; display units are applied later.
To add a provider, implement WeatherProvider and register it in PROVIDERS."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Protocol

import httpx

USER_AGENT = "proto_1-personal-assistant (local app)"


class WeatherError(Exception):
    pass


@dataclass
class Hour:
    time: datetime            # local time at the location
    temp: float
    feels: float
    precip_prob: int          # %
    precip: float             # mm in that hour
    snow: float               # cm in that hour
    code: int                 # WMO weather code
    wind: float               # km/h
    gust: float               # km/h
    humidity: int             # %
    uv: float | None
    is_day: bool = True


@dataclass
class Day:
    date: str                 # YYYY-MM-DD
    code: int
    high: float
    low: float
    feels_high: float
    feels_low: float
    precip_sum: float         # mm
    precip_prob: int          # %
    snow_sum: float           # cm
    wind_max: float
    gust_max: float
    uv_max: float | None
    sunrise: str | None
    sunset: str | None


@dataclass
class Current:
    time: datetime
    temp: float
    feels: float
    humidity: int
    precip: float
    code: int
    wind: float
    gust: float
    uv: float | None
    is_day: bool


@dataclass
class Forecast:
    latitude: float
    longitude: float
    timezone: str
    current: Current
    hours: list[Hour]
    days: list[Day]
    alerts: list[dict] = field(default_factory=list)
    provider: str = "Open-Meteo"

    def to_dict(self) -> dict:
        return asdict(self)


class WeatherProvider(Protocol):
    name: str

    async def forecast(self, lat: float, lon: float) -> Forecast: ...
    async def search(self, query: str) -> list[dict]: ...


class OpenMeteo:
    """Free, no API key, no account (https://open-meteo.com). Non-commercial personal use."""
    name = "Open-Meteo"
    FORECAST = "https://api.open-meteo.com/v1/forecast"
    GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(10, connect=6), transport=transport,
                                       headers={"User-Agent": USER_AGENT})

    async def aclose(self) -> None:
        await self._http.aclose()

    async def forecast(self, lat: float, lon: float) -> Forecast:
        hourly = ("temperature_2m,apparent_temperature,precipitation_probability,precipitation,snowfall,weather_code,"
                  "wind_speed_10m,wind_gusts_10m,relative_humidity_2m,uv_index,is_day")
        daily = ("weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,"
                 "precipitation_sum,precipitation_probability_max,snowfall_sum,wind_speed_10m_max,wind_gusts_10m_max,"
                 "uv_index_max,sunrise,sunset")
        current = ("temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,"
                   "wind_speed_10m,wind_gusts_10m,uv_index,is_day")
        try:
            r = await self._http.get(self.FORECAST, params={
                "latitude": round(lat, 2), "longitude": round(lon, 2), "current": current, "hourly": hourly,
                "daily": daily, "timezone": "auto", "forecast_days": 3})
        except httpx.HTTPError:
            raise WeatherError("Couldn't reach the weather service. Check the internet connection.")
        if r.status_code != 200:
            raise WeatherError(f"The weather service answered {r.status_code}.")
        d = r.json()
        h, dd, c = d["hourly"], d["daily"], d["current"]

        def g(arr, i, default=0):
            v = arr[i] if arr and i < len(arr) else None
            return default if v is None else v

        hours = [Hour(time=datetime.fromisoformat(t), temp=g(h["temperature_2m"], i), feels=g(h["apparent_temperature"], i),
                      precip_prob=int(g(h["precipitation_probability"], i)), precip=g(h["precipitation"], i),
                      snow=g(h["snowfall"], i), code=int(g(h["weather_code"], i)), wind=g(h["wind_speed_10m"], i),
                      gust=g(h["wind_gusts_10m"], i), humidity=int(g(h["relative_humidity_2m"], i)),
                      uv=g(h.get("uv_index"), i, None), is_day=bool(g(h.get("is_day"), i, 1)))
                 for i, t in enumerate(h["time"])]
        days = [Day(date=t, code=int(g(dd["weather_code"], i)), high=g(dd["temperature_2m_max"], i),
                    low=g(dd["temperature_2m_min"], i), feels_high=g(dd["apparent_temperature_max"], i),
                    feels_low=g(dd["apparent_temperature_min"], i), precip_sum=g(dd["precipitation_sum"], i),
                    precip_prob=int(g(dd["precipitation_probability_max"], i)), snow_sum=g(dd["snowfall_sum"], i),
                    wind_max=g(dd["wind_speed_10m_max"], i), gust_max=g(dd["wind_gusts_10m_max"], i),
                    uv_max=g(dd.get("uv_index_max"), i, None), sunrise=g(dd.get("sunrise"), i, None),
                    sunset=g(dd.get("sunset"), i, None))
                for i, t in enumerate(dd["time"])]
        cur = Current(time=datetime.fromisoformat(c["time"]), temp=c.get("temperature_2m") or 0,
                      feels=c.get("apparent_temperature") or 0, humidity=int(c.get("relative_humidity_2m") or 0),
                      precip=c.get("precipitation") or 0, code=int(c.get("weather_code") or 0),
                      wind=c.get("wind_speed_10m") or 0, gust=c.get("wind_gusts_10m") or 0, uv=c.get("uv_index"),
                      is_day=bool(c.get("is_day", 1)))
        return Forecast(latitude=d.get("latitude", lat), longitude=d.get("longitude", lon),
                        timezone=d.get("timezone", "UTC"), current=cur, hours=hours, days=days)

    async def search(self, query: str) -> list[dict]:
        try:
            r = await self._http.get(self.GEOCODE, params={"name": query, "count": 6, "language": "en"})
        except httpx.HTTPError:
            raise WeatherError("Couldn't reach the place search. Check the internet connection.")
        if r.status_code != 200:
            raise WeatherError(f"Place search answered {r.status_code}.")
        out = []
        for p in r.json().get("results") or []:
            name = ", ".join(x for x in (p.get("name"), p.get("admin1"), p.get("country")) if x)
            out.append({"name": name, "latitude": p["latitude"], "longitude": p["longitude"]})
        return out


class NWSAlerts:
    """Active severe-weather alerts from the US National Weather Service (free, US only)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(10, connect=6), transport=transport,
                                       headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})

    async def aclose(self) -> None:
        await self._http.aclose()

    @staticmethod
    def covers(lat: float, lon: float) -> bool:
        return 18 <= lat <= 72 and -180 <= lon <= -64  # US states and territories (rough box)

    async def active(self, lat: float, lon: float) -> list[dict]:
        if not self.covers(lat, lon):
            return []
        try:
            r = await self._http.get("https://api.weather.gov/alerts/active",
                                     params={"point": f"{round(lat, 3)},{round(lon, 3)}"})
            if r.status_code != 200:
                return []
            feats = r.json().get("features") or []
        except (httpx.HTTPError, ValueError):
            return []  # alerts are a bonus; never block the forecast
        out = []
        for f in feats[:5]:
            p = f.get("properties") or {}
            out.append({"event": p.get("event"), "severity": p.get("severity"), "headline": p.get("headline"),
                        "ends": p.get("ends") or p.get("expires"), "source": "US National Weather Service"})
        return out


# ---------- National Weather Service (US) ----------

def _nws_code(text: str) -> int:
    """NWS short forecast text → closest WMO code (for icons and rules)."""
    t = (text or "").lower()
    if "thunder" in t:
        return 95
    if "freezing" in t or "sleet" in t or "ice" in t:
        return 66
    if "snow" in t or "flurr" in t:
        return 75 if "heavy" in t else 71 if "light" in t or "chance" in t or "slight" in t else 73
    if "shower" in t:
        return 80
    if "drizzle" in t:
        return 53
    if "rain" in t:
        return 65 if "heavy" in t else 61 if "light" in t or "chance" in t or "slight" in t else 63
    if "fog" in t or "haze" in t or "smoke" in t:
        return 45
    if "partly" in t:
        return 2
    if "mostly sunny" in t or "mostly clear" in t:
        return 1
    if "sunny" in t or "clear" in t:
        return 0
    if "cloudy" in t or "overcast" in t:
        return 3
    return 2


def _iso_hours(valid: str) -> list[datetime]:
    """'2026-11-29T00:00:00+00:00/PT3H' → each hour it covers (UTC)."""
    import re as _re
    from datetime import timedelta as _td
    start, dur = valid.split("/")
    m = _re.match(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", dur)
    hours = int(m.group(1) or 0) * 24 + int(m.group(2) or 0) if m else 1
    s = datetime.fromisoformat(start)
    return [s + _td(hours=i) for i in range(max(1, hours))]


class NationalWeatherService:
    """US National Weather Service (api.weather.gov): free, no key, US locations only. Used automatically when
    Open-Meteo can't be reached. It has no UV index, so UV advice is skipped with this source."""
    name = "US National Weather Service"
    BASE = "https://api.weather.gov"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(15, connect=8), transport=transport,
                                       headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, url: str) -> dict:
        try:
            r = await self._http.get(url)
        except httpx.HTTPError:
            raise WeatherError("Couldn't reach the weather service. Check the internet connection.")
        if r.status_code != 200:
            raise WeatherError(f"The weather service answered {r.status_code}.")
        return r.json()

    async def forecast(self, lat: float, lon: float) -> Forecast:
        from datetime import timedelta as _td
        from zoneinfo import ZoneInfo
        if not NWSAlerts.covers(lat, lon):
            raise WeatherError("The backup weather service only covers the US.")
        pts = (await self._get(f"{self.BASE}/points/{round(lat, 4)},{round(lon, 4)}"))["properties"]
        tz = ZoneInfo(pts.get("timeZone") or "UTC")
        periods = (await self._get(pts["forecastHourly"]))["properties"]["periods"]
        grid = (await self._get(pts["forecastGridData"]))["properties"]

        def series(key: str, scale=lambda v: v) -> dict[datetime, float]:
            out = {}
            for v in (grid.get(key) or {}).get("values", []):
                if v.get("value") is None:
                    continue
                hrs = _iso_hours(v["validTime"])
                for h in hrs:  # amounts (snow, rain) are spread evenly over the hours they cover
                    out[h.replace(minute=0, second=0)] = scale(v["value"]) / (len(hrs) if key in ("snowfallAmount", "quantitativePrecipitation") else 1)
            return out
        feels, gust = series("apparentTemperature"), series("windGust")
        snow, rain = series("snowfallAmount", lambda mm: mm / 10), series("quantitativePrecipitation")

        hours = []
        for p in periods[:72]:
            start = datetime.fromisoformat(p["startTime"])
            utc = start.astimezone(ZoneInfo("UTC")).replace(minute=0, second=0)
            temp_c = (p["temperature"] - 32) * 5 / 9 if p.get("temperatureUnit") == "F" else p["temperature"]
            wind = float((p.get("windSpeed") or "0").split()[0].split("-")[-1] or 0) * 1.609
            hours.append(Hour(time=start.astimezone(tz).replace(tzinfo=None), temp=temp_c,
                              feels=feels.get(utc, temp_c), precip_prob=int((p.get("probabilityOfPrecipitation") or {}).get("value") or 0),
                              precip=rain.get(utc, 0.0), snow=snow.get(utc, 0.0), code=_nws_code(p.get("shortForecast")),
                              wind=wind, gust=gust.get(utc, wind), humidity=int((p.get("relativeHumidity") or {}).get("value") or 0),
                              uv=None, is_day=bool(p.get("isDaytime", True))))
        if not hours:
            raise WeatherError("The weather service returned no forecast.")
        days = []
        for day in sorted({h.time.date() for h in hours})[:3]:
            hs = [h for h in hours if h.time.date() == day]
            worst = max(hs, key=lambda h: (h.code >= 95, 71 <= h.code <= 86, 51 <= h.code <= 67, h.code))
            days.append(Day(date=day.isoformat(), code=worst.code, high=max(h.temp for h in hs), low=min(h.temp for h in hs),
                            feels_high=max(h.feels for h in hs), feels_low=min(h.feels for h in hs),
                            precip_sum=sum(h.precip for h in hs), precip_prob=max(h.precip_prob for h in hs),
                            snow_sum=sum(h.snow for h in hs), wind_max=max(h.wind for h in hs),
                            gust_max=max(h.gust for h in hs), uv_max=None, sunrise=None, sunset=None))
        h0 = hours[0]
        cur = Current(time=h0.time, temp=h0.temp, feels=h0.feels, humidity=h0.humidity, precip=h0.precip,
                      code=h0.code, wind=h0.wind, gust=h0.gust, uv=None, is_day=h0.is_day)
        return Forecast(latitude=lat, longitude=lon, timezone=str(tz), current=cur, hours=hours, days=days,
                        provider=self.name)
