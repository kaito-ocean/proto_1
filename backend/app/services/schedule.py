"""Events, class meetings and conflict detection."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Course, Event, GoogleCalendar, GoogleEvent, Task
from app.schemas.schedule import EventCreate, EventUpdate, ScheduleItem
from app.services.common import Invalid, apply_patch, get_or_404, require


def list_events(db: Session, start: datetime, end: datetime) -> list[Event]:
    """Events overlapping [start, end)."""
    stmt = select(Event).where(Event.start_at < end, Event.end_at > start).order_by(Event.start_at)
    return list(db.scalars(stmt))


def create_event(db: Session, data: EventCreate) -> Event:
    require(db, Course, data.course_id, "Course")
    require(db, Task, data.task_id, "Task")
    ev = Event(**data.model_dump())
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev


def update_event(db: Session, event_id: int, data: EventUpdate) -> Event:
    ev = get_or_404(db, Event, event_id)
    patch = data.model_dump(exclude_unset=True)
    require(db, Course, patch.get("course_id"), "Course")
    require(db, Task, patch.get("task_id"), "Task")
    apply_patch(ev, patch)
    if ev.end_at <= ev.start_at:
        raise Invalid("end_at must be after start_at")
    db.commit()
    db.refresh(ev)
    return ev


def delete_event(db: Session, event_id: int) -> None:
    db.delete(get_or_404(db, Event, event_id))
    db.commit()


def class_occurrences(db: Session, start: datetime, end: datetime, tz: ZoneInfo) -> list[ScheduleItem]:
    """Expand each active course's weekly meetings into concrete blocks within [start, end)."""
    items: list[ScheduleItem] = []
    courses = db.scalars(select(Course).where(Course.archived.is_(False)))
    first_day = start.astimezone(tz).date()
    last_day = end.astimezone(tz).date()
    for course in courses:
        for idx, m in enumerate(course.schedule or []):
            day = first_day
            while day <= last_day:
                if day.weekday() == m["weekday"]:
                    s = datetime.combine(day, time.fromisoformat(m["start"]), tzinfo=tz)
                    e = datetime.combine(day, time.fromisoformat(m["end"]), tzinfo=tz)
                    if s < end and e > start:
                        items.append(ScheduleItem(
                            id=f"class-{course.id}-{day.isoformat()}-{idx}", kind="class", course_id=course.id,
                            title=course.name, start_at=s, end_at=e, category="class", location=m.get("location")))
                day += timedelta(days=1)
    return items


def google_items(db: Session, start: datetime, end: datetime) -> list[ScheduleItem]:
    """Google events from the local copy (selected calendars)."""
    stmt = (select(GoogleEvent, GoogleCalendar).join(GoogleCalendar, GoogleEvent.calendar_id == GoogleCalendar.id)
            .where(GoogleCalendar.selected.is_(True), GoogleEvent.start_at < end, GoogleEvent.end_at > start,
                   GoogleEvent.status != "cancelled"))
    return [ScheduleItem(id=f"google-{e.id}", kind="google", google_ref=e.id, calendar_id=c.id, calendar_name=c.summary,
                         color=c.color, title=e.summary, start_at=e.start_at, end_at=e.end_at, location=e.location,
                         all_day=e.all_day, recurring=e.recurring_event_id is not None, transparent=e.transparent,
                         writable=c.writable, category="google")
            for e, c in db.execute(stmt)]


def canvas_items(db: Session, start: datetime, end: datetime, existing: list[ScheduleItem]) -> list[ScheduleItem]:
    """Canvas calendar events (class meetings, exams…) from the local Canvas copy, if Canvas is connected and
    "Show in schedule" is on. Skipped when the same event (title + start) is already in Google Calendar."""
    from app.db.models import CanvasCalendarEvent, CanvasCourse
    from app.integrations.canvas.state import canvas_in_schedule
    if not canvas_in_schedule(db):
        return []
    seen = {(i.title.strip().lower(), i.start_at) for i in existing}
    stmt = (select(CanvasCalendarEvent, CanvasCourse)
            .outerjoin(CanvasCourse, CanvasCalendarEvent.course_id == CanvasCourse.id)
            .where(CanvasCalendarEvent.removed.is_(False), CanvasCalendarEvent.start_at < end,
                   CanvasCalendarEvent.end_at > start))
    out = []
    for e, c in db.execute(stmt):
        if c is not None and not c.active or e.end_at is None or (e.title.strip().lower(), e.start_at) in seen:
            continue
        out.append(ScheduleItem(id=f"canvas-{e.id}", kind="canvas", title=e.title or "Canvas event",
                                start_at=e.start_at, end_at=max(e.end_at, e.start_at), category=e.kind,
                                location=e.location, all_day=e.all_day or e.end_at <= e.start_at,
                                calendar_name=f"Canvas · {c.name}" if c else "Canvas"))
    return out


def is_busy(item: ScheduleItem) -> bool:
    """All-day items (birthdays, holidays…) and 'show as free' events don't block time."""
    return not item.all_day and not item.transparent and not item.completed


def annotate_conflicts(items: list[ScheduleItem]) -> list[ScheduleItem]:
    """Mark items whose times overlap. Sorted sweep: compare each item with the ones still running."""
    items.sort(key=lambda i: (i.start_at, i.end_at))
    active: list[ScheduleItem] = []
    for item in items:
        if not is_busy(item):
            continue
        active = [a for a in active if a.end_at > item.start_at]
        for a in active:
            a.conflicts_with.append(item.id)
            item.conflicts_with.append(a.id)
        active.append(item)
    return items


def get_schedule(db: Session, start: datetime, end: datetime, tz: ZoneInfo) -> list[ScheduleItem]:
    items = [
        ScheduleItem(id=f"event-{e.id}", kind="event", event_id=e.id, course_id=e.course_id, title=e.title,
                     start_at=e.start_at, end_at=e.end_at, category=e.category, location=e.location,
                     completed=e.completed)
        for e in list_events(db, start, end)
    ]
    items += class_occurrences(db, start, end, tz)
    items += google_items(db, start, end)
    items += canvas_items(db, start, end, items)
    return annotate_conflicts(items)


def free_slots(items: list[ScheduleItem], day: date, tz: ZoneInfo,
               day_start: time = time(7), day_end: time = time(22), min_minutes: int = 15) -> list[tuple[datetime, datetime]]:
    """Gaps between busy blocks during waking hours (used by the dashboard and, later, AI day planning)."""
    cursor = datetime.combine(day, day_start, tzinfo=tz)
    stop = datetime.combine(day, day_end, tzinfo=tz)
    gaps = []
    for it in sorted((i for i in items if is_busy(i)), key=lambda i: i.start_at):
        s, e = it.start_at.astimezone(tz), it.end_at.astimezone(tz)
        if e <= cursor or s >= stop:
            continue
        if (s - cursor).total_seconds() >= min_minutes * 60:
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if (stop - cursor).total_seconds() >= min_minutes * 60:
        gaps.append((cursor, stop))
    return gaps
