"""Database models (SQLAlchemy 2.0).

Portability rules so we can move from SQLite to PostgreSQL later:
- Enums are stored as plain strings (native_enum=False), not DB-specific enum types.
- Datetimes are timezone-aware and always stored in UTC.
- No SQLite-only column types or raw SQL.
"""

from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    LargeBinary,
    JSON,
    Boolean,
    Date,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db.types import UTCDateTime


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def str_enum(e: type[enum.Enum]) -> Enum:
    return Enum(e, native_enum=False, length=32, values_callable=lambda x: [m.value for m in x])


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


# ---------- Enums ----------

class Priority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class TaskStatus(str, enum.Enum):
    not_started = "not_started"
    in_progress = "in_progress"
    paused = "paused"
    completed = "completed"
    # "overdue" is computed (due_at < now and not completed), never stored,
    # so it can't get out of sync with the clock.


class HabitFrequency(str, enum.Enum):
    daily = "daily"
    weekly = "weekly"


class ActionStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    executed = "executed"
    rejected = "rejected"
    failed = "failed"


# ---------- Chat ----------

class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    model: Mapped[str | None] = mapped_column(String(100))
    # Who this conversation belongs to: None = the owner using the Mac app; otherwise a Telegram user.
    assistant_user_id: Mapped[int | None] = mapped_column(ForeignKey("assistant_users.id", ondelete="CASCADE"),
                                                          index=True)
    channel: Mapped[str | None] = mapped_column(String(20))  # app | telegram
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.id"
    )


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user | assistant | tool | system
    content: Mapped[str] = mapped_column(Text, default="")
    tool_calls: Mapped[list | None] = mapped_column(JSON)  # what the model asked to call
    tool_name: Mapped[str | None] = mapped_column(String(64))  # for role == "tool"
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class PendingAction(TimestampMixin, Base):
    """A write/destructive tool call the AI proposed, waiting for the user's OK.

    The model never executes writes directly: it creates one of these, the UI shows a
    confirm card, and only the confirm endpoint runs the tool and records the real result.
    """

    __tablename__ = "pending_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[int | None] = mapped_column(Integer)  # the user message whose turn proposed this
    tool_name: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict] = mapped_column(JSON)
    summary: Mapped[str] = mapped_column(String(500))  # human-readable "Add event ... at 10:00?"
    status: Mapped[ActionStatus] = mapped_column(str_enum(ActionStatus), default=ActionStatus.pending)
    result: Mapped[dict | None] = mapped_column(JSON)


class Memory(TimestampMixin, Base):
    """Facts the user explicitly allowed the assistant to remember. Reviewable/editable."""

    __tablename__ = "memories"
    id: Mapped[int] = mapped_column(primary_key=True)
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50), default="general")
    # Agent memory: preference | objective | project | research | knowledge | decision | agent_task | observation
    importance: Mapped[int | None] = mapped_column(Integer)          # 1..5 (None = 3)
    source: Mapped[str | None] = mapped_column(String(100))          # "user", "chat", "agent task 12" …
    use_count: Mapped[int | None] = mapped_column(Integer)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


# ---------- School ----------

class Course(TimestampMixin, Base):
    __tablename__ = "courses"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    professor: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    semester: Mapped[str | None] = mapped_column(String(50))
    color: Mapped[str | None] = mapped_column(String(16))
    # Weekly meeting pattern, e.g. [{"weekday": 0, "start": "09:00", "end": "10:15", "location": "B12"}]
    schedule: Mapped[list | None] = mapped_column(JSON)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set when this course is copied from / linked to Canvas (v2.1). canvas_snapshot = the values Canvas last
    # wrote, so edits made in proto_1 are kept until Canvas itself changes that field.
    canvas_course_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    canvas_snapshot: Mapped[dict | None] = mapped_column(JSON)
    credits: Mapped[float | None] = mapped_column(Float)          # for GPA (v3.0)

    assignments: Mapped[list[Assignment]] = relationship(back_populates="course", cascade="all, delete-orphan")
    notes: Mapped[list[Note]] = relationship(back_populates="course")


class Assignment(TimestampMixin, Base):
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), default="assignment")  # assignment | exam | quiz | project
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    priority: Mapped[Priority] = mapped_column(str_enum(Priority), default=Priority.medium)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    materials: Mapped[list | None] = mapped_column(JSON)  # links / file paths (uploads come later)
    canvas_assignment_id: Mapped[int | None] = mapped_column(BigInteger, index=True)  # copied from Canvas (v2.1)
    canvas_snapshot: Mapped[dict | None] = mapped_column(JSON)
    # Academic planning (v3.0): your own estimates override the automatic ones
    difficulty: Mapped[int | None] = mapped_column(Integer)          # 1 (easy) … 5 (hard)
    estimate_minutes: Mapped[int | None] = mapped_column(Integer)
    course: Mapped[Course] = relationship(back_populates="assignments")
    milestones: Mapped[list[Milestone]] = relationship(back_populates="assignment", cascade="all, delete-orphan",
                                                       order_by="Milestone.ordinal")

    @property
    def course_name(self) -> str | None:
        return self.course.name if self.course else None


class Note(TimestampMixin, Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text, default="")  # Markdown
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"), index=True)
    lecture: Mapped[str | None] = mapped_column(String(200))
    tags: Mapped[list | None] = mapped_column(JSON)
    course: Mapped[Course | None] = relationship(back_populates="notes")

    @property
    def course_name(self) -> str | None:
        return self.course.name if self.course else None


# ---------- Tasks & schedule ----------

class Task(TimestampMixin, Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    priority: Mapped[Priority] = mapped_column(str_enum(Priority), default=Priority.medium)
    category: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[TaskStatus] = mapped_column(str_enum(TaskStatus), default=TaskStatus.not_started, index=True)
    estimated_minutes: Mapped[int | None] = mapped_column(Integer)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"))
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Time tracking: timestamps are saved, so the timer is right after a restart (elapsed = now - timer_started_at).
    timer_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())   # set while the timer runs
    tracked_seconds: Mapped[int | None] = mapped_column(Integer)                # finished stretches of work
    first_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # To-Do List: project, tags, optional time, manual order, repeats, reminder
    project_id: Mapped[int | None] = mapped_column(ForeignKey("task_projects.id", ondelete="SET NULL"), index=True)
    tags: Mapped[list | None] = mapped_column(JSON)
    due_has_time: Mapped[bool | None] = mapped_column(Boolean)     # False: due on a day, no time (None = has time)
    position: Mapped[float | None] = mapped_column(Float)          # manual order within a list
    repeat: Mapped[str | None] = mapped_column(String(12))         # daily | weekdays | weekly | monthly | yearly
    repeat_every: Mapped[int | None] = mapped_column(Integer)      # every N days/weeks/… (default 1)
    remind_minutes: Mapped[int | None] = mapped_column(Integer)    # notify this many minutes before due (0 = at due)
    project: Mapped[TaskProject | None] = relationship(lazy="joined")
    subtasks: Mapped[list[TaskSubtask]] = relationship(cascade="all, delete-orphan", order_by="TaskSubtask.position",
                                                      lazy="selectin")


class TaskProject(TimestampMixin, Base):
    """A To-Do list / project (University, Personal…) with an icon and a palette colour name."""
    __tablename__ = "task_projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    icon: Mapped[str | None] = mapped_column(String(60))       # SF Symbol name
    color: Mapped[str | None] = mapped_column(String(20))      # palette name: blue, teal, green, amber, …
    position: Mapped[float | None] = mapped_column(Float)


class TaskSubtask(Base):
    __tablename__ = "task_subtasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class DeletedTask(Base):
    """A deleted task's full copy, kept for a day so Undo can bring it back."""
    __tablename__ = "deleted_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    deleted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)


class Event(TimestampMixin, Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime())
    category: Mapped[str | None] = mapped_column(String(50))  # class | study | workout | personal ...
    location: Mapped[str | None] = mapped_column(String(200))
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    completed: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------- Habits & goals ----------

class Habit(TimestampMixin, Base):
    __tablename__ = "habits"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(50))
    frequency: Mapped[HabitFrequency] = mapped_column(str_enum(HabitFrequency), default=HabitFrequency.daily)
    target_per_period: Mapped[int] = mapped_column(Integer, default=1)  # e.g. 3x per week
    target_value: Mapped[float | None] = mapped_column(Float)  # e.g. 120 (minutes) — optional
    unit: Mapped[str | None] = mapped_column(String(20))  # minutes, glasses, pages ...
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    logs: Mapped[list[HabitLog]] = relationship(back_populates="habit", cascade="all, delete-orphan")
    sessions: Mapped[list[HabitSession]] = relationship(back_populates="habit", cascade="all, delete-orphan")


class HabitLog(Base):
    __tablename__ = "habit_logs"
    # One row per habit per day: re-logging the same day updates instead of duplicating.
    __table_args__ = (UniqueConstraint("habit_id", "day", name="uq_habit_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    habit_id: Mapped[int] = mapped_column(ForeignKey("habits.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)  # user's local date
    value: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    habit: Mapped[Habit] = relationship(back_populates="logs")


class HabitSession(TimestampMixin, Base):
    """One timed session of work on a habit, with what was achieved. Separate from HabitLog (the daily check-off):
    a session never marks a habit done by itself. Timestamps are stored, so the timer is right after a restart
    (elapsed = tracked_seconds + now - timer_started_at). Status: running | paused | stopped (waiting to be
    recorded) | completed. A discarded session is deleted, so it never touches statistics."""
    __tablename__ = "habit_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    habit_id: Mapped[int] = mapped_column(ForeignKey("habits.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="running", index=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    timer_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())  # set while running
    tracked_seconds: Mapped[int] = mapped_column(Integer, default=0)          # finished stretches (pauses excluded)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)             # final, editable when recording
    progress: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(20))                       # the habit's unit at the time
    note: Mapped[str | None] = mapped_column(Text)
    habit: Mapped[Habit] = relationship(back_populates="sessions")


class FocusSession(Base):
    """One stretch of real work on a task, from its timer: written each time a running task timer stops (pause,
    complete, another task started…). The task's own tracked_seconds stays the running total; these rows add *when*
    the time happened, for daily focus history. Kept if the task is deleted (the title is copied); removed when its
    timer is reset (that time is declared not to count)."""
    __tablename__ = "focus_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), index=True)
    task_title: Mapped[str] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    ended_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    seconds: Mapped[int] = mapped_column(Integer)   # active time (always ended_at - started_at: pauses end a stretch)


class DailySnapshot(Base):
    """A finished day's numbers, frozen the day after (so later deletes or reopened tasks don't rewrite history).
    Written only from the day history tracking started; None means "not known" (never a made-up 0).
    Academic (course-linked) tasks are not counted: these feed the Dashboard."""
    __tablename__ = "daily_snapshots"
    day: Mapped[date] = mapped_column(Date, primary_key=True)              # the user's local date
    tasks_completed: Mapped[int] = mapped_column(Integer)
    tasks_created: Mapped[int] = mapped_column(Integer)
    tasks_due: Mapped[int] = mapped_column(Integer)                        # tasks that were due that day
    tasks_carried_over: Mapped[int] = mapped_column(Integer)               # due that day, still open at its end
    tasks_open_end: Mapped[int] = mapped_column(Integer)                   # open at the end of the day
    task_focus_seconds: Mapped[int | None] = mapped_column(Integer)
    habit_focus_seconds: Mapped[int | None] = mapped_column(Integer)
    habits_done: Mapped[int] = mapped_column(Integer)                      # daily habits done that day
    habits_total: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Goal(TimestampMixin, Base):
    __tablename__ = "goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    target_date: Mapped[date | None] = mapped_column(Date)
    progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0..1
    completed: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------- Notifications ----------

class Notification(Base):
    __tablename__ = "notifications"
    # dedupe_key stops the reminder scanner creating the same reminder twice.
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_notification_dedupe"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # assignment_due | task_overdue | event_soon | habit | daily_plan
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))  # in-app route
    dedupe_key: Mapped[str] = mapped_column(String(200))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


# ---------- Settings & Notion ----------

class Setting(Base):
    """Non-secret key/value settings (model, temperature, timezone...). Secrets live in Keychain/env."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)


class NotionMapping(TimestampMixin, Base):
    """Which Notion database holds which kind of local data, and how fields map to its properties."""

    __tablename__ = "notion_mappings"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(32), unique=True)  # tasks | notes | courses | assignments | goals | habits
    # Notion API 2025-09-03+ calls a database's table a "data source". The column keeps its original name.
    data_source_id: Mapped[str] = mapped_column("database_id", String(64))
    data_source_name: Mapped[str | None] = mapped_column(String(300))
    # {"title": "Name", "due_at": "Due", "status": "Status", ...} — local field -> Notion property name
    property_map: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class SyncRecord(Base):
    """Links one local row to one Notion page. This is what prevents duplicate Notion entries."""

    __tablename__ = "sync_records"
    __table_args__ = (
        UniqueConstraint("entity", "local_id", name="uq_sync_local"),
        UniqueConstraint("notion_page_id", name="uq_sync_notion"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(32))
    local_id: Mapped[int] = mapped_column(Integer)
    notion_page_id: Mapped[str] = mapped_column(String(64))
    local_hash: Mapped[str | None] = mapped_column(String(64))  # content hash at last sync -> detect local edits
    notion_edited_at: Mapped[datetime | None] = mapped_column(UTCDateTime())  # detect remote edits
    last_synced_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


# ---------- Google Calendar (local copy; Google is the source of truth) ----------

class GoogleCalendar(Base):
    """A calendar from the user's Google calendar list. `selected` = shown/used by proto_1."""

    __tablename__ = "google_calendars"
    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    summary: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    time_zone: Mapped[str | None] = mapped_column(String(64))
    color: Mapped[str | None] = mapped_column(String(16))
    primary: Mapped[bool] = mapped_column(Boolean, default=False)
    access_role: Mapped[str] = mapped_column(String(20), default="reader")  # owner | writer | reader | freeBusyReader
    selected: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_token: Mapped[str | None] = mapped_column(Text)  # Google's incremental sync token
    synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    @property
    def writable(self) -> bool:
        return self.access_role in ("owner", "writer")


class GoogleEvent(Base):
    """One event occurrence (repeating events are stored per occurrence, like Google's singleEvents view)."""

    __tablename__ = "google_events"
    __table_args__ = (UniqueConstraint("calendar_id", "event_id", name="uq_google_event"),)
    id: Mapped[int] = mapped_column(primary_key=True)  # short local reference used by the UI and the assistant
    calendar_id: Mapped[str] = mapped_column(ForeignKey("google_calendars.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[str] = mapped_column(String(1024))
    recurring_event_id: Mapped[str | None] = mapped_column(String(1024))  # the series this occurrence belongs to
    status: Mapped[str] = mapped_column(String(20), default="confirmed")
    summary: Mapped[str] = mapped_column(String(1000), default="")
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(1000))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    start_date: Mapped[str | None] = mapped_column(String(10))  # all-day events: YYYY-MM-DD
    end_date: Mapped[str | None] = mapped_column(String(10))    # exclusive, like Google
    time_zone: Mapped[str | None] = mapped_column(String(64))
    attendees: Mapped[list | None] = mapped_column(JSON)
    organizer: Mapped[str | None] = mapped_column(String(320))
    transparent: Mapped[bool] = mapped_column(Boolean, default=False)  # "show as free"
    html_link: Mapped[str | None] = mapped_column(String(1000))
    etag: Mapped[str | None] = mapped_column(String(100))
    updated: Mapped[datetime | None] = mapped_column(UTCDateTime())


# ---------- v2: Telegram users and access control ----------

class AssistantUser(TimestampMixin, Base):
    """A Telegram user who has contacted the assistant.

    `role` holds read_only | pending | blocked. Super User is never stored here: it's computed by comparing the
    verified Telegram id with the owner id configured in the Mac app, so it can't be granted or removed by
    user management.
    """

    __tablename__ = "assistant_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)  # numeric, verified by Telegram
    username: Mapped[str | None] = mapped_column(String(100))      # display only, never trusted
    display_name: Mapped[str | None] = mapped_column(String(200))  # display only, never trusted
    role: Mapped[str] = mapped_column(String(20), default="pending")
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    note: Mapped[str | None] = mapped_column(String(300))
    permissions: Mapped[list[UserPermission]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserPermission(Base):
    """One information category a read-only user may access (deny by default: no row = no access)."""

    __tablename__ = "user_permissions"
    __table_args__ = (UniqueConstraint("user_id", "category", name="uq_user_category"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("assistant_users.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    granted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    user: Mapped[AssistantUser] = relationship(back_populates="permissions")


class UserApprovalRequest(Base):
    __tablename__ = "user_approval_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("assistant_users.id", ondelete="CASCADE"), index=True)
    first_message: Mapped[str | None] = mapped_column(String(300))  # what they wrote first, to help you decide
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class UserAccessLog(Base):
    """Every authorization decision (tool calls, commands, admin actions). No message content."""

    __tablename__ = "user_access_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)  # None = owner in the Mac app
    operation: Mapped[str] = mapped_column(String(100))   # e.g. tool:create_calendar_event, command:/approve
    permission: Mapped[str | None] = mapped_column(String(30))
    category: Mapped[str | None] = mapped_column(String(40))
    allowed: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)


class TelegramGroupMessage(Base):
    """Text messages from allowed groups where recording is on, kept 30 days for summaries."""

    __tablename__ = "telegram_group_messages"
    __table_args__ = (UniqueConstraint("chat_id", "message_id", name="uq_group_message"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    message_id: Mapped[int] = mapped_column(BigInteger)
    from_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    from_name: Mapped[str | None] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)


class ApprovedProgram(Base):
    """A program the owner allowed the assistant to start (fixed path and arguments; no shell)."""

    __tablename__ = "approved_programs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)
    path: Mapped[str] = mapped_column(String(1000))
    args: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


# ---------- Canvas LMS (read-only local copy; Canvas is the source of truth) ----------
# Separate from the hand-entered `courses` / `assignments` tables above, which are never touched by Canvas sync.
# Primary keys are Canvas's own ids, so re-syncing updates rows instead of duplicating them.

class CanvasCourse(Base):
    __tablename__ = "canvas_courses"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # Canvas course id
    name: Mapped[str] = mapped_column(String(500))
    course_code: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)          # public description (plain text)
    term: Mapped[str | None] = mapped_column(String(200))
    start_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    end_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    workflow_state: Mapped[str | None] = mapped_column(String(30))  # available | completed | ...
    time_zone: Mapped[str | None] = mapped_column(String(64))       # the course's IANA zone, when Canvas gives one
    teachers: Mapped[list | None] = mapped_column(JSON)             # [{"name": ...}] (names only)
    html_url: Mapped[str | None] = mapped_column(String(1000))
    current_score: Mapped[float | None] = mapped_column(Float)      # from the student's enrollment, if shown
    current_grade: Mapped[str | None] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(Boolean, default=True)     # False = no longer in Canvas's active list (archived)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    synced_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    assignments: Mapped[list[CanvasAssignment]] = relationship(back_populates="course", cascade="all, delete-orphan")


class CanvasAssignment(Base):
    __tablename__ = "canvas_assignments"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # Canvas assignment id
    course_id: Mapped[int] = mapped_column(ForeignKey("canvas_courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(1000))
    description_html: Mapped[str | None] = mapped_column(Text)     # original, for verification
    description_text: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), default="assignment")  # assignment | quiz | exam | project | discussion
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    unlock_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    lock_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    points_possible: Mapped[float | None] = mapped_column(Float)
    submission_types: Mapped[list | None] = mapped_column(JSON)
    html_url: Mapped[str | None] = mapped_column(String(1000))
    published: Mapped[bool] = mapped_column(Boolean, default=True)
    # The student's submission, as Canvas reports it (None = Canvas didn't say)
    workflow_state: Mapped[str | None] = mapped_column(String(30))  # unsubmitted | submitted | pending_review | graded
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    score: Mapped[float | None] = mapped_column(Float)
    grade: Mapped[str | None] = mapped_column(String(50))
    late: Mapped[bool | None] = mapped_column(Boolean)
    missing: Mapped[bool | None] = mapped_column(Boolean)
    excused: Mapped[bool | None] = mapped_column(Boolean)
    # Deadline change tracking
    previous_due_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    due_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    canvas_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    rubric: Mapped[list | None] = mapped_column(JSON)              # [{"criterion", "points", "ratings"}] (v3.0)
    removed: Mapped[bool] = mapped_column(Boolean, default=False)   # gone from Canvas (kept, hidden)
    synced_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    course: Mapped[CanvasCourse] = relationship(back_populates="assignments")


class CanvasCalendarEvent(Base):
    __tablename__ = "canvas_calendar_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # Canvas event id
    context_code: Mapped[str] = mapped_column(String(50))           # course_123 | user_456 | group_...
    course_id: Mapped[int | None] = mapped_column(ForeignKey("canvas_courses.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(1000), default="")
    description_text: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(20), default="event")  # exam | quiz | class | event (from the title)
    start_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    end_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    all_day_date: Mapped[str | None] = mapped_column(String(10))
    series_uuid: Mapped[str | None] = mapped_column(String(64))     # repeating series in Canvas (e.g. class meetings)
    html_url: Mapped[str | None] = mapped_column(String(1000))
    removed: Mapped[bool] = mapped_column(Boolean, default=False)
    synced_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class CanvasSyllabus(Base):
    __tablename__ = "canvas_syllabuses"
    course_id: Mapped[int] = mapped_column(ForeignKey("canvas_courses.id", ondelete="CASCADE"), primary_key=True,
                                           autoincrement=False)
    source: Mapped[str] = mapped_column(String(20), default="none")  # syllabus_body | file | none
    html: Mapped[str | None] = mapped_column(Text)                   # original content, kept for verification
    text: Mapped[str | None] = mapped_column(Text)
    file_name: Mapped[str | None] = mapped_column(String(500))
    file_url: Mapped[str | None] = mapped_column(String(1000))
    file_content_type: Mapped[str | None] = mapped_column(String(100))
    extracted: Mapped[dict | None] = mapped_column(JSON)             # structured facts found in the text
    content_hash: Mapped[str | None] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class CanvasSyncRun(Base):
    __tablename__ = "canvas_sync_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))                    # full | incremental | syllabus
    trigger: Mapped[str] = mapped_column(String(20), default="auto") # auto | manual | telegram
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ok | partial | error
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    courses: Mapped[int] = mapped_column(Integer, default=0)
    assignments: Mapped[int] = mapped_column(Integer, default=0)
    events: Mapped[int] = mapped_column(Integer, default=0)
    syllabuses: Mapped[int] = mapped_column(Integer, default=0)
    changes: Mapped[dict | None] = mapped_column(JSON)               # {"new_assignments": n, "deadline_changes": [...]}
    requests: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(500))


# ---------- Academic Intelligence (v3.0) ----------
# Courses and assignments are the School rows above (hand-made or copied from Canvas): one identity everywhere.

class Milestone(TimestampMixin, Base):
    """A step of an assignment (from its instructions, or added by you)."""
    __tablename__ = "academic_milestones"
    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str | None] = mapped_column(Text)
    minutes: Mapped[int] = mapped_column(Integer, default=30)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    depends_on: Mapped[list | None] = mapped_column(JSON)          # ordinals of earlier steps
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    source: Mapped[str] = mapped_column(String(20), default="ai")   # ai | template | manual
    assignment: Mapped[Assignment] = relationship(back_populates="milestones")


class StudySession(TimestampMixin, Base):
    """Planned or logged study time. Planned sessions become calendar events only after you confirm."""
    __tablename__ = "academic_study_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("assignments.id", ondelete="SET NULL"), index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | scheduled | done | missed | skipped
    plan_id: Mapped[str | None] = mapped_column(String(40), index=True)  # sessions proposed together
    event_id: Mapped[int | None] = mapped_column(Integer)               # local event, once scheduled
    google_event_id: Mapped[str | None] = mapped_column(String(1024))   # Google event, once scheduled
    minutes_done: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(500))             # why this was planned (priority explanation)


class AcademicDocument(TimestampMixin, Base):
    __tablename__ = "academic_documents"
    __table_args__ = (UniqueConstraint("sha256", name="uq_document_content"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(30), default="notes")  # lecture_notes | textbook | slides | homework |
    #                                         study_guide | exam_review | paper | notes | syllabus | transcript | other
    mime: Mapped[str | None] = mapped_column(String(120))
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | telegram | canvas | lecture
    semester: Mapped[str | None] = mapped_column(String(50))
    topics: Mapped[list | None] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=1)
    replaces_id: Mapped[int | None] = mapped_column(Integer)          # earlier version of the same file
    sha256: Mapped[str] = mapped_column(String(64))
    path: Mapped[str | None] = mapped_column(String(1000))            # stored copy in the data folder
    pages: Mapped[int | None] = mapped_column(Integer)
    chars: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | indexed | failed
    error: Mapped[str | None] = mapped_column(String(500))
    ocr: Mapped[bool] = mapped_column(Boolean, default=False)
    lecture_id: Mapped[int | None] = mapped_column(Integer)
    chunks: Mapped[list[DocumentChunk]] = relationship(back_populates="document", cascade="all, delete-orphan")


class DocumentChunk(Base):
    __tablename__ = "academic_document_chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("academic_documents.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)                 # page / slide / sheet number
    section: Mapped[str | None] = mapped_column(String(300))
    start_s: Mapped[float | None] = mapped_column(Float)              # transcripts: seconds into the recording
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embed_model: Mapped[str | None] = mapped_column(String(100))
    document: Mapped[AcademicDocument] = relationship(back_populates="chunks")


class Flashcard(TimestampMixin, Base):
    __tablename__ = "academic_flashcards"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"), index=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("academic_documents.id", ondelete="SET NULL"))
    deck: Mapped[str] = mapped_column(String(200), default="General")
    kind: Mapped[str] = mapped_column(String(20), default="qa")       # qa | definition | formula | mcq | compare
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    choices: Mapped[list | None] = mapped_column(JSON)
    source_ref: Mapped[str | None] = mapped_column(String(500))       # "Lecture 3.pdf, p. 4"
    # SM-2 state
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[float] = mapped_column(Float, default=0)
    repetitions: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)
    last_reviewed: Mapped[datetime | None] = mapped_column(UTCDateTime())
    correct: Mapped[int] = mapped_column(Integer, default=0)
    incorrect: Mapped[int] = mapped_column(Integer, default=0)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False)


class FlashcardReview(Base):
    __tablename__ = "academic_flashcard_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("academic_flashcards.id", ondelete="CASCADE"), index=True)
    grade: Mapped[int] = mapped_column(Integer)                       # 0..5 (SM-2)
    interval_after: Mapped[float] = mapped_column(Float)
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)


class Quiz(TimestampMixin, Base):
    __tablename__ = "academic_quizzes"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    questions: Mapped[list] = mapped_column(JSON)                     # [{q, type, choices?, answer, explanation, source}]
    sources: Mapped[list | None] = mapped_column(JSON)


class QuizAttempt(Base):
    __tablename__ = "academic_quiz_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("academic_quizzes.id", ondelete="CASCADE"), index=True)
    answers: Mapped[list] = mapped_column(JSON)
    results: Mapped[list] = mapped_column(JSON)                       # [{correct, feedback}]
    score: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class GradeCategory(TimestampMixin, Base):
    __tablename__ = "academic_grade_categories"
    __table_args__ = (UniqueConstraint("course_id", "name", name="uq_grade_category"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    weight: Mapped[float] = mapped_column(Float)                      # percent of the course grade
    drop_lowest: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(20), default="manual") # syllabus | manual
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)   # syllabus extraction you checked
    match: Mapped[list | None] = mapped_column(JSON)                  # words that put an assignment in this category


class GradeEntry(TimestampMixin, Base):
    __tablename__ = "academic_grades"
    __table_args__ = (UniqueConstraint("canvas_assignment_id", name="uq_grade_canvas"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("academic_grade_categories.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(300))
    points_earned: Mapped[float | None] = mapped_column(Float)       # None = not graded yet (planned / what-if)
    points_possible: Mapped[float] = mapped_column(Float)
    graded_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    source: Mapped[str] = mapped_column(String(20), default="manual") # canvas | manual
    canvas_assignment_id: Mapped[int | None] = mapped_column(BigInteger)
    excused: Mapped[bool] = mapped_column(Boolean, default=False)


class PastTerm(Base):
    """Earlier semesters for cumulative GPA (entered by you)."""
    __tablename__ = "academic_past_terms"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    credits: Mapped[float] = mapped_column(Float)
    gpa: Mapped[float] = mapped_column(Float)
    official: Mapped[bool] = mapped_column(Boolean, default=True)


class SyllabusFact(TimestampMixin, Base):
    __tablename__ = "academic_syllabus_facts"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)    # grading | exam_date | late_policy | …
    label: Mapped[str | None] = mapped_column(String(200))            # e.g. "Midterm", "Homework"
    value: Mapped[str] = mapped_column(Text)
    number: Mapped[float | None] = mapped_column(Float)               # e.g. a percentage
    date: Mapped[str | None] = mapped_column(String(10))              # YYYY-MM-DD when a date was resolved
    source: Mapped[str] = mapped_column(String(300))                  # "Canvas syllabus page" / file name
    section: Mapped[str | None] = mapped_column(String(300))          # heading or page where it was found
    excerpt: Mapped[str | None] = mapped_column(Text)                 # the original words
    confidence: Mapped[str] = mapped_column(String(10), default="medium")  # high | medium | low
    method: Mapped[str] = mapped_column(String(20), default="pattern")     # pattern | ai | manual
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    superseded: Mapped[bool] = mapped_column(Boolean, default=False)


class Lecture(TimestampMixin, Base):
    __tablename__ = "academic_lectures"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    recorded_on: Mapped[date | None] = mapped_column(Date)
    audio_path: Mapped[str] = mapped_column(String(1000))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    duration_s: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | transcribing | summarizing | done | failed
    progress: Mapped[float] = mapped_column(Float, default=0)
    done_until_s: Mapped[float] = mapped_column(Float, default=0)     # resume point
    error: Mapped[str | None] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)
    document_id: Mapped[int | None] = mapped_column(Integer)          # the transcript as a searchable document
    segments: Mapped[list[TranscriptSegment]] = relationship(back_populates="lecture", cascade="all, delete-orphan",
                                                              order_by="TranscriptSegment.start_s")


class TranscriptSegment(Base):
    __tablename__ = "academic_transcript_segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    lecture_id: Mapped[int] = mapped_column(ForeignKey("academic_lectures.id", ondelete="CASCADE"), index=True)
    start_s: Mapped[float] = mapped_column(Float)
    end_s: Mapped[float] = mapped_column(Float)
    speaker: Mapped[str | None] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text)
    corrected: Mapped[bool] = mapped_column(Boolean, default=False)
    lecture: Mapped[Lecture] = relationship(back_populates="segments")


class AcademicJob(TimestampMixin, Base):
    """Long work in the background (indexing, transcription) with progress; resumed after a restart."""
    __tablename__ = "academic_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))                     # index_document | transcribe | embed
    ref_id: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued | running | done | failed
    progress: Mapped[float] = mapped_column(Float, default=0)
    message: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(Integer, default=0)


# ---------- Autonomous agent ----------
# Everything the agent does is a row: tasks, each step it took, the journal, its notes (with revisions), reports,
# sources it read, discoveries, approvals and schedules. Timestamps are real execution times.

class AgentTask(TimestampMixin, Base):
    __tablename__ = "agent_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    objective: Mapped[str] = mapped_column(Text)
    # quick (a few tool calls) | research (long, multi-step, report) | discovery (autonomous) | scheduled | analysis
    kind: Mapped[str] = mapped_column(String(20), default="quick", index=True)
    # queued | running | paused | waiting_approval | completed | failed | canceled
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    origin: Mapped[str] = mapped_column(String(30), default="user")   # user | chat | schedule | discovery | retry
    project: Mapped[str | None] = mapped_column(String(100), index=True)  # optional grouping (project / objective)
    plan: Mapped[list | None] = mapped_column(JSON)                   # [{"step": str, "done": bool}]
    current_action: Mapped[str | None] = mapped_column(String(300))
    state: Mapped[dict | None] = mapped_column(JSON)                  # checkpoint: messages, working pages, counters
    limits: Mapped[dict | None] = mapped_column(JSON)                 # pages, tool_calls, minutes (snapshot)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    pages_read: Mapped[int] = mapped_column(Integer, default=0)
    seconds_used: Mapped[float] = mapped_column(Float, default=0)
    model: Mapped[str | None] = mapped_column(String(100))
    result: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_activity_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    retry_of: Mapped[int | None] = mapped_column(Integer)
    schedule_id: Mapped[int | None] = mapped_column(Integer)
    steps: Mapped[list[AgentStep]] = relationship(back_populates="task", cascade="all, delete-orphan",
                                                  order_by="AgentStep.id")


class AgentStep(Base):
    """One tool call (or model decision) inside a task, with its real result."""
    __tablename__ = "agent_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("agent_tasks.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict | None] = mapped_column(JSON)
    purpose: Mapped[str | None] = mapped_column(String(500))
    # ok | error | denied | waiting_approval | rejected | limit
    status: Mapped[str] = mapped_column(String(20))
    output: Mapped[str | None] = mapped_column(Text)                  # trimmed result (what the model saw)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    task: Mapped[AgentTask] = relationship(back_populates="steps")


class AgentJournal(Base):
    """The journal: one row per meaningful action (not per token or per internal thought)."""
    __tablename__ = "agent_journal"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)
    category: Mapped[str] = mapped_column(String(30), index=True)    # research, files, planning, analysis, …
    task_id: Mapped[int | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="SET NULL"), index=True)
    task_title: Mapped[str | None] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(500))
    purpose: Mapped[str | None] = mapped_column(String(500))
    outcome: Mapped[str | None] = mapped_column(Text)
    sources: Mapped[list | None] = mapped_column(JSON)               # [{"title", "url"|"path"}]
    status: Mapped[str] = mapped_column(String(20), index=True)      # completed | in_progress | failed | canceled | awaiting_approval | attempted
    details: Mapped[str | None] = mapped_column(Text)
    project: Mapped[str | None] = mapped_column(String(100))


class AgentNote(TimestampMixin, Base):
    __tablename__ = "agent_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    topic: Mapped[str | None] = mapped_column(String(100), index=True)
    category: Mapped[str | None] = mapped_column(String(50), index=True)
    objective: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    findings: Mapped[str | None] = mapped_column(Text)                # Markdown; appended, never silently replaced
    sources: Mapped[list | None] = mapped_column(JSON)                # [{"title", "url", "accessed"}]
    related_topics: Mapped[list | None] = mapped_column(JSON)
    linked_note_ids: Mapped[list | None] = mapped_column(JSON)
    conclusions: Mapped[str | None] = mapped_column(Text)
    follow_ups: Mapped[list | None] = mapped_column(JSON)
    project: Mapped[str | None] = mapped_column(String(100))
    task_id: Mapped[int | None] = mapped_column(Integer)
    revisions: Mapped[list[AgentNoteRevision]] = relationship(back_populates="note", cascade="all, delete-orphan",
                                                              order_by="AgentNoteRevision.id")


class AgentNoteRevision(Base):
    """The note as it was before each change (history is never lost)."""
    __tablename__ = "agent_note_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    note_id: Mapped[int] = mapped_column(ForeignKey("agent_notes.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    by: Mapped[str] = mapped_column(String(30))                       # agent | user
    snapshot: Mapped[dict] = mapped_column(JSON)
    note: Mapped[AgentNote] = relationship(back_populates="revisions")


class AgentReport(TimestampMixin, Base):
    __tablename__ = "agent_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="SET NULL"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="task")    # task | discovery_digest | weekly | review
    title: Mapped[str] = mapped_column(String(200))
    objective: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[list | None] = mapped_column(JSON)
    actions: Mapped[list | None] = mapped_column(JSON)                # from the real steps, not from the model
    sources: Mapped[list | None] = mapped_column(JSON)
    findings: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    errors: Mapped[list | None] = mapped_column(JSON)
    next_steps: Mapped[list | None] = mapped_column(JSON)
    project: Mapped[str | None] = mapped_column(String(100))


class AgentSource(Base):
    """A page or file the agent actually read (fetched successfully), with when."""
    __tablename__ = "agent_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(2000))
    title: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(20), default="web")     # web | pdf | paper | video | file
    accessed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    excerpt: Mapped[str | None] = mapped_column(Text)


class Discovery(TimestampMixin, Base):
    __tablename__ = "agent_discoveries"
    id: Mapped[int] = mapped_column(primary_key=True)
    topic: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    why: Mapped[str | None] = mapped_column(Text)
    sources: Mapped[list | None] = mapped_column(JSON)
    related_topics: Mapped[list | None] = mapped_column(JSON)
    interest: Mapped[str | None] = mapped_column(String(100))
    score: Mapped[int] = mapped_column(Integer, default=0)            # 1..10 quality/relevance
    saved: Mapped[bool] = mapped_column(Boolean, default=False)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    reported: Mapped[bool] = mapped_column(Boolean, default=False)    # included in a digest already
    task_id: Mapped[int | None] = mapped_column(Integer)
    deeper_task_id: Mapped[int | None] = mapped_column(Integer)


class AgentApproval(TimestampMixin, Base):
    """A sensitive action the agent wants to take, waiting for the user. The task pauses until it's decided."""
    __tablename__ = "agent_approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="CASCADE"), index=True)
    step_id: Mapped[int | None] = mapped_column(Integer)
    tool: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict] = mapped_column(JSON)
    category: Mapped[str] = mapped_column(String(30))
    summary: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | approved | rejected | expired
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    decided_via: Mapped[str | None] = mapped_column(String(20))      # app | telegram
    result: Mapped[str | None] = mapped_column(Text)


class AgentSchedule(TimestampMixin, Base):
    __tablename__ = "agent_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    # discovery | discovery_digest | weekly_report | deadline_check | habit_analysis | day_review | monitor | custom
    kind: Mapped[str] = mapped_column(String(30))
    objective: Mapped[str | None] = mapped_column(Text)               # for monitor / custom
    every_minutes: Mapped[int | None] = mapped_column(Integer)        # interval schedules
    at_time: Mapped[str | None] = mapped_column(String(5))            # "HH:MM" daily schedules
    weekday: Mapped[int | None] = mapped_column(Integer)              # 0=Mon … 6=Sun (weekly)
    respect_quiet: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_status: Mapped[str | None] = mapped_column(String(300))


# ---------- Video library (watch later) ----------

class VideoCategory(TimestampMixin, Base):
    """Two levels: a topic (parent_id None) and its subtopics. Created from the starting list, by the AI when nothing
    fits, or by the user."""
    __tablename__ = "video_categories"
    __table_args__ = (UniqueConstraint("parent_id", "name", name="uq_video_category"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("video_categories.id", ondelete="CASCADE"), index=True)
    created_by: Mapped[str] = mapped_column(String(10), default="ai")  # seed | ai | user


class SavedVideo(TimestampMixin, Base):
    __tablename__ = "saved_videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(2000))                     # exactly as the user gave it
    platform: Mapped[str] = mapped_column(String(20), default="youtube")
    video_key: Mapped[str] = mapped_column(String(64), unique=True)    # e.g. youtube:dQw4w9WgXcQ (no duplicates)
    title: Mapped[str] = mapped_column(String(500))
    channel: Mapped[str | None] = mapped_column(String(300))
    channel_url: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str | None] = mapped_column(Text)
    thumbnail_url: Mapped[str | None] = mapped_column(String(1000))
    thumbnail_file: Mapped[str | None] = mapped_column(String(300))   # local copy (file name in data/videos)
    metadata_status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | unavailable | private
    category_id: Mapped[int | None] = mapped_column(ForeignKey("video_categories.id", ondelete="SET NULL"), index=True)
    classified_by: Mapped[str | None] = mapped_column(String(10))     # ai | fallback | user
    watched: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    watched_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    added_via: Mapped[str] = mapped_column(String(20), default="app")  # app | chat | telegram
