"""Reminders.

A scanner runs every minute and creates Notification rows. Each reminder has a dedupe_key
(e.g. "task_overdue:12:2026-11-27T15:00") with a unique constraint, so the same reminder is
never created twice — even across restarts. Changing a due date creates a new key, so you get
reminded about the new date.

Delivery is pluggable: today the only channel is "in-app" (the row itself, shown under the bell).
A desktop or email channel can be added by implementing Channel.deliver and registering it.
"""

import logging
from datetime import datetime, time, timedelta
from typing import Protocol

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Assignment, Event, Habit, HabitFrequency, Notification, Setting, Task, TaskStatus, utcnow
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services.common import day_bounds, local_today, user_tz

log = logging.getLogger(__name__)


class NotificationSettings(BaseModel):
    assignments: bool = True
    assignment_hours_before: int = Field(default=24, ge=1, le=168)
    overdue_tasks: bool = True
    events: bool = True
    event_minutes_before: int = Field(default=15, ge=1, le=240)
    habits: bool = True
    habit_reminder_time: str = "20:00"
    daily_plan: bool = True
    daily_plan_time: str = "08:00"

    @field_validator("habit_reminder_time", "daily_plan_time")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        time.fromisoformat(v)
        return v


def get_settings(db: Session) -> NotificationSettings:
    row = db.get(Setting, "notifications")
    return NotificationSettings(**(row.value if row and isinstance(row.value, dict) else {}))


def save_settings(db: Session, patch: dict) -> NotificationSettings:
    merged = NotificationSettings(**{**get_settings(db).model_dump(), **patch})
    row = db.get(Setting, "notifications")
    if row:
        row.value = merged.model_dump()
    else:
        db.add(Setting(key="notifications", value=merged.model_dump()))
    db.commit()
    return merged


class Channel(Protocol):
    def deliver(self, n: Notification) -> None: ...


class InAppChannel:
    """The notification row is the in-app message; nothing else to do."""

    def deliver(self, n: Notification) -> None:
        pass


CHANNELS: list[Channel] = [InAppChannel()]


def _add(db: Session, kind: str, key: str, title: str, body: str | None, link: str | None) -> bool:
    if db.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
        return False
    n = Notification(kind=kind, dedupe_key=key, title=title[:300], body=body, link=link)
    db.add(n)
    try:
        db.commit()
    except IntegrityError:  # created concurrently
        db.rollback()
        return False
    for ch in CHANNELS:
        try:
            ch.deliver(n)
        except Exception:
            log.exception("Notification channel failed")
    return True


def _briefing_replaces_daily_plan(db: Session) -> bool:
    from app.services.assistant import get_settings as assistant_settings
    s = assistant_settings(db)
    return s.enabled and s.morning_on


def scan(db: Session, now: datetime | None = None) -> int:
    """Create any reminders that are due. Returns how many were created."""
    now = now or utcnow()
    cfg = get_settings(db)
    tz = user_tz(db)
    local_now = now.astimezone(tz)
    today = local_now.date()
    made = 0

    if cfg.assignments:
        soon = now + timedelta(hours=cfg.assignment_hours_before)
        for a in db.scalars(select(Assignment).where(Assignment.completed.is_(False), Assignment.due_at.is_not(None),
                                                    Assignment.due_at > now, Assignment.due_at <= soon)):
            due = a.due_at.astimezone(tz)
            made += _add(db, "assignment_due", f"assignment_due:{a.id}:{a.due_at.isoformat()}",
                         f"{a.kind.capitalize()} due {_when(due, local_now)}: {a.title}", a.course_name, "school")

    # To-Do reminders the user set on a task ("remind me 30 min before"; date-only tasks remind at 9:00 that day)
    for t in db.scalars(select(Task).where(Task.status != TaskStatus.completed, Task.due_at.is_not(None),
                                          Task.remind_minutes.is_not(None))):
        base = t.due_at
        if t.due_has_time is False:
            base = datetime.combine(t.due_at.astimezone(tz).date(), time(9), tzinfo=tz).astimezone(now.tzinfo)
        at = base - timedelta(minutes=t.remind_minutes or 0)
        if at <= now < at + timedelta(hours=12):
            when = (f"due {_when(t.due_at.astimezone(tz), local_now)}" if t.due_has_time is not False
                    else "due today" if t.due_at.astimezone(tz).date() == today else "due soon")
            made += _add(db, "task_reminder", f"task_reminder:{t.id}:{at.isoformat()}", f"Reminder: {t.title}",
                         when[:1].upper() + when[1:], "tasks")

    if cfg.overdue_tasks:
        for t in db.scalars(select(Task).where(Task.status != TaskStatus.completed, Task.due_at.is_not(None),
                                              Task.due_at < now)):
            if t.due_has_time is False and t.due_at + timedelta(days=1) > now:
                continue  # due "today" with no time: not overdue until the day is over
            made += _add(db, "task_overdue", f"task_overdue:{t.id}:{t.due_at.isoformat()}",
                         f"Overdue: {t.title}", f"Was due {_when(t.due_at.astimezone(tz), local_now)}", "tasks")

    if cfg.events:
        window_end = now + timedelta(minutes=cfg.event_minutes_before)
        s, e = day_bounds(today, tz)
        for item in schedule_svc.get_schedule(db, s, e + timedelta(days=1), tz):
            if now < item.start_at <= window_end and not item.completed:
                start = item.start_at.astimezone(tz)
                made += _add(db, "event_soon", f"event_soon:{item.id}:{item.start_at.isoformat()}",
                             f"{'Class' if item.kind == 'class' else 'Starting'} at {start:%H:%M}: {item.title}",
                             item.location, "schedule")

    if cfg.habits and local_now.time() >= time.fromisoformat(cfg.habit_reminder_time):
        open_habits = []
        for h in db.scalars(select(Habit).where(Habit.active.is_(True), Habit.frequency == HabitFrequency.daily)):
            logs = habits_svc.logs_between(db, h.id, today, today)
            if not any(habits_svc.is_done(h, l) for l in logs):
                open_habits.append(h.name)
        if open_habits:
            made += _add(db, "habit", f"habit:{today.isoformat()}",
                         f"{len(open_habits)} habit{'s' if len(open_habits) > 1 else ''} left today",
                         "Still time for: " + ", ".join(open_habits[:5]), "habits")

    if cfg.daily_plan and not _briefing_replaces_daily_plan(db) and \
            local_now.time() >= time.fromisoformat(cfg.daily_plan_time):
        made += _add(db, "daily_plan", f"daily_plan:{today.isoformat()}", "Plan your day",
                     "Ask the assistant to plan today around your classes and tasks.", "assistant")
    return made


def _when(dt: datetime, local_now: datetime) -> str:
    if dt.date() == local_now.date():
        return f"today {dt:%H:%M}"
    if dt.date() == local_now.date() + timedelta(days=1):
        return f"tomorrow {dt:%H:%M}"
    if dt.date() == local_now.date() - timedelta(days=1):
        return f"yesterday {dt:%H:%M}"
    return f"{dt:%a %b %-d %H:%M}"


def prune(db: Session, keep_days: int = 30) -> None:
    """Delete read notifications older than keep_days (their dedupe keys go too, which is fine:
    the events they refer to are long past)."""
    cutoff = utcnow() - timedelta(days=keep_days)
    for n in db.scalars(select(Notification).where(Notification.read.is_(True), Notification.created_at < cutoff)):
        db.delete(n)
    db.commit()
