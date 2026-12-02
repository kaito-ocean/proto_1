"""Natural-language quick add: "Finance homework tomorrow 5pm !high #university every week".

Deterministic and local (no AI). Recognises dates, times, priority (!high, !!), projects or tags (#name)
and repeats ("every monday"). Whatever isn't recognised stays in the title.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import TaskProject

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAY_ALIASES = {d[:3]: i for i, d in enumerate(DAYS)} | {d: i for i, d in enumerate(DAYS)} | {"tues": 1, "thur": 3, "thurs": 3}
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                           "dec"])}
PRIORITY = {"low": "low", "normal": "medium", "medium": "medium", "med": "medium", "high": "high", "urgent": "urgent",
            "!": "urgent", "1": "low", "2": "medium", "3": "high", "4": "urgent"}
UNITS = {"day": "daily", "days": "daily", "week": "weekly", "weeks": "weekly", "month": "monthly",
         "months": "monthly", "year": "yearly", "years": "yearly"}
_DAY = r"(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|nesday|rsday|urday|sday)?"
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_TIME = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)"


def _norm(name: str) -> str:
    return re.sub(r"[\s_\-]+", " ", name).strip().lower()


def parse(text: str, db: Session, tz: ZoneInfo, now: datetime | None = None) -> dict:
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    today = now.date()
    s = f" {text.strip()} "
    out: dict = {"priority": None, "project_id": None, "project": None, "tags": [], "repeat": None,
                 "repeat_every": None, "due_at": None, "due_has_time": None}
    day: date | None = None
    at: time | None = None

    def take(pattern, fn):
        nonlocal s
        m = re.search(pattern, s, re.I)
        if m and fn(m) is not False:
            s = s[:m.start()] + " " + s[m.end():]
            return True
        return False

    # priority: !high, !urgent, !!, !3
    take(r"(?<=\s)!(low|normal|medium|med|high|urgent|!|[1-4])?(?=\s)",
         lambda m: out.__setitem__("priority", "high" if m.group(1) is None else PRIORITY[m.group(1).lower()]))
    # #project or #tag (a hashtag that names an existing project picks it; the rest become tags)
    projects = {_norm(p.name): p for p in db.scalars(select(TaskProject))}
    while True:
        m = re.search(r"(?<=\s)#([\w\-]+)(?=[\s,.;]|$)", s, re.UNICODE)
        if not m:
            break
        p = projects.get(_norm(m.group(1)))
        if p and out["project_id"] is None:
            out["project_id"], out["project"] = p.id, p.name
        elif m.group(1).lower() not in out["tags"]:
            out["tags"].append(m.group(1).lower())
        s = s[:m.start()] + " " + s[m.end():]

    # repeats
    def rep(m):
        nonlocal day
        g = m.group(1).lower()
        n = int(m.group(2)) if m.group(2) else 1
        unit = (m.group(3) or "").lower()
        if g in ("daily",):
            out["repeat"] = "daily"
        elif g in ("weekly",):
            out["repeat"] = "weekly"
        elif g in ("monthly",):
            out["repeat"] = "monthly"
        elif g in ("yearly", "annually"):
            out["repeat"] = "yearly"
        elif unit in ("weekday", "weekdays"):
            out["repeat"] = "weekdays"
        elif unit in UNITS:
            out["repeat"] = UNITS[unit]
            out["repeat_every"] = n if n > 1 else None
        elif unit[:3] in DAY_ALIASES:
            out["repeat"] = "weekly"
            day = _next_weekday(today, DAY_ALIASES[unit[:3]], allow_today=True)
        else:
            return False
    take(r"\s(daily|weekly|monthly|yearly|annually)(?=\s)", lambda m: rep(_Fake(m.group(1), None, None)))
    take(r"\s(every)\s+(?:(\d+)\s+)?(weekdays?|days?|weeks?|months?|years?|" + _DAY + r")(?=\s)",
         lambda m: rep(_Fake("every", m.group(2), m.group(3))))

    # time
    def set_time(h, mi, ap):
        nonlocal at
        h, mi = int(h), int(mi or 0)
        ap = (ap or "").replace(".", "").lower()
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if h > 23 or mi > 59:
            return False
        at = time(h, mi)
    if not take(r"\s(?:at\s+)?" + _TIME + r"(?=[\s,.;])", lambda m: set_time(m.group(1), m.group(2), m.group(3))):
        if not take(r"\s(?:at\s+)?(\d{1,2}):(\d{2})(?=[\s,.;])", lambda m: set_time(m.group(1), m.group(2), None)):
            if not take(r"\sat\s+(\d{1,2})(?=[\s,.;])",  # "at 5" → afternoon if 1–7
                        lambda m: set_time(int(m.group(1)) + (12 if 1 <= int(m.group(1)) <= 7 else 0), 0, None)):
                take(r"\s(?:at\s+|in the\s+|this\s+)?(noon|midday|midnight|morning|afternoon|evening|tonight)(?=\s)",
                     lambda m: _named_time(m.group(1).lower(), set_time))

    # date
    def set_day(d):
        nonlocal day
        day = d
    if day is None:
        (take(r"\s(today|tod)(?=\s)", lambda m: set_day(today))
         or take(r"\s(tomorrow|tmrw?|tmr)(?=\s)", lambda m: set_day(today + timedelta(days=1)))
         or take(r"\s(?:on\s+)?(\d{4})-(\d{2})-(\d{2})(?=\s)",
                 lambda m: set_day(_safe(int(m.group(1)), int(m.group(2)), int(m.group(3)))) if _safe(
                     int(m.group(1)), int(m.group(2)), int(m.group(3))) else False)
         or take(r"\s(?:on\s+)?" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?=[\s,])",
                 lambda m: _md(today, MONTHS[m.group(1).lower()[:3]], int(m.group(2)), set_day))
         or take(r"\s(?:on\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r"(?=[\s,])",
                 lambda m: _md(today, MONTHS[m.group(2).lower()[:3]], int(m.group(1)), set_day))
         or take(r"\sin\s+(\d+|a|an|one|two|three)\s+(days?|weeks?|months?)(?=\s)",
                 lambda m: set_day(_in(today, m.group(1), m.group(2))))
         or take(r"\snext\s+(week|month)(?=\s)",
                 lambda m: set_day(_next_weekday(today, 0) if m.group(1).lower() == "week" else _add_month(today)))
         or take(r"\s(?:on\s+|next\s+|this\s+)?" + _DAY + r"(?=[\s,])",
                 lambda m: set_day(_next_weekday(today, DAY_ALIASES[m.group(1).lower()[:3]],
                                                 allow_today=False))))
    if at is not None and day is None:
        day = today if datetime.combine(today, at) > now.replace(tzinfo=None) else today + timedelta(days=1)
    if day is not None:
        local = datetime.combine(day, at or time(0, 0), tzinfo=tz)
        out["due_at"] = local.astimezone(timezone.utc)
        out["due_has_time"] = None if at is not None else False
    if out["repeat"] and day is None:
        out["due_at"] = datetime.combine(today, time(0, 0), tzinfo=tz).astimezone(timezone.utc)
        out["due_has_time"] = False

    title = re.sub(r"\s+", " ", s).strip(" ,;-")
    out["title"] = title or text.strip()
    return out


class _Fake:
    def __init__(self, *groups):
        self._g = groups

    def group(self, i):
        return self._g[i - 1]


def _named_time(name, set_time):
    return set_time(*{"noon": (12, 0), "midday": (12, 0), "midnight": (23, 59), "morning": (9, 0),
                      "afternoon": (14, 0), "evening": (18, 0), "tonight": (20, 0)}[name], None)


def _safe(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _md(today, month, dom, set_day):
    d = _safe(today.year, month, dom)
    if d is None:
        return False
    if d < today:
        d = _safe(today.year + 1, month, dom) or d
    set_day(d)


def _next_weekday(today: date, wd: int, allow_today: bool = False) -> date:
    ahead = (wd - today.weekday()) % 7
    if ahead == 0 and not allow_today:
        ahead = 7
    return today + timedelta(days=ahead)


def _add_month(d: date, n: int = 1) -> date:
    import calendar
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def _in(today: date, n: str, unit: str) -> date:
    k = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}.get(n.lower()) or int(n)
    u = unit.lower().rstrip("s")
    if u == "day":
        return today + timedelta(days=k)
    if u == "week":
        return today + timedelta(weeks=k)
    return _add_month(today, k)
