"""Smart Study Planner: priorities → study sessions in your real free time → your approval → calendar.

Allocation (deterministic):
1. Work items = open assignments due within the planning window (+1 week) or overdue, with remaining minutes
   (unfinished steps, else the estimate). Steps are worked in order (dependencies respected).
2. Free time per day = gaps inside your study hours (Settings → Scheduling) after Google Calendar, proto_1 events, classes (School + Canvas) and your
   blocked times (Settings → Scheduling), from the existing scheduling engine.
3. Each free gap is filled with sessions of `session_minutes` (shorter only down to `min_session_minutes`),
   separated by `break_minutes`, up to `max_study_hours_per_day`. Every session goes to the highest-priority item
   that still has work, is due after the session, and hasn't already had 2 sessions that day (so big work is
   spread over several days).
4. Anything that doesn't fit before its deadline is reported ("4.5 h short for X").
Proposed sessions are stored (status "proposed"); `schedule()` creates calendar events only after you confirm, and
never edits or deletes events it didn't create.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic import priority as prio
from app.academic import settings as acad_settings
from app.academic.context import when
from app.db.models import Assignment, Event, StudySession, utcnow
from app.services import scheduling_engine as engine
from app.services import settings as settings_svc

PER_ITEM_PER_DAY = 2


def _free_intervals(free: dict, day: date, tz: ZoneInfo) -> list[tuple[datetime, datetime]]:
    out = []
    for f in free.get("free") or []:
        s = datetime.combine(day, datetime.strptime(f["start"], "%H:%M").time(), tzinfo=tz)
        e = datetime.combine(day, datetime.strptime(f["end"], "%H:%M").time(), tzinfo=tz)
        if e > s:
            out.append((s, e))
    return out


def _step_queue(a: Assignment, remaining: int, session_min: int) -> list[tuple[str, int]]:
    """(label, minutes) units of work in order: unfinished steps, or plain chunks."""
    steps = [m for m in a.milestones if not m.done]
    if steps:
        return [(m.title, m.minutes) for m in sorted(steps, key=lambda m: m.ordinal)]
    return [("", remaining)]


async def build(db: Session, client, tz: ZoneInfo, *, start: date | None = None, days: int | None = None,
                now: datetime | None = None, hours_today: float | None = None) -> dict:
    s = acad_settings.get(db)
    now = now or utcnow()
    local = now.astimezone(tz)
    start = start or local.date()
    days = days or s.plan_days
    end_date = start + timedelta(days=days - 1)
    scored = prio.score_all(db, now, horizon_days=days + 7)
    items = []
    for x in scored:
        if x.remaining_min <= 0:
            continue
        items.append({"x": x, "left": x.remaining_min, "queue": _step_queue(x.assignment, x.remaining_min,
                                                                             s.session_minutes)})
    sessions: list[dict] = []
    for i in range(days):
        day = start + timedelta(days=i)
        prefs = settings_svc.get_scheduling(db)
        if day.weekday() not in prefs.days_available:
            continue
        windows = prefs.study_hours or [prefs.working_hours]  # your study hours (Settings → Scheduling)
        gaps = []
        for w in windows:
            free = await engine.free_periods(db, client, day, after=w.start, before=w.end, now=local)
            gaps += _free_intervals(free, day, tz)
        budget = s.max_study_hours_per_day * 60
        if hours_today is not None and day == local.date():
            budget = min(budget, hours_today * 60)
        per_item: dict[int, int] = {}
        for gs, ge in sorted(gaps):
            t = gs
            while budget >= s.min_session_minutes:
                length = min(s.session_minutes, int((ge - t).total_seconds() // 60), int(budget))
                if length < s.min_session_minutes:
                    break
                session_end = t + timedelta(minutes=length)
                pick = next((it for it in items if it["left"] > 0
                             and per_item.get(it["x"].assignment.id, 0) < PER_ITEM_PER_DAY
                             and (it["x"].assignment.due_at is None or it["x"].assignment.due_at >= session_end
                                  or it["x"].group == "overdue")), None)
                if pick is None:
                    break
                label, minutes = pick["queue"][0]
                use = min(length, pick["left"])
                if use < s.min_session_minutes and pick["left"] > use:
                    break
                session_end = t + timedelta(minutes=max(use, s.min_session_minutes))
                a = pick["x"].assignment
                sessions.append({"assignment_id": a.id, "course_id": a.course_id, "start": t, "end": session_end,
                                 "title": f"Study: {a.title}" + (f" — {label}" if label else ""),
                                 "reason": f"{pick['x'].group}, score {pick['x'].score}: {'; '.join(pick['x'].reasons[:3])}"})
                pick["left"] -= use
                minutes -= use
                if minutes <= 0:
                    pick["queue"].pop(0)
                    if not pick["queue"]:
                        pick["queue"] = [("", pick["left"])]
                else:
                    pick["queue"][0] = (label, minutes)
                per_item[a.id] = per_item.get(a.id, 0) + 1
                budget -= use
                t = session_end + timedelta(minutes=s.break_minutes)
    shortfalls = []
    for it in items:
        a = it["x"].assignment
        if it["left"] > 0 and a.due_at and a.due_at.astimezone(tz).date() <= end_date:
            shortfalls.append({"title": a.title, "course": a.course_name, "due": when(a.due_at, tz),
                               "hours_short": round(it["left"] / 60, 1)})
    return {"sessions": sessions, "shortfalls": shortfalls,
            "priorities": [prio.explain(x, tz) for x in scored[:8]],
            "window": f"{start:%a %b %-d} – {end_date:%a %b %-d}"}


def save_proposal(db: Session, plan: dict) -> str:
    """Store sessions as 'proposed' (replacing any earlier unapproved proposal)."""
    for old in db.scalars(select(StudySession).where(StudySession.status == "proposed")):
        db.delete(old)
    pid = uuid.uuid4().hex[:8]
    for x in plan["sessions"]:
        db.add(StudySession(assignment_id=x["assignment_id"], course_id=x["course_id"], title=x["title"][:300],
                            start_at=x["start"], end_at=x["end"], status="proposed", plan_id=pid,
                            reason=x["reason"][:500]))
    db.commit()
    return pid


def session_out(x: StudySession, tz: ZoneInfo) -> dict:
    return {"session_id": x.id, "title": x.title, "status": x.status,
            "when": f"{x.start_at.astimezone(tz):%a %b %-d, %H:%M}–{x.end_at.astimezone(tz):%H:%M}",
            **({"why": x.reason} if x.reason else {})}


def proposal(db: Session, plan_id: str) -> list[StudySession]:
    rows = list(db.scalars(select(StudySession).where(StudySession.plan_id == plan_id,
                                                      StudySession.status == "proposed").order_by(StudySession.start_at)))
    if not rows:
        raise LookupError("That study plan has no proposed sessions left (already added, or replaced by a newer "
                          "plan). Ask for a new plan.")
    return rows


async def schedule(db: Session, plan_id: str, gcal=None, gsync=None, session_ids: list[int] | None = None) -> dict:
    """Create calendar events for the proposed sessions (after the user confirmed). Never touches other events."""
    from app.services.common import user_tz
    tz = user_tz(db)
    rows = [r for r in proposal(db, plan_id) if not session_ids or r.id in session_ids]
    google = gcal is not None and getattr(gcal.auth, "connected", False)
    created, skipped = [], []
    for r in rows:
        if r.start_at < utcnow():
            r.status = "skipped"
            skipped.append(r.title)
            continue
        if google:
            from app.integrations.google_calendar import event_service as ev_svc
            item = await ev_svc.create_event(db, gcal, ev_svc.EventCreateIn(
                title=r.title, start=r.start_at.astimezone(tz), end=r.end_at.astimezone(tz),
                description="Study session planned by proto_1"))
            r.google_event_id = item.get("id")
        else:
            ev = Event(title=r.title, start_at=r.start_at, end_at=r.end_at, category="study", course_id=r.course_id,
                       description="Study session planned by proto_1")
            db.add(ev)
            db.flush()
            r.event_id = ev.id
        r.status = "scheduled"
        created.append(session_out(r, tz))
    db.commit()
    if google and gsync is not None:
        await gsync.ensure_fresh(force=True)
    return {"added_to_calendar": created, "skipped_past": skipped,
            "calendar": "Google Calendar" if google else "proto_1 calendar"}


async def unschedule(db: Session, session_id: int, gcal=None) -> str:
    """Remove a session proto_1 created (and its calendar event). Other events are never touched."""
    r = db.get(StudySession, session_id)
    if r is None:
        raise LookupError(f"No study session {session_id}")
    if r.event_id:
        ev = db.get(Event, r.event_id)
        if ev:
            db.delete(ev)
    if r.google_event_id and gcal is not None and getattr(gcal.auth, "connected", False):
        from app.integrations.google_calendar import event_service as ev_svc
        from app.db.models import GoogleEvent
        g = db.scalar(select(GoogleEvent).where(GoogleEvent.event_id == r.google_event_id))
        if g:
            await ev_svc.delete_event(db, gcal, g.id)
    title = r.title
    r.status = "skipped"
    db.commit()
    return title


def mark_missed(db: Session, now: datetime | None = None) -> list[str]:
    """Scheduled sessions whose time passed without being logged as done → missed (used by replanning)."""
    now = now or utcnow()
    out = []
    for r in db.scalars(select(StudySession).where(StudySession.status == "scheduled", StudySession.end_at < now)):
        r.status = "missed"
        out.append(r.title)
    db.commit()
    return out


def log_study(db: Session, *, session_id: int | None = None, assignment_id: int | None = None, minutes: int,
              course_id: int | None = None, now: datetime | None = None) -> StudySession:
    now = now or utcnow()
    if session_id:
        r = db.get(StudySession, session_id)
        if r is None:
            raise LookupError(f"No study session {session_id}")
        r.status, r.minutes_done = "done", minutes
    else:
        a = db.get(Assignment, assignment_id) if assignment_id else None
        r = StudySession(assignment_id=assignment_id, course_id=course_id or (a.course_id if a else None),
                         title=f"Study: {a.title}" if a else "Study", start_at=now - timedelta(minutes=minutes),
                         end_at=now, status="done", minutes_done=minutes)
        db.add(r)
    db.commit()
    return r


def stale_future_sessions(db: Session, now: datetime | None = None) -> list[StudySession]:
    """Scheduled sessions for work that is already finished (candidates to remove when replanning)."""
    now = now or utcnow()
    out = []
    for r in db.scalars(select(StudySession).where(StudySession.status == "scheduled", StudySession.start_at > now)):
        a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
        if a is None or a.completed:
            out.append(r)
    return out


def suggest_now(db: Session, tz: ZoneInfo, hours: float, now: datetime | None = None) -> dict:
    """'I have 3 hours, what should I work on?' — split the time over the top priorities (no calendar)."""
    s = acad_settings.get(db)
    left = int(hours * 60)
    out = []
    for x in prio.score_all(db, now, horizon_days=21):
        if left < s.min_session_minutes:
            break
        use = min(x.remaining_min, s.session_minutes * 2, left)
        if use < s.min_session_minutes:
            continue
        nxt = next((m.title for m in sorted(x.assignment.milestones, key=lambda m: m.ordinal) if not m.done), None)
        out.append({"title": x.assignment.title, "course": x.assignment.course_name, "minutes": use,
                    **({"start_with": nxt} if nxt else {}), "why": "; ".join(x.reasons[:3]), "group": x.group})
        left -= use + s.break_minutes
    return {"plan": out, "breaks": f"{s.break_minutes} min between blocks",
            "unused_minutes": max(0, left) if out else int(hours * 60)}
