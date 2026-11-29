"""Turn a forecast into practical advice — by rules, from the forecast numbers only (nothing is guessed).

All inputs are metric (°C, km/h, mm, cm); `Units` formats them for display (°F/mph or °C/km/h).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from app.integrations.weather.provider import Day, Forecast, Hour

# ---------- conditions (WMO weather codes) ----------

CODES = {
    0: ("Clear", "sun.max.fill", "moon.stars.fill"), 1: ("Mostly clear", "sun.max.fill", "moon.fill"),
    2: ("Partly cloudy", "cloud.sun.fill", "cloud.moon.fill"), 3: ("Cloudy", "cloud.fill", "cloud.fill"),
    45: ("Fog", "cloud.fog.fill", "cloud.fog.fill"), 48: ("Freezing fog", "cloud.fog.fill", "cloud.fog.fill"),
    51: ("Light drizzle", "cloud.drizzle.fill", "cloud.drizzle.fill"), 53: ("Drizzle", "cloud.drizzle.fill", "cloud.drizzle.fill"),
    55: ("Heavy drizzle", "cloud.drizzle.fill", "cloud.drizzle.fill"),
    56: ("Freezing drizzle", "cloud.sleet.fill", "cloud.sleet.fill"), 57: ("Freezing drizzle", "cloud.sleet.fill", "cloud.sleet.fill"),
    61: ("Light rain", "cloud.rain.fill", "cloud.rain.fill"), 63: ("Rain", "cloud.rain.fill", "cloud.rain.fill"),
    65: ("Heavy rain", "cloud.heavyrain.fill", "cloud.heavyrain.fill"),
    66: ("Freezing rain", "cloud.sleet.fill", "cloud.sleet.fill"), 67: ("Freezing rain", "cloud.sleet.fill", "cloud.sleet.fill"),
    71: ("Light snow", "cloud.snow.fill", "cloud.snow.fill"), 73: ("Snow", "cloud.snow.fill", "cloud.snow.fill"),
    75: ("Heavy snow", "snowflake", "snowflake"), 77: ("Snow grains", "cloud.snow.fill", "cloud.snow.fill"),
    80: ("Rain showers", "cloud.sun.rain.fill", "cloud.moon.rain.fill"), 81: ("Rain showers", "cloud.rain.fill", "cloud.rain.fill"),
    82: ("Violent rain showers", "cloud.heavyrain.fill", "cloud.heavyrain.fill"),
    85: ("Snow showers", "cloud.snow.fill", "cloud.snow.fill"), 86: ("Heavy snow showers", "snowflake", "snowflake"),
    95: ("Thunderstorm", "cloud.bolt.rain.fill", "cloud.bolt.rain.fill"),
    96: ("Thunderstorm with hail", "cloud.bolt.rain.fill", "cloud.bolt.rain.fill"),
    99: ("Thunderstorm with hail", "cloud.bolt.rain.fill", "cloud.bolt.rain.fill"),
}


def condition(code: int) -> str:
    return CODES.get(code, ("Unknown", "questionmark", "questionmark"))[0]


def symbol(code: int, day: bool = True) -> str:
    c = CODES.get(code, ("", "cloud.fill", "cloud.fill"))
    return c[1] if day else c[2]


def is_rain(h: Hour) -> bool:
    return h.code in (51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99) or (h.precip >= 0.3 and h.snow == 0)


def is_snow(h: Hour) -> bool:
    return h.code in (71, 73, 75, 77, 85, 86) or h.snow > 0


def is_ice(h: Hour) -> bool:
    return h.code in (48, 56, 57, 66, 67)


def is_storm(h: Hour) -> bool:
    return h.code in (95, 96, 99)


# ---------- units ----------

@dataclass
class Units:
    system: str = "imperial"  # imperial | metric

    @property
    def imperial(self) -> bool:
        return self.system == "imperial"

    def t(self, c: float) -> str:
        return f"{round(c * 9 / 5 + 32) if self.imperial else round(c)}°{'F' if self.imperial else 'C'}"

    def deg(self, c: float) -> int:
        return round(c * 9 / 5 + 32) if self.imperial else round(c)

    def delta(self, dc: float) -> str:  # a temperature difference
        return f"{round(abs(dc) * 9 / 5) if self.imperial else round(abs(dc))}°{'F' if self.imperial else 'C'}"

    def wind(self, kmh: float) -> str:
        return f"{round(kmh / 1.609)} mph" if self.imperial else f"{round(kmh)} km/h"

    def precip(self, mm: float) -> str:
        return f"{mm / 25.4:.2f} in" if self.imperial else f"{mm:.1f} mm"

    def snow(self, cm: float) -> str:
        return f"{cm / 2.54:.1f} in" if self.imperial else f"{cm:.1f} cm"


# ---------- helpers ----------

def hours_on(f: Forecast, day: date, start: int = 0, end: int = 24) -> list[Hour]:
    return [h for h in f.hours if h.time.date() == day and start <= h.time.hour < end]


def day_of(f: Forecast, day: date) -> Day | None:
    return next((d for d in f.days if d.date == day.isoformat()), None)


def _h(dt: datetime) -> str:
    return dt.strftime("%-I %p").replace("AM", "AM").lstrip("0")


def _span(hours: list[Hour]) -> str:
    if not hours:
        return ""
    a, b = hours[0].time, hours[-1].time
    return _h(a) if a == b else f"{_h(a)}–{_h(b.replace(hour=(b.hour + 1) % 24))}"


def _runs(hours: list[Hour], pred) -> list[list[Hour]]:
    """Consecutive hours where pred is true."""
    runs, cur = [], []
    for h in hours:
        if pred(h):
            cur.append(h)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


SEGMENTS = (("Morning", 6, 12), ("Afternoon", 12, 17), ("Evening", 17, 22), ("Night", 22, 24))


def segments(f: Forecast, day: date, u: Units, from_hour: int = 0) -> list[dict]:
    out = []
    for name, a, b in SEGMENTS:
        hs = [h for h in hours_on(f, day, max(a, from_hour), b)]
        if not hs:
            continue
        worst = max(hs, key=lambda h: (is_storm(h), is_snow(h), is_rain(h), h.code))
        out.append({"name": name, "temp": u.t(sum(h.temp for h in hs) / len(hs)),
                    "feels": u.t(min(h.feels for h in hs)), "condition": condition(worst.code),
                    "symbol": symbol(worst.code, worst.is_day), "precip_prob": max(h.precip_prob for h in hs)})
    return out


# ---------- analysis ----------

def analyse(f: Forecast, day: date, u: Units, now: datetime | None = None, events: list[dict] | None = None) -> dict:
    """Summary, changes to prepare for, what to wear and bring, event notes — for one local day.
    `now` (local time at the location) limits today's analysis to the hours still ahead."""
    d = day_of(f, day)
    from_hour = now.hour if now and now.date() == day else 6
    waking = [h for h in hours_on(f, day, max(7, from_hour), 23)] or hours_on(f, day, from_hour, 24)
    if d is None or not waking:
        return {"available": False, "summary": "No forecast for that day yet."}

    temps = [h.temp for h in waking]
    feels = [h.feels for h in waking]
    rain_hours = [h for h in waking if is_rain(h) and h.precip_prob >= 40]
    snow_hours = [h for h in waking if is_snow(h) and (h.precip_prob >= 30 or h.snow > 0)]
    storm_hours = [h for h in waking if is_storm(h)]
    ice_hours = [h for h in waking if is_ice(h)]
    windy = [h for h in waking if h.gust >= 45 or h.wind >= 30]
    max_uv = max([h.uv for h in waking if h.uv is not None] or [0])
    humid_hot = any(h.humidity >= 70 and h.temp >= 26 for h in waking)

    # Summary: shape of the day, then precipitation and wind.
    segs = segments(f, day, u, from_hour)
    parts = []
    day_segs = [x for x in segs if x["name"] != "Night"] or segs
    if len(day_segs) >= 2:
        parts.append(", ".join(f"{x['name'] if i == 0 else x['name'].lower()} {x['temp']}"
                               + (f" and {x['condition'].lower()}" if i == 0 else "") for i, x in enumerate(day_segs)))
    elif segs:
        parts.append(f"{segs[0]['name']} {segs[0]['temp']}, {segs[0]['condition'].lower()}")
    parts.append(f"high {u.t(d.high)}, low {u.t(d.low)}")
    if storm_hours:
        parts.append(f"thunderstorms possible {_span(storm_hours)}")
    if snow_hours:
        parts.append(f"snow likely {_span(_runs(waking, lambda h: h in snow_hours)[0])}")
    elif rain_hours:
        run = _runs(waking, lambda h: h in rain_hours)[0]
        parts.append(f"rain likely {_span(run)} (up to {max(h.precip_prob for h in run)}%)")
    else:
        parts.append(f"rain unlikely ({max(h.precip_prob for h in waking)}% at most)")
    if windy:
        parts.append(f"windy, gusts up to {u.wind(max(h.gust for h in waking))}")
    summary = "; ".join(parts) + "."
    summary = summary[0].upper() + summary[1:]

    # Changes worth preparing for (only meaningful ones).
    changes = []
    hi = max(waking, key=lambda h: h.temp)
    later_low = min((h for h in waking if h.time > hi.time), key=lambda h: h.temp, default=None)
    if later_low and hi.temp - later_low.temp >= 7:
        changes.append({"kind": "temp_drop", "severity": "notice",
                        "text": f"Temperature drops about {u.delta(hi.temp - later_low.temp)} from {_h(hi.time)} "
                                f"({u.t(hi.temp)}) to {_h(later_low.time)} ({u.t(later_low.temp)}). "
                                "Bring an extra layer if you'll be out late."})
    lo = min(waking, key=lambda h: h.temp)
    later_hi = max((h for h in waking if h.time > lo.time), key=lambda h: h.temp, default=None)
    if later_hi and later_hi.temp - lo.temp >= 9:
        changes.append({"kind": "temp_rise", "severity": "info",
                        "text": f"Warms up about {u.delta(later_hi.temp - lo.temp)} from {_h(lo.time)} to "
                                f"{_h(later_hi.time)}: wear layers you can take off."})
    gap = max((h.temp - h.feels for h in waking), default=0)
    if gap >= 5:
        h = max(waking, key=lambda x: x.temp - x.feels)
        changes.append({"kind": "feels_colder", "severity": "notice",
                        "text": f"Feels much colder than it is around {_h(h.time)}: {u.t(h.feels)} vs {u.t(h.temp)}"
                                f"{' because of wind' if h.wind >= 20 else ''}."})
    for run in _runs(waking, lambda h: h in rain_hours)[:2]:
        changes.append({"kind": "rain", "severity": "notice",
                        "text": f"Rain {('starts around ' + _h(run[0].time)) if run[0] != waking[0] else 'from the start'}"
                                f"{(' and stops around ' + _h(run[-1].time.replace(hour=(run[-1].time.hour + 1) % 24))) if run[-1] != waking[-1] else ''}"
                                f" (up to {max(h.precip_prob for h in run)}% chance)."})
    if snow_hours:
        total = sum(h.snow for h in snow_hours)
        changes.append({"kind": "snow", "severity": "warning",
                        "text": f"Snow {_span(snow_hours)}" + (f", about {u.snow(total)}" if total >= 0.5 else "")
                                + ": allow extra travel time."})
    if ice_hours:
        changes.append({"kind": "ice", "severity": "warning",
                        "text": f"Freezing fog or rain {_span(ice_hours)}: roads and sidewalks may be icy."})
    if storm_hours:
        changes.append({"kind": "storm", "severity": "warning",
                        "text": f"Thunderstorms possible {_span(storm_hours)}: avoid being outside then."})
    if windy:
        g = max(windy, key=lambda h: h.gust)
        changes.append({"kind": "wind", "severity": "warning" if g.gust >= 65 else "notice",
                        "text": f"Strong wind around {_h(g.time)}, gusts up to {u.wind(g.gust)}."})
    if max_uv >= 6:
        changes.append({"kind": "uv", "severity": "info",
                        "text": f"High UV (index {round(max_uv)}) around midday: sunscreen and sunglasses."})

    # What to wear: by the coldest it will feel while you're likely out, with the day's swing.
    cold, warm = min(feels), max(feels)
    if cold <= -10:
        base = "a heavy winter coat over warm layers (thermal top), gloves, a warm hat and a scarf"
    elif cold <= 0:
        base = "a heavy coat, a warm sweater, gloves and a hat"
    elif cold <= 7:
        base = "a warm jacket over a sweater or hoodie"
    elif cold <= 13:
        base = "a jacket with a long-sleeve top or hoodie"
    elif cold <= 18:
        base = "a light jacket or hoodie over a T-shirt"
    elif cold <= 24:
        base = "a T-shirt; a light layer for later is enough"
    else:
        base = "light, breathable clothes"
    wear = [base[0].upper() + base[1:] + "."]
    if warm - cold >= 10:
        wear.append(f"Dress in layers: it ranges from {u.t(cold)} to {u.t(warm)} (feels like).")
    evening = hours_on(f, day, 17, 23)
    if evening and min(h.feels for h in evening) < cold + 0.5 and min(h.feels for h in evening) <= 13 and warm > 18:
        wear.append("It gets cold in the evening: bring a warmer layer if you'll be out.")
    if snow_hours or ice_hours:
        wear.append("Waterproof boots with good grip.")
    elif rain_hours and sum(h.precip for h in rain_hours) >= 5:
        wear.append("Waterproof shoes: heavy rain is expected.")
    if rain_hours and not snow_hours:
        wear.append("A waterproof jacket or rain layer.")
    if windy and cold <= 15:
        wear.append("A windproof outer layer.")
    if humid_hot:
        wear.append("Breathable fabrics: it's hot and humid.")

    bring = []
    if rain_hours or storm_hours:
        bring.append("Umbrella")
    if max_uv >= 6:
        bring += ["Sunglasses", "Sunscreen"]
    elif max_uv >= 4 and not rain_hours:
        bring.append("Sunglasses")
    if cold <= 3:
        bring += ["Gloves", "Warm hat"]
    if warm - cold >= 10 or (evening and min(h.feels for h in evening) <= 10 and warm > 16):
        bring.append("An extra layer")
    if warm >= 28:
        bring.append("Water")

    return {"available": True, "summary": summary, "segments": segs, "changes": changes,
            "wear": wear, "bring": list(dict.fromkeys(bring)),
            "events": event_notes(f, day, u, events or [])}


# ---------- calendar ----------

OUTDOOR = re.compile(r"\b(run|running|jog|hike|hiking|walk|walking|park|field|outdoor|outdoors|outside|picnic|bbq|"
                     r"barbecue|beach|soccer|football|baseball|softball|tennis|golf|bike|biking|cycling|garden|"
                     r"farmers market|market|festival|camping|trail|lake|pool party|ski|skiing|snowboard|sledding|"
                     r"parade|marathon|5k|10k)\b", re.I)
INDOOR = re.compile(r"\b(rink|arena|ice|hockey|stick and puck|gym|indoor|studio|office|class|lecture|library|zoom|"
                    r"meeting|call|online|webinar|mall)\b", re.I)


def event_notes(f: Forecast, day: date, u: Units, events: list[dict]) -> list[dict]:
    """Weather notes for events that are clearly outdoors, and a travel note for events with a location when
    rain, snow, ice or storms are expected around their start. The forecast is for the configured location."""
    notes = []
    for ev in events:
        start: datetime = ev["start"]
        if start.date() != day:
            continue
        text = f"{ev.get('title') or ''} {ev.get('location') or ''}"
        outdoor = bool(OUTDOOR.search(text)) and not INDOOR.search(text)
        around = [h for h in f.hours if h.time.date() == day and start.hour - 1 <= h.time.hour <= start.hour + 1]
        if not around:
            continue
        wet = [h for h in around if (is_rain(h) and h.precip_prob >= 40) or is_snow(h) or is_ice(h) or is_storm(h)]
        when = _h(start)
        if outdoor:
            if wet:
                what = "Thunderstorms" if any(map(is_storm, wet)) else "Snow" if any(map(is_snow, wet)) else "Rain"
                notes.append({"event": ev["title"], "time": when, "severity": "warning",
                              "text": f"{what} expected around {when}: your outdoor plans for “{ev['title']}” may be affected."})
            elif any(h.gust >= 45 for h in around):
                notes.append({"event": ev["title"], "time": when, "severity": "notice",
                              "text": f"Windy around {when} (gusts up to {u.wind(max(h.gust for h in around))}) for “{ev['title']}”."})
            else:
                h = min(around, key=lambda x: abs(x.time.hour - start.hour))
                notes.append({"event": ev["title"], "time": when, "severity": "info",
                              "text": f"“{ev['title']}” at {when}: {condition(h.code).lower()}, feels like {u.t(h.feels)}."})
        elif ev.get("location") and wet:
            what = "snow" if any(map(is_snow, wet)) else "icy conditions" if any(map(is_ice, wet)) else "rain"
            notes.append({"event": ev["title"], "time": when, "severity": "notice",
                          "text": f"Expect {what} when you travel to “{ev['title']}” ({when}): leave a little earlier."})
    return notes


# ---------- briefing text ----------

def briefing_section(f: Forecast, day: date, u: Units, location: str, title: str, a: dict) -> str:
    """Markdown section for the morning briefing (today) or evening review (tomorrow)."""
    if not a.get("available"):
        return ""
    d = day_of(f, day)
    lines = [f"**{title} — {location}**"]
    seg = " · ".join(f"{s['name']} {s['temp']}, {s['condition'].lower()}" for s in a["segments"] if s["name"] != "Night")
    if seg:
        lines.append(f"- {seg}")
    rain = f"rain {d.precip_prob}%" if d else ""
    lines.append(f"- High {u.t(d.high)} / low {u.t(d.low)} · {rain} · wind up to {u.wind(d.gust_max)}")
    lines.append(f"- **What to wear:** " + " ".join(a["wear"]))
    if a["bring"]:
        lines.append(f"- **Bring:** " + ", ".join(a["bring"]).lower().capitalize())
    for c in a["changes"][:3]:
        lines.append(f"- **Prepare for:** {c['text']}")
    if not a["changes"]:
        lines.append("- No big weather changes expected.")
    for al in f.alerts[:2]:
        lines.append(f"- ⚠️ **{al.get('event')}**: {al.get('headline') or ''}".rstrip(": "))
    for n in a.get("events", [])[:3]:
        lines.append(f"- {n['text']}")
    return "\n".join(lines)
