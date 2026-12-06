"""Weather Intelligence against a fake Open-Meteo / NWS: rules, API, no made-up data, briefings."""

import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.integrations.weather import analysis as an
from app.integrations.weather.provider import Forecast, OpenMeteo
from app.main import create_app
from tests.conftest import TOKEN, FakeLLM

TZ = "America/Denver"


def fake_payload(start: date, temps: list[float], codes=None, probs=None, gust=10.0, snow=None) -> dict:
    """3 days of hourly data; `temps` (24 values) is repeated for each day."""
    times, t, feels, pp, pr, sn, wc, ws, wg, rh, uv, isday = ([] for _ in range(12))
    for d in range(3):
        for h in range(24):
            times.append(f"{start + timedelta(days=d)}T{h:02d}:00")
            t.append(temps[h])
            feels.append(temps[h] - (4 if gust >= 40 else 1))
            pp.append((probs or [0] * 24)[h])
            pr.append(1.5 if (probs or [0] * 24)[h] >= 60 else 0)
            sn.append((snow or [0] * 24)[h])
            wc.append((codes or [1] * 24)[h])
            ws.append(gust / 2)
            wg.append(gust)
            rh.append(50)
            uv.append(7 if 11 <= h <= 14 else 1)
            isday.append(1 if 7 <= h <= 18 else 0)
    days = [str(start + timedelta(days=d)) for d in range(3)]
    return {
        "latitude": 39.68, "longitude": -104.96, "timezone": TZ,
        "current": {"time": f"{start}T08:00", "temperature_2m": temps[8], "apparent_temperature": temps[8] - 1,
                    "relative_humidity_2m": 50, "precipitation": 0, "weather_code": 1, "wind_speed_10m": gust / 2,
                    "wind_gusts_10m": gust, "uv_index": 2, "is_day": 1},
        "hourly": {"time": times, "temperature_2m": t, "apparent_temperature": feels, "precipitation_probability": pp,
                   "precipitation": pr, "snowfall": sn, "weather_code": wc, "wind_speed_10m": ws, "wind_gusts_10m": wg,
                   "relative_humidity_2m": rh, "uv_index": uv, "is_day": isday},
        "daily": {"time": days, "weather_code": [61] * 3, "temperature_2m_max": [max(temps)] * 3,
                  "temperature_2m_min": [min(temps)] * 3, "apparent_temperature_max": [max(temps) - 1] * 3,
                  "apparent_temperature_min": [min(temps) - 2] * 3, "precipitation_sum": [3.0] * 3,
                  "precipitation_probability_max": [max(probs or [0])] * 3, "snowfall_sum": [0] * 3,
                  "wind_speed_10m_max": [gust / 2] * 3, "wind_gusts_10m_max": [gust] * 3, "uv_index_max": [7] * 3,
                  "sunrise": [f"{d}T06:50" for d in days], "sunset": [f"{d}T16:40" for d in days]},
    }


# A mild day that turns cold in the evening, rain 4–7 PM.
MILD_THEN_COLD = [2, 2, 1, 1, 1, 2, 3, 5, 8, 11, 13, 15, 16, 17, 17, 16, 14, 11, 8, 6, 4, 3, 2, 2]
RAIN_4_7 = [0] * 16 + [70, 80, 60] + [0] * 5
CODES_4_7 = [2] * 16 + [63, 63, 61] + [2] * 5


class FakeWeather:
    def __init__(self, payload):
        self.payload, self.fail, self.calls, self.alerts = payload, False, 0, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.weather.gov":
            assert request.headers["user-agent"].startswith("proto_1")
            return httpx.Response(200, json={"features": [{"properties": a} for a in self.alerts]})
        if "geocoding" in request.url.host:
            return httpx.Response(200, json={"results": [{"name": "Denver", "admin1": "Colorado", "country": "United States",
                                                          "latitude": 39.74, "longitude": -104.99}]})
        self.calls += 1
        if self.fail:
            return httpx.Response(502, json={"error": True})
        assert request.url.params["latitude"] == "39.68"  # rounded coordinates only
        return httpx.Response(200, json=self.payload)


def forecast(payload) -> Forecast:
    async def go():
        p = OpenMeteo(httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
        try:
            return await p.forecast(39.6812, -104.9611)
        finally:
            await p.aclose()
    return asyncio.run(go())


def test_analysis_finds_drop_rain_and_dresses_for_the_whole_day():
    today = date(2026, 11, 30)
    f = forecast(fake_payload(today, MILD_THEN_COLD, CODES_4_7, RAIN_4_7))
    a = an.analyse(f, today, an.Units("imperial"), now=datetime(2026, 11, 30, 7, 0))
    assert "rain likely 4 PM–7 PM" in a["summary"] and "high 63°F, low 34°F" in a["summary"]
    kinds = {c["kind"] for c in a["changes"]}
    assert {"temp_drop", "rain"} <= kinds
    drop = next(c for c in a["changes"] if c["kind"] == "temp_drop")
    assert "drops about" in drop["text"] and "°F" in drop["text"]
    assert any("jacket" in w.lower() for w in a["wear"]) and any("layers" in w.lower() for w in a["wear"])
    assert "Umbrella" in a["bring"] and "Sunscreen" in a["bring"]
    metric = an.analyse(f, today, an.Units("metric"), now=datetime(2026, 11, 30, 7, 0))
    assert "high 17°C" in metric["summary"]


def test_calm_day_says_so_and_cold_wind_changes_clothes():
    today = date(2026, 11, 30)
    calm = an.analyse(forecast(fake_payload(today, [10] * 24)), today, an.Units("imperial"))
    assert {c["kind"] for c in calm["changes"]} <= {"uv"} and "rain unlikely" in calm["summary"]  # only the (real) UV
    cold = an.analyse(forecast(fake_payload(today, [-6] * 24, gust=55)), today, an.Units("imperial"))
    assert any("heavy" in w.lower() or "gloves" in w.lower() for w in cold["wear"])
    assert any(c["kind"] == "wind" for c in cold["changes"]) and "Gloves" in cold["bring"]


def test_event_notes_only_for_outdoor_or_travel():
    today = date(2026, 11, 30)
    f = forecast(fake_payload(today, MILD_THEN_COLD, CODES_4_7, RAIN_4_7))
    events = [{"title": "Run in the park", "location": None, "start": datetime(2026, 11, 30, 17)},
              {"title": "Stick and Puck", "location": "Ice Rink", "start": datetime(2026, 11, 30, 17)},
              {"title": "Dentist", "location": "123 Main St", "start": datetime(2026, 11, 30, 17)},
              {"title": "Zoom call", "location": None, "start": datetime(2026, 11, 30, 17)}]
    notes = an.event_notes(f, today, an.Units("imperial"), events)
    texts = " | ".join(n["text"] for n in notes)
    assert "outdoor plans for “Run in the park”" in texts
    assert "travel to “Dentist”" in texts and "travel to “Stick and Puck”" in texts  # indoor, but you still travel
    assert "Zoom call" not in texts


@pytest.fixture
def wx(tmp_path):
    today = datetime.now(ZoneInfo(TZ)).date()
    fake = FakeWeather(fake_payload(today, MILD_THEN_COLD, CODES_4_7, RAIN_4_7))
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=TOKEN, PROTO_1_REMINDERS=False, _env_file=None)
    app = create_app(cfg, weather_transport=httpx.MockTransport(fake))
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        c.fake = fake
        yield c


def test_api_location_units_and_no_made_up_data(wx):
    r = wx.get("/api/weather").json()
    assert r["needs_location"] is True  # nothing configured: no guessing a place
    places = wx.get("/api/weather/search", params={"q": "Denver"}).json()
    assert places[0]["name"] == "Denver, Colorado, United States"
    wx.patch("/api/weather/settings", json={"manual": places[0], "use_device_location": True})
    wx.put("/api/weather/device-location", json={"latitude": 39.68123, "longitude": -104.96111, "name": "Denver"})
    s = wx.get("/api/weather/settings").json()
    assert s["device"]["latitude"] == 39.68  # stored rounded
    wx.fake.alerts = [{"event": "Winter Storm Warning", "severity": "Severe", "headline": "Heavy snow tonight"}]
    r = wx.get("/api/weather").json()
    assert r["location"] == {"name": "Denver", "source": "device"} and r["current"]["unit"] == "°F"
    assert len(r["hourly"]) <= 24 and r["daily"][0]["high"] == 63 and r["alerts"][0]["event"] == "Winter Storm Warning"
    assert r["analysis"]["available"] in (True, False)
    tomorrow = wx.get("/api/weather", params={"day": "tomorrow"}).json()
    assert tomorrow["day"] == "tomorrow" and tomorrow["analysis"]["available"] is True
    wx.patch("/api/weather/settings", json={"units": "metric"})
    assert wx.get("/api/weather").json()["daily"][0]["high"] == 17
    assert wx.patch("/api/weather/settings", json={"units": "kelvin"}).status_code == 422
    assert wx.patch("/api/weather/settings", json={"device": {}}).status_code == 422  # only the Mac sets this

    # The service goes down: the last forecast is shown (marked stale) — after 3 hours, nothing at all.
    calls = wx.fake.calls
    wx.app.state.weather._cache = {k: (v[0] - 16 * 60, v[1]) for k, v in wx.app.state.weather._cache.items()}
    wx.fake.fail = True
    r = wx.get("/api/weather").json()
    assert r["stale"] is True and wx.fake.calls == calls + 1
    wx.app.state.weather._cache = {}
    r = wx.get("/api/weather")
    assert r.status_code == 503 and "weather service" in r.json()["detail"]
    wx.patch("/api/weather/settings", json={"enabled": False})
    assert wx.get("/api/weather").json() == {"enabled": False}


def test_morning_and_evening_briefings_include_weather(wx):
    from app.db.models import utcnow
    from app.services import assistant
    n = iter(range(1, 100))

    def brief(which):  # each forced briefing gets its own second (they're de-duplicated per second)
        return asyncio.run(assistant.briefing(wx.app.state, which, now=utcnow() + timedelta(seconds=next(n)), force=True))
    wx.patch("/api/weather/settings", json={"manual": {"name": "Denver, Colorado", "latitude": 39.68, "longitude": -104.96},
                                            "use_device_location": False})
    wx.app.state.llm.script = ["- Busy day ahead.", "Mild now, colder later — bring a layer."]
    r = brief("morning")
    assert "**Weather Today — Denver**" in r["body"] and "What to wear" in r["body"]
    assert "Mild now, colder later" in r["body"]  # the AI's one sentence, from the analysis
    wx.app.state.llm.fail = "down"
    r = brief("evening")
    assert "**Tomorrow's Weather — Denver**" in r["body"] and "Prepare for" in r["body"]
    wx.patch("/api/weather/settings", json={"in_evening": False})
    r = brief("evening")
    assert "Tomorrow's Weather" not in r["body"]
    wx.fake.fail = True
    wx.app.state.weather._cache = {}
    r = brief("morning")
    assert "Weather Today" not in r["body"]  # unavailable: left out, never invented


def test_backup_provider_when_open_meteo_is_down(tmp_path):
    """Open-Meteo unreachable: the US National Weather Service is used instead (real data, clearly labelled)."""
    from app.integrations.weather.service import Place, WeatherService
    hourly = [{"startTime": f"2026-11-30T{h:02d}:00:00-07:00", "isDaytime": 7 <= h <= 17, "temperature": 30 + h,
               "temperatureUnit": "F", "probabilityOfPrecipitation": {"value": 80 if 15 <= h <= 17 else 0},
               "relativeHumidity": {"value": 60}, "windSpeed": "5 to 10 mph",
               "shortForecast": "Rain Showers" if 15 <= h <= 17 else "Partly Sunny"} for h in range(24)]
    grid = {"apparentTemperature": {"values": [{"validTime": "2026-11-30T07:00:00+00:00/PT24H", "value": -3}]},
            "windGust": {"values": [{"validTime": "2026-11-30T07:00:00+00:00/PT24H", "value": 30}]},
            "snowfallAmount": {"values": []}, "quantitativePrecipitation": {"values": [
                {"validTime": "2026-11-30T22:00:00+00:00/PT3H", "value": 6}]}}

    def handler(r: httpx.Request):
        if r.url.host == "api.open-meteo.com":
            raise httpx.ConnectTimeout("down")
        if r.url.path.startswith("/points/"):
            return httpx.Response(200, json={"properties": {"timeZone": TZ, "forecastHourly": "https://api.weather.gov/h",
                                                            "forecastGridData": "https://api.weather.gov/g"}})
        if r.url.path == "/h":
            return httpx.Response(200, json={"properties": {"periods": hourly}})
        if r.url.path == "/g":
            return httpx.Response(200, json={"properties": grid})
        return httpx.Response(200, json={"features": []})

    async def go():
        s = WeatherService(transport=httpx.MockTransport(handler))
        try:
            return (await s.forecast(Place(name="Denver", latitude=39.74, longitude=-104.98)))[0]
        finally:
            await s.aclose()
    f = asyncio.run(go())
    assert f.provider == "US National Weather Service" and len(f.hours) == 24
    h15 = f.hours[15]
    assert h15.precip_prob == 80 and h15.code == 80 and round(h15.precip, 1) == 2.0 and h15.feels == -3
    assert f.days[0].high > f.days[0].low and f.days[0].uv_max is None
    a = an.analyse(f, date(2026, 11, 30), an.Units("imperial"))
    assert "Umbrella" in a["bring"]
