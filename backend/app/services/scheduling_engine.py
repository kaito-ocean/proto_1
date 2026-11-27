"""Availability engine: turns calendars + preferences into concrete free time.

Busy time = Google Calendar (free/busy) + local events + class meetings + blocked times from preferences.
Available time = inside preferred windows (working / study / gym hours), on available days, minus busy time
padded by the buffer, never in the past. Empty calendar time outside those windows is NOT available.

All times are computed in the user's time zone with zoneinfo, so DST days (23 or 25 hours) are handled.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.integrations.google_calendar.availability_service import google_busy
from app.schemas.settings import SchedulingPreferences, Window
from app.services import schedule as schedule_svc
from app.services import settings as settings_svc
from app.services.common import day_bounds, user_tz

Interval = tuple[datetime, datetime]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------- interval helpers ----------

def merge(intervals: list[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for s, e in sorted(i for i in intervals if i[1] > i[0]):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def subtract(window: Interval, busy: list[Interval]) -> list[Interval]:
    """Parts of `window` not covered by (merged) `busy`."""
    free, cursor = [], window[0]
    for s, e in busy:
        if e <= cursor or s >= window[1]:
            continue
        if s > cursor:
            free.append((cursor, min(s, window[1])))
        cursor = max(cursor, e)
        if cursor >= window[1]:
            break
    if cursor < window[1]:
        free.append((cursor, window[1]))
    return free


def window_on(day: date, w: Window, tz: ZoneInfo) -> Interval:
    start = datetime.combine(day, time.fromisoformat(w.start), tzinfo=tz)
    end = (datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz) if w.end == "24:00"
           else datetime.combine(day, time.fromisoformat(w.end), tzinfo=tz))
    return start, end


def minutes(iv: Interval) -> int:
    # Elapsed time (compare in UTC so DST days measure correctly).
    return int((iv[1].astimezone(ZoneInfo("UTC")) - iv[0].astimezone(ZoneInfo("UTC"))).total_seconds() // 60)


def round_up(dt: datetime, step: int = 15) -> datetime:
    extra = (-(dt.minute % step)) % step
    return (dt + timedelta(minutes=extra)).replace(second=0, microsecond=0)


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


# ---------- busy time ----------

@dataclass
class Busy:
    intervals: list[Interval]            # merged
    source: str                          # google | cached | not_connected
    labels: list[tuple[Interval, str]] = field(default_factory=list)


async def busy_time(db: Session, client, start: datetime, end: datetime, tz: ZoneInfo,
                    prefs: SchedulingPreferences) -> Busy:
    items = schedule_svc.get_schedule(db, start, end, tz)
    local = [((i.start_at, i.end_at), i.title) for i in items if schedule_svc.is_busy(i) and i.kind != "google"]
    g, source = await google_busy(db, client, start, end)
    if source == "not_connected":
        g = []
    blocked = []
    for d in days_between(start.astimezone(tz).date(), end.astimezone(tz).date()):
        for b in prefs.blocked:
            if d.weekday() in b.days:
                blocked.append((window_on(d, b, tz), b.label))
    all_iv = [iv for iv, _ in local] + g + [iv for iv, _ in blocked]
    labels = local + [((s, e), "Google Calendar event") for s, e in g] + blocked
    return Busy(merge(all_iv), source, labels)


# ---------- finding time ----------

@dataclass
class Slot:
    start: datetime
    end: datetime
    free_until: datetime
    score: float
    reasons: list[str]


def _windows_for(activity: str | None, prefs: SchedulingPreferences) -> tuple[list[Window], str]:
    if activity == "study" and prefs.study_hours:
        return prefs.study_hours, "your study hours"
    if activity == "gym" and prefs.gym_hours:
        return prefs.gym_hours, "your gym hours"
    return [prefs.working_hours], "your working hours"


async def find_slots(db: Session, client, *, start_date: date, end_date: date, duration_min: int,
                     activity: str | None = None, earliest: str | None = None, latest: str | None = None,
                     count: int = 3, now: datetime | None = None) -> dict:
    tz = user_tz(db)
    prefs = settings_svc.get_scheduling(db)
    now = now or datetime.now(tz)
    start_date = max(start_date, now.astimezone(tz).date())
    if end_date < start_date:
        return {"slots": [], "note": "That range is in the past.", "source": "none"}
    windows, window_name = _windows_for(activity, prefs)
    if earliest or latest:
        windows = [Window(start=earliest or "00:00", end=latest or "24:00")]
        window_name = "the hours you asked for"
    range_start, range_end = day_bounds(start_date, tz)[0], day_bounds(end_date, tz)[1]
    busy = await busy_time(db, client, range_start, range_end, tz, prefs)
    pad = timedelta(minutes=prefs.buffer_min)
    padded = merge([(s - pad, e + pad) for s, e in busy.intervals])
    duration = timedelta(minutes=duration_min)
    not_before = round_up(now.astimezone(tz))

    candidates: list[Slot] = []
    for day_index, d in enumerate(days_between(start_date, end_date)):
        if d.weekday() not in prefs.days_available:
            continue
        for w in windows:
            for fs, fe in subtract(window_on(d, w, tz), padded):
                fs = round_up(max(fs, not_before))
                if fe - fs < duration:
                    continue
                start = fs
                hour = start.astimezone(tz).hour
                score = 100 - day_index * 3
                reasons = [f"within {window_name}"]
                if hour >= 21:
                    score -= 15
                    reasons.append("late in the evening")
                elif hour < 7:
                    score -= 8
                slack = minutes((start + duration, fe))
                if slack >= 30:
                    score += 3
                    reasons.append(f"free until {fe.astimezone(tz):%H:%M}")
                candidates.append(Slot(start, start + duration, fe, score, reasons))

    # Best first, but spread over different days before offering two on the same day.
    chosen: list[Slot] = []
    used_days: set[date] = set()
    for c in sorted(candidates, key=lambda c: (-c.score, c.start)):
        d = c.start.astimezone(tz).date()
        if d not in used_days and len(chosen) < count:
            chosen.append(c)
            used_days.add(d)
    for c in sorted(candidates, key=lambda c: (-c.score, c.start)):
        if len(chosen) >= count:
            break
        if c not in chosen and all(c.start >= x.free_until or c.end <= x.start for x in chosen):
            chosen.append(c)
    chosen.sort(key=lambda c: c.start)

    note = None
    if not chosen:
        note = (f"No free {duration_min}-minute window in {window_name} between {start_date} and {end_date} "
                f"(with a {prefs.buffer_min}-minute buffer around other events).")
    elif len(chosen) < count:
        note = f"Only {len(chosen)} suitable window(s) found."
    return {
        "slots": [{"date": c.start.astimezone(tz).date().isoformat(),
                   "weekday": WEEKDAYS[c.start.astimezone(tz).weekday()],
                   "start": c.start.astimezone(tz).isoformat(), "end": c.end.astimezone(tz).isoformat(),
                   "label": f"{WEEKDAYS[c.start.astimezone(tz).weekday()]} {c.start.astimezone(tz):%H:%M}–"
                            f"{c.end.astimezone(tz):%H:%M}",
                   "reasons": c.reasons} for c in chosen],
        "note": note, "source": busy.source, "buffer_min": prefs.buffer_min,
    }


async def free_periods(db: Session, client, day: date, after: str | None = None, before: str | None = None,
                       now: datetime | None = None) -> dict:
    """Free stretches on one day (within working hours or the given range), longest first available."""
    tz = user_tz(db)
    prefs = settings_svc.get_scheduling(db)
    now = now or datetime.now(tz)
    w = Window(start=after or prefs.working_hours.start, end=before or prefs.working_hours.end)
    window = window_on(day, w, tz)
    if day == now.astimezone(tz).date():
        window = (max(window[0], round_up(now.astimezone(tz))), window[1])
    busy = await busy_time(db, client, *day_bounds(day, tz), tz, prefs)
    free = [f for f in subtract(window, busy.intervals) if minutes(f) >= prefs.min_free_min] if window[1] > window[0] else []
    longest = max(free, key=minutes, default=None)
    fmt = lambda iv: {"start": iv[0].astimezone(tz).strftime("%H:%M"), "end": iv[1].astimezone(tz).strftime("%H:%M"),
                      "minutes": minutes(iv)}
    return {"date": day.isoformat(), "weekday": WEEKDAYS[day.weekday()], "range": f"{w.start}–{w.end}",
            "free": [fmt(f) for f in free], "total_free_minutes": sum(minutes(f) for f in free),
            "longest": fmt(longest) if longest else None, "source": busy.source,
            "available_day": day.weekday() in prefs.days_available}


def analyze(db: Session, start_date: date, days: int = 7) -> dict:
    """How busy each day is (from the synced copy): events, busy/free time, longest free block, conflicts."""
    tz = user_tz(db)
    prefs = settings_svc.get_scheduling(db)
    out_days = []
    for d in days_between(start_date, start_date + timedelta(days=days - 1)):
        s, e = day_bounds(d, tz)
        items = schedule_svc.get_schedule(db, s, e, tz)
        busy_items = [i for i in items if schedule_svc.is_busy(i)]
        busy = merge([(max(i.start_at, s), min(i.end_at, e)) for i in busy_items])
        blocked = merge([window_on(d, b, tz) for b in prefs.blocked if d.weekday() in b.days])
        work = window_on(d, prefs.working_hours, tz)
        free = subtract(work, merge(busy + blocked))
        free = [f for f in free if minutes(f) >= prefs.min_free_min]
        longest = max(free, key=minutes, default=None)
        conflicts = sorted({tuple(sorted((i.title, j.title))) for i in busy_items for j in busy_items
                            if i.id < j.id and j.id in i.conflicts_with})
        out_days.append({
            "date": d.isoformat(), "weekday": WEEKDAYS[d.weekday()],
            "events": len(busy_items), "all_day": [i.title for i in items if i.all_day],
            "busy_minutes": sum(minutes(b) for b in busy),
            "free_minutes": sum(minutes(f) for f in free),
            "longest_free": ({"start": longest[0].astimezone(tz).strftime("%H:%M"),
                              "end": longest[1].astimezone(tz).strftime("%H:%M"), "minutes": minutes(longest)}
                             if longest else None),
            "big_free_blocks": [f"{f[0].astimezone(tz):%H:%M}–{f[1].astimezone(tz):%H:%M}" for f in free if minutes(f) >= 120],
            "conflicts": [f"{a} ↔ {b}" for a, b in conflicts],
            "schedule": [f"{i.start_at.astimezone(tz):%H:%M}–{i.end_at.astimezone(tz):%H:%M} {i.title}" for i in busy_items],
        })
    busiest = max(out_days, key=lambda x: x["busy_minutes"])
    lightest = max(out_days, key=lambda x: x["free_minutes"])
    return {
        "start": start_date.isoformat(), "days": out_days,
        "total_busy_hours": round(sum(x["busy_minutes"] for x in out_days) / 60, 1),
        "total_free_hours": round(sum(x["free_minutes"] for x in out_days) / 60, 1),
        "busiest_day": f"{busiest['weekday']} {busiest['date']}",
        "lightest_day": f"{lightest['weekday']} {lightest['date']}",
        "conflict_count": sum(len(x["conflicts"]) for x in out_days),
        "working_hours": f"{prefs.working_hours.start}–{prefs.working_hours.end}",
    }
