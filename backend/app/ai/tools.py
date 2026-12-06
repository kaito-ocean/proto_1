"""Tools the assistant can call.

Two kinds:
- read:  runs immediately; the result goes back to the model (look things up).
- write: NEVER runs when the model calls it. It becomes a PendingAction that the user must confirm
         in the app. Only POST /actions/{id}/confirm executes it, and the real result is recorded.

So the model cannot change data on its own, and cannot truthfully claim it did.
Arguments are validated with Pydantic; datetimes without a timezone are read as the user's local time.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, Course, Event, Habit, Memory, Note, Priority, Task, TaskStatus, utcnow
from app.schemas.habits import HabitLogIn
from app.schemas.schedule import EventCreate
from app.schemas.school import AssignmentCreate, AssignmentUpdate, CourseCreate, CourseUpdate, NoteCreate
from app.schemas.tasks import TaskCreate, TaskUpdate
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import school as school_svc
from app.services import tasks as tasks_svc
from app.services.common import Invalid, NotFound, day_bounds, local_today
from app.services.dashboard import today_summary
from app.integrations.google_calendar.auth import GoogleAuthError
from app.integrations.google_calendar.client import GoogleApiError
from app.integrations.google_calendar.event_service import NeedsScope
from app.security.rbac import Category, Perm, Principal, authorize, log_access, refresh, resolve
from app.services.notion.client import NotionClient, NotionError
from app.services.notion.convert import blocks_to_markdown, markdown_to_blocks, rich, title_of
from app.services.notion.mapping import schema_properties


class ToolError(Exception):
    """Shown to the model so it can correct itself (bad id, missing data…)."""


@dataclass
class ToolContext:
    db: Session
    tz: ZoneInfo
    notion: NotionClient | None = None
    gcal: Any = None   # GoogleCalendarClient (None in contexts without Google)
    gsync: Any = None  # CalendarSync
    principal: Principal = field(default_factory=Principal.local_owner)  # who is asking (verified by the backend)

    @property
    def today(self) -> date:
        return local_today(self.tz)

    def fmt(self, dt: datetime | None, with_date: bool = True) -> str | None:
        if dt is None:
            return None
        local = dt.astimezone(self.tz)
        return local.strftime("%a %b %-d %H:%M" if with_date else "%H:%M")


class ToolArgs(BaseModel):
    """Base for tool arguments: forbids unknown fields and localises naive datetimes."""
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _localise(self, info: ValidationInfo):
        tz = (info.context or {}).get("tz")
        for name, value in self:
            if isinstance(value, datetime) and value.tzinfo is None and tz is not None:
                object.__setattr__(self, name, value.replace(tzinfo=tz))
        return self


def _ui(ctx: ToolContext) -> bool:
    """Interactive cards (OpenUI): the Mac app and the owner's private Telegram chat (text plus a picture)."""
    from app.services.openui.library import enabled_for
    return enabled_for(ctx.principal)


@dataclass
class Tool:
    name: str
    description: str
    args: type[ToolArgs]
    kind: Literal["read", "write"]
    run: Callable[[ToolContext, Any], Awaitable[dict]]
    describe: Callable[[ToolContext, Any], str] | None = None  # write tools: confirmation text
    destructive: bool = False
    needs_notion: bool = False
    needs_google: bool = False          # only offered when Google Calendar is connected
    needs_canvas: bool = False          # only offered when Canvas data has been synced
    hide_when_google: bool = False      # replaced by a calendar tool when Google is connected
    auto_execute: Callable[[ToolContext], bool] | None = None  # write tool that may skip confirmation

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": _compact_schema(self.args)}}


_SCHEMA_NOISE = {"title", "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
                 "format", "minItems", "maxItems", "pattern"}


def _compact_schema(model: type[BaseModel]) -> dict:
    """Pydantic JSON schema, simplified for small models: refs inlined, titles and nulls removed."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node, is_properties: bool = False):
        if isinstance(node, dict):
            if is_properties:  # keys here are argument names (one may be called "title") — keep them all
                return {k: walk(v) for k, v in node.items()}
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            if "anyOf" in node:
                options = [o for o in node["anyOf"] if o.get("type") != "null"]
                extra = {k: v for k, v in node.items() if k not in ("anyOf", "title", "default")}
                return {**walk(options[0]), **extra}
            # Limits and formats stay enforced by pydantic; the model doesn't need them (fewer tokens = faster).
            return {k: walk(v, is_properties=(k == "properties")) for k, v in node.items()
                    if k not in _SCHEMA_NOISE and not (k == "default" and v in (None, [], {}, ""))}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    out = walk(raw)
    out.pop("additionalProperties", None)
    return out


_STOP = {"the", "and", "for", "about", "with", "task", "tasks", "note", "notes", "my", "a", "an", "to", "of", "in", "on"}


def _fuzzy(items: list, text_of, query: str, limit: int) -> list:
    """Word-based matching that tolerates word forms: 'emailing professor' finds 'Email professor'.
    Each query word (minus filler words) matches if its first 5 letters appear in the item's text."""
    words = [w for w in "".join(ch.lower() if ch.isalnum() else " " for ch in query).split()
             if w not in _STOP and len(w) >= 3]
    if not words:
        return items[:limit]
    scored = []
    for it in items:
        text = text_of(it).lower()
        score = sum(1 for w in words if w[:5] in text)
        if score:
            scored.append((score, it))
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored[:limit]]


def _get(ctx: ToolContext, model, obj_id: int, label: str):
    obj = ctx.db.get(model, obj_id)
    if obj is None:
        raise ToolError(f"No {label} with id {obj_id}. Look it up first.")
    return obj


def _task_row(ctx: ToolContext, t: Task) -> dict:
    due = (t.due_at.astimezone(ctx.tz).strftime("%a %b %-d") if t.due_at and t.due_has_time is False
           else ctx.fmt(t.due_at))
    return {"id": t.id, "title": t.title, "due": due, "priority": t.priority.value,
            "status": t.status.value, "overdue": tasks_svc.overdue(t),
            **({"estimated_minutes": t.estimated_minutes} if t.estimated_minutes else {}),
            **({"minutes_worked": round(((t.tracked_seconds or 0) + (int((utcnow() - t.timer_started_at)
                .total_seconds()) if t.timer_started_at else 0)) / 60)} if (t.tracked_seconds or t.timer_started_at) else {}),
            **({"project": t.project.name} if t.project else {}),
            **({"tags": t.tags} if t.tags else {}),
            **({"repeats": t.repeat} if t.repeat else {}),
            **({"subtasks": [{"id": x.id, "title": x.title, "done": x.done} for x in t.subtasks],
                "subtasks_done": f"{sum(1 for x in t.subtasks if x.done)} of {len(t.subtasks)}"} if t.subtasks else {})}


def _project_id(ctx: ToolContext, name: str | None, create: bool = True) -> int | None:
    """A project by name (case-insensitive); a new one is made when asked for by a name that doesn't exist."""
    if not name or not name.strip():
        return None
    pid = tasks_svc.project_for_category(ctx.db, name)
    if pid is None and create:
        pid = tasks_svc.create_project(ctx.db, name.strip()[:80]).id
    return pid


# ======================= tasks =======================

class GetTasksArgs(ToolArgs):
    status: Literal["open", "overdue", "in_progress", "paused", "completed", "all"] = "open"
    view: Literal["inbox", "today", "upcoming"] | None = Field(
        default=None, description="today = due today or overdue; upcoming = due later; inbox = not in a project")
    project: str | None = Field(default=None, description="Only tasks in this To-Do project")
    search: str | None = Field(default=None, description="Words to find in title/description/project/tags")
    due_within_days: int | None = Field(default=None, ge=0, le=365, description="Only tasks due within N days")
    limit: int = Field(default=20, ge=1, le=50)


async def get_tasks(ctx: ToolContext, a: GetTasksArgs) -> dict:
    due_before = utcnow() + timedelta(days=a.due_within_days) if a.due_within_days is not None else None
    status = None if a.status == "all" else a.status
    pid = None
    if a.project:
        pid = _project_id(ctx, a.project, create=False)
        if pid is None:
            return {"tasks": [], "count": 0, "note": f"No project called “{a.project}”",
                    "projects": [p["name"] for p in tasks_svc.projects(ctx.db)]}
    rows = tasks_svc.list_tasks(ctx.db, status=status, q=a.search, due_before=due_before, limit=a.limit,
                                view=a.view, project_id=pid, sort="smart" if a.view else "due_at")
    if a.search and not rows:  # exact phrase not found: try word matching
        pool = tasks_svc.list_tasks(ctx.db, status=status, due_before=due_before, limit=500)
        rows = _fuzzy(pool, lambda t: f"{t.title} {t.description or ''} {t.category or ''}", a.search, a.limit)
    out = {"tasks": [_task_row(ctx, t) for t in rows], "count": len(rows)}
    if rows and _ui(ctx):
        out["show_as"] = "TaskCard(id) for each task, in an openui-lang block, e.g. " + \
            ", ".join(f"TaskCard({t.id})" for t in rows[:3])
    return out


class CreateTaskArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=300)
    due: datetime | None = Field(default=None, description="Local date-time, e.g. 2026-11-27T17:00")
    priority: Priority = Priority.medium
    estimated_minutes: int | None = Field(default=None, ge=1, le=1440)
    description: str | None = None
    category: str | None = None
    course_id: int | None = None
    project: str | None = Field(default=None, description="To-Do project name, e.g. University; omit for Inbox")
    subtasks: list[str] | None = Field(default=None, max_length=20, description="Checklist steps")
    tags: list[str] | None = Field(default=None, max_length=10)
    repeat: Literal["daily", "weekdays", "weekly", "monthly", "yearly"] | None = None
    remind_minutes_before: int | None = Field(default=None, ge=0, le=10080)
    date_only: bool = Field(default=False, description="True when the user gave a day but no time")


def _due(ctx: ToolContext, due: datetime | None, date_only: bool) -> datetime | None:
    if due is None or not date_only:
        return due
    return datetime.combine(due.date(), datetime.min.time(), tzinfo=due.tzinfo or ctx.tz)


async def create_task(ctx: ToolContext, a: CreateTaskArgs) -> dict:
    t = tasks_svc.create_task(ctx.db, TaskCreate(
        title=a.title, due_at=_due(ctx, a.due, a.date_only), priority=a.priority,
        estimated_minutes=a.estimated_minutes, description=a.description, category=a.category, course_id=a.course_id,
        project_id=_project_id(ctx, a.project), subtasks=a.subtasks or [], tags=a.tags,
        due_has_time=False if (a.due and a.date_only) else None, repeat=a.repeat,
        remind_minutes=a.remind_minutes_before))
    return {"created_task": _task_row(ctx, t)}


def describe_create_task(ctx, a: CreateTaskArgs) -> str:
    extra = [(f"due {a.due:%a %b %-d}" if a.date_only else f"due {ctx.fmt(a.due)}") if a.due else None,
             f"{a.priority.value} priority" if a.priority != Priority.medium else None,
             f"in {a.project}" if a.project else None, f"repeats {a.repeat}" if a.repeat else None,
             f"{len(a.subtasks)} subtasks" if a.subtasks else None,
             f"~{a.estimated_minutes} min" if a.estimated_minutes else None]
    return f"Add task “{a.title}”" + (f" ({', '.join(x for x in extra if x)})" if any(extra) else "")


class UpdateTaskArgs(ToolArgs):
    task_id: int
    title: str | None = Field(default=None, min_length=1, max_length=300)
    due: datetime | None = None
    priority: Priority | None = None
    status: TaskStatus | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=1440)
    description: str | None = None
    project: str | None = Field(default=None, description="Move to this project; \"Inbox\" removes it from one")
    tags: list[str] | None = Field(default=None, max_length=10)
    repeat: Literal["daily", "weekdays", "weekly", "monthly", "yearly", "none"] | None = None
    remind_minutes_before: int | None = Field(default=None, ge=0, le=10080)


def _task_patch(ctx: ToolContext, a: UpdateTaskArgs) -> TaskUpdate:
    data = a.model_dump(exclude_unset=True, exclude={"task_id"})
    if "due" in data:
        data["due_at"] = data.pop("due")
        data["due_has_time"] = None
    if "project" in data:
        name = data.pop("project")
        data["project_id"] = None if not name or name.strip().lower() == "inbox" else _project_id(ctx, name)
    if "repeat" in data and data["repeat"] == "none":
        data["repeat"] = None
    if "remind_minutes_before" in data:
        data["remind_minutes"] = data.pop("remind_minutes_before")
    return TaskUpdate(**data)


async def update_task(ctx: ToolContext, a: UpdateTaskArgs) -> dict:
    _get(ctx, Task, a.task_id, "task")
    return {"updated_task": _task_row(ctx, tasks_svc.update_task(ctx.db, a.task_id, _task_patch(ctx, a)))}


class AddSubtasksArgs(ToolArgs):
    task_id: int
    subtasks: list[str] = Field(min_length=1, max_length=20, description="Checklist steps to add")


async def add_subtasks(ctx: ToolContext, a: AddSubtasksArgs) -> dict:
    _get(ctx, Task, a.task_id, "task")
    return {"updated_task": _task_row(ctx, tasks_svc.add_subtasks(ctx.db, a.task_id, a.subtasks))}


def describe_add_subtasks(ctx, a: AddSubtasksArgs) -> str:
    t = _get(ctx, Task, a.task_id, "task")
    return f"Add {len(a.subtasks)} subtask{'s' if len(a.subtasks) != 1 else ''} to “{t.title}”: " + "; ".join(a.subtasks)


def describe_update_task(ctx, a: UpdateTaskArgs) -> str:
    t = _get(ctx, Task, a.task_id, "task")
    changes = []
    for k, v in a.model_dump(exclude_unset=True, exclude={"task_id"}).items():
        v = ctx.fmt(v) if isinstance(v, datetime) else getattr(v, "value", v)
        changes.append(f"{k.replace('_', ' ')} → {str(v).replace('_', ' ')}")
    return f"Update task “{t.title}”: " + ("; ".join(changes) or "no changes")


class TaskIdArgs(ToolArgs):
    task_id: int


async def delete_task(ctx: ToolContext, a: TaskIdArgs) -> dict:
    t = _get(ctx, Task, a.task_id, "task")
    title = t.title
    tasks_svc.delete_task(ctx.db, a.task_id)
    return {"deleted_task": title}


def describe_delete_task(ctx, a: TaskIdArgs) -> str:
    return f"Delete task “{_get(ctx, Task, a.task_id, 'task').title}” permanently"


# ======================= schedule =======================

class GetScheduleArgs(ToolArgs):
    start_date: date | None = Field(default=None, description="YYYY-MM-DD; default today")
    end_date: date | None = Field(default=None, description="YYYY-MM-DD inclusive; default = start_date")


async def get_schedule(ctx: ToolContext, a: GetScheduleArgs) -> dict:
    start = a.start_date or ctx.today
    end = a.end_date or start
    if end < start or (end - start).days > 31:
        raise ToolError("end_date must be within 31 days after start_date")
    days = []
    d = start
    while d <= end:
        s, e = day_bounds(d, ctx.tz)
        items = schedule_svc.get_schedule(ctx.db, s, e, ctx.tz)
        free = _future(schedule_svc.free_slots(items, d, ctx.tz))
        days.append({
            "date": d.isoformat(), "weekday": d.strftime("%A"),
            "items": [{"id": i.id, "title": i.title, "start": ctx.fmt(i.start_at, False), "end": ctx.fmt(i.end_at, False),
                       "kind": i.kind, **({"event_id": i.event_id} if i.event_id else {}),
                       **({"conflict": True} if i.conflicts_with else {})} for i in items],
            "free_time": [_slot(s, e) for s, e in free] or ["none left"],
        })
        d += timedelta(days=1)
    out = {"days": days}
    ids = [i["id"] for d in days for i in d.get("items", []) if isinstance(d, dict)]
    if ids and _ui(ctx):
        out["show_as"] = 'EventCard("id") for each item, in an openui-lang block, e.g. ' + \
            ", ".join(f'EventCard("{i}")' for i in ids[:3])
    return out


def _future(slots: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Drop time that has already passed (planning 'today' at 8 pm shouldn't use the morning)."""
    now = datetime.now(slots[0][0].tzinfo) if slots else None
    out = []
    for s, e in slots:
        if e <= now:
            continue
        s = max(s, now.replace(second=0, microsecond=0) + timedelta(minutes=(-now.minute) % 15))
        if (e - s).total_seconds() >= 15 * 60:
            out.append((s, e))
    return out


def _slot(s: datetime, e: datetime) -> str:
    # Durations spelled out so the model doesn't have to do time arithmetic.
    return f"{s:%H:%M}–{e:%H:%M} ({int((e - s).total_seconds() // 60)} min)"


class CreateEventArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=300)
    start: datetime = Field(description="Local date-time, e.g. 2026-11-27T10:00")
    end: datetime | None = Field(default=None, description="Local date-time; or give duration_minutes")
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    category: Literal["study", "class", "workout", "work", "personal", "other"] | None = None
    location: str | None = None
    course_id: int | None = None


def _event_times(a: CreateEventArgs) -> tuple[datetime, datetime]:
    end = a.end or a.start + timedelta(minutes=a.duration_minutes or 60)
    if end <= a.start:
        raise ToolError("The event must end after it starts")
    return a.start, end


async def create_event(ctx: ToolContext, a: CreateEventArgs) -> dict:
    s, e = _event_times(a)
    ev = schedule_svc.create_event(ctx.db, EventCreate(title=a.title, start_at=s, end_at=e, category=a.category,
                                                       location=a.location, course_id=a.course_id))
    return {"created_event": {"id": ev.id, "title": ev.title, "start": ctx.fmt(ev.start_at), "end": ctx.fmt(ev.end_at)}}


def describe_create_event(ctx, a: CreateEventArgs) -> str:
    s, e = _event_times(a)
    clash = [i.title for i in schedule_svc.get_schedule(ctx.db, s, e, ctx.tz)]
    text = f"Add “{a.title}” to your schedule: {ctx.fmt(s)}–{ctx.fmt(e, False)}"
    return text + (f" (overlaps: {', '.join(clash)})" if clash else "")


# ======================= notes & school =======================

class SearchNotesArgs(ToolArgs):
    query: str | None = Field(default=None, description="Words to search for; omit to list recent notes")
    course_id: int | None = None
    limit: int = Field(default=10, ge=1, le=30)


async def search_notes(ctx: ToolContext, a: SearchNotesArgs) -> dict:
    notes = school_svc.list_notes(ctx.db, course_id=a.course_id, q=a.query, limit=a.limit)
    if a.query and not notes:  # also match course names and word forms ("accounting notes")
        pool = school_svc.list_notes(ctx.db, course_id=a.course_id, limit=500)
        notes = _fuzzy(pool, lambda n: f"{n.title} {n.course_name or ''} {n.lecture or ''} {n.preview}", a.query, a.limit)
    return {"notes": [{"id": n.id, "title": n.title, "course": n.course_name, "lecture": n.lecture,
                       "updated": ctx.fmt(n.updated_at), "preview": n.preview} for n in notes]}


class NoteIdArgs(ToolArgs):
    note_id: int


async def get_note(ctx: ToolContext, a: NoteIdArgs) -> dict:
    n = _get(ctx, Note, a.note_id, "note")
    limit = 12000
    return {"id": n.id, "title": n.title, "course": n.course_name, "lecture": n.lecture,
            "content": n.content[:limit], "truncated": len(n.content) > limit}


class CreateNoteArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(description="Markdown")
    course_id: int | None = None
    lecture: str | None = None


async def create_note(ctx: ToolContext, a: CreateNoteArgs) -> dict:
    n = school_svc.create_note(ctx.db, NoteCreate(title=a.title, content=a.content, course_id=a.course_id, lecture=a.lecture))
    return {"created_note": {"id": n.id, "title": n.title}}


def describe_create_note(ctx, a: CreateNoteArgs) -> str:
    course = ctx.db.get(Course, a.course_id) if a.course_id else None
    return f"Save a new note “{a.title}”" + (f" in {course.name}" if course else "") + f" ({len(a.content)} characters)"


class GetAssignmentsArgs(ToolArgs):
    course_id: int | None = None
    include_completed: bool = False
    due_within_days: int | None = Field(default=None, ge=0, le=365)


async def get_school_assignments(ctx: ToolContext, a: GetAssignmentsArgs) -> dict:
    due_before = utcnow() + timedelta(days=a.due_within_days) if a.due_within_days is not None else None
    rows = school_svc.list_assignments(ctx.db, course_id=a.course_id, completed=None if a.include_completed else False,
                                       due_before=due_before)
    courses = school_svc.list_courses(ctx.db)
    return {
        "courses": [{"id": c.id, "name": c.name, "professor": c.professor,
                     **({"from_canvas": True} if c.canvas_course_id else {}),
                     "class_times": [f"{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][m['weekday']]} {m['start']}-{m['end']}"
                                     for m in (c.schedule or [])]} for c in courses],
        "assignments": [{"id": x.id, "title": x.title, "course": x.course_name, "course_id": x.course_id, "type": x.kind,
                         "due": ctx.fmt(x.due_at), "priority": x.priority.value, "completed": x.completed,
                         **({"from_canvas": True} if x.canvas_assignment_id else {})}
                        for x in rows[:40]],
    }


class CourseMeetingArg(ToolArgs):
    weekday: Literal["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")
    location: str | None = None


_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _meetings(items: list[CourseMeetingArg] | None) -> list[dict] | None:
    if items is None:
        return None
    return [{"weekday": _DAYS.index(m.weekday), "start": m.start, "end": m.end, "location": m.location} for m in items]


class CreateCourseArgs(ToolArgs):
    name: str = Field(min_length=1, max_length=200)
    professor: str | None = None
    semester: str | None = None
    description: str | None = None
    class_times: list[CourseMeetingArg] | None = Field(default=None, description="Weekly class meetings")


async def create_course(ctx: ToolContext, a: CreateCourseArgs) -> dict:
    c = school_svc.create_course(ctx.db, CourseCreate(name=a.name, professor=a.professor, semester=a.semester,
                                                      description=a.description, schedule=_meetings(a.class_times) or []))
    return {"created_course": {"id": c.id, "name": c.name}}


def describe_create_course(ctx, a: CreateCourseArgs) -> str:
    times = ", ".join(f"{m.weekday} {m.start}–{m.end}" for m in a.class_times or [])
    return f"Add course “{a.name}” to School" + (f" ({a.professor})" if a.professor else "") + \
        (f", classes {times}" if times else "")


class UpdateCourseArgs(ToolArgs):
    course_id: int
    name: str | None = Field(default=None, min_length=1, max_length=200)
    professor: str | None = None
    semester: str | None = None
    description: str | None = None
    class_times: list[CourseMeetingArg] | None = Field(default=None, description="Replaces all weekly class times")
    archived: bool | None = None


async def update_course(ctx: ToolContext, a: UpdateCourseArgs) -> dict:
    _get(ctx, Course, a.course_id, "course")
    data = a.model_dump(exclude_unset=True, exclude={"course_id", "class_times"})
    if "class_times" in a.model_fields_set:
        data["schedule"] = _meetings(a.class_times)
    c = school_svc.update_course(ctx.db, a.course_id, CourseUpdate(**data))
    return {"updated_course": {"id": c.id, "name": c.name, "archived": c.archived}}


def describe_update_course(ctx, a: UpdateCourseArgs) -> str:
    c = _get(ctx, Course, a.course_id, "course")
    parts = []
    for k in sorted(a.model_fields_set - {"course_id"}):
        if k == "class_times":
            parts.append("class times → " + (", ".join(f"{m.weekday} {m.start}–{m.end}" for m in a.class_times or [])
                                            or "none"))
        elif k == "description":
            parts.append("new description")
        else:
            parts.append(f"{k} → {getattr(a, k)}")
    return f"Update course “{c.name}”: " + "; ".join(parts)


class CreateAssignmentArgs(ToolArgs):
    course_id: int
    title: str = Field(min_length=1, max_length=300)
    due: datetime | None = None
    type: Literal["assignment", "exam", "quiz", "project"] = "assignment"
    priority: Priority = Priority.medium
    description: str | None = None


async def create_assignment(ctx: ToolContext, a: CreateAssignmentArgs) -> dict:
    x = school_svc.create_assignment(ctx.db, AssignmentCreate(course_id=a.course_id, title=a.title, due_at=a.due, kind=a.type,
                                                              priority=a.priority, description=a.description))
    return {"created_assignment": {"id": x.id, "title": x.title, "course": x.course_name, "due": ctx.fmt(x.due_at)}}


def describe_create_assignment(ctx, a: CreateAssignmentArgs) -> str:
    course = _get(ctx, Course, a.course_id, "course")
    return f"Add {a.type} “{a.title}” to {course.name}" + (f", due {ctx.fmt(a.due)}" if a.due else "")


class UpdateAssignmentArgs(ToolArgs):
    assignment_id: int
    title: str | None = None
    due: datetime | None = None
    priority: Priority | None = None
    completed: bool | None = None
    description: str | None = None


async def update_assignment(ctx: ToolContext, a: UpdateAssignmentArgs) -> dict:
    _get(ctx, Assignment, a.assignment_id, "assignment")
    data = a.model_dump(exclude_unset=True, exclude={"assignment_id"})
    if "due" in data:
        data["due_at"] = data.pop("due")
    x = school_svc.update_assignment(ctx.db, a.assignment_id, AssignmentUpdate(**data))
    return {"updated_assignment": {"id": x.id, "title": x.title, "due": ctx.fmt(x.due_at), "completed": x.completed}}


def describe_update_assignment(ctx, a: UpdateAssignmentArgs) -> str:
    x = _get(ctx, Assignment, a.assignment_id, "assignment")
    if a.model_fields_set == {"assignment_id", "completed"}:
        return f"Mark “{x.title}” as {'done' if a.completed else 'not done'}"
    changes = [f"{k} → {ctx.fmt(v) if isinstance(v, datetime) else getattr(v, 'value', v)}"
               for k, v in a.model_dump(exclude_unset=True, exclude={"assignment_id"}).items()]
    return f"Update “{x.title}”: " + "; ".join(changes)


# ======================= habits & summary =======================

class NoArgs(ToolArgs):
    pass


async def get_habit_progress(ctx: ToolContext, a: NoArgs) -> dict:
    from app.services import settings as settings_svc
    ws = settings_svc.get_general(ctx.db).week_start
    out = []
    for h in habits_svc.list_habits(ctx.db):
        logs = habits_svc.logs_between(ctx.db, h.id, ctx.today - timedelta(days=60), ctx.today)
        st = habits_svc.compute_stats(h, logs, ctx.today, ws)
        recent = {l.day for l in logs if habits_svc.is_done(h, l) and l.day >= ctx.today - timedelta(days=6)}
        out.append({"id": h.id, "name": h.name, "frequency": h.frequency.value,
                    **({"target": f"{h.target_value:g} {h.unit or ''}".strip()} if h.target_value else {}),
                    **({"times_per_week": h.target_per_period} if h.frequency.value == "weekly" else {}),
                    "done_today": st.done_today, "current_streak": f"{st.current_streak} {st.streak_unit}",
                    "longest_streak": st.longest_streak, "last_7_days_done": len(recent),
                    "completion_30d": f"{round(st.completion_rate_month * 100)}%"})
    result: dict = {"habits": out}
    if out:  # a ready-made chart, so "show my habits as a chart" needs no extra lookups
        q = lambda v: json.dumps(str(v).strip(), ensure_ascii=False)
        names = ", ".join(q(h["name"]) for h in out)
        rates = ", ".join(h["completion_30d"].rstrip("%") for h in out)
        result["show_as"] = ("Charts in an openui-lang block (copy these lines, add them to root = Stack([...])):\n"
                             f"habits = BarChart([{names}], [Series(\"Done in the last 30 days (%)\", [{rates}])], "
                             "\"grouped\", \"Habit\", \"%\")")
    return result


class LogHabitArgs(ToolArgs):
    habit_id: int
    day: date | None = Field(default=None, description="YYYY-MM-DD; default today")
    value: float | None = Field(default=None, ge=0, description="Amount, for habits with a target (e.g. minutes)")
    note: str | None = None


async def log_habit(ctx: ToolContext, a: LogHabitArgs) -> dict:
    day = a.day or ctx.today
    if day > ctx.today:
        raise ToolError("Can't log a habit for a future day")
    h = _get(ctx, Habit, a.habit_id, "habit")
    value = a.value if h.target_value is not None else None  # simple check-off habits have no amount
    habits_svc.log_day(ctx.db, a.habit_id, day, HabitLogIn(value=value, note=a.note))
    return {"logged": {"habit": h.name, "day": day.isoformat(), **({"value": value} if value is not None else {})}}


def describe_log_habit(ctx, a: LogHabitArgs) -> str:
    h = _get(ctx, Habit, a.habit_id, "habit")
    day = a.day or ctx.today
    when = "today" if day == ctx.today else day.strftime("%a %b %-d")
    show_amount = a.value is not None and h.target_value is not None
    return f"Check off “{h.name}” for {when}" + (f" — {a.value:g} {h.unit or ''}".rstrip() if show_amount else "")


async def get_daily_summary(ctx: ToolContext, a: NoArgs) -> dict:
    s = today_summary(ctx.db)
    return {
        "date": s.date, "task_counts": s.task_counts.model_dump(),
        "schedule": [{"title": i.title, "start": ctx.fmt(i.start_at, False), "end": ctx.fmt(i.end_at, False),
                      **({"conflict": True} if i.conflicts_with else {})} for i in s.schedule],
        "now": datetime.now(ctx.tz).strftime("%H:%M"),
        "free_time_left_today": [_slot(*x) for x in _future(
            [(datetime.fromisoformat(f.start_at).astimezone(ctx.tz), datetime.fromisoformat(f.end_at).astimezone(ctx.tz))
             for f in s.free_slots])] or ["none left today"],
        "needs_attention": [{"id": t.id, "title": t.title, "due": ctx.fmt(t.due_at), "priority": t.priority.value}
                            for t in s.attention],
        "assignments_due_soon": [{"id": x.id, "title": x.title, "course": x.course_name, "due": ctx.fmt(x.due_at)}
                                 for x in s.assignments],
        "habits": [{"id": h.id, "name": h.name, "done_today": h.stats.done_today} for h in s.habits],
    }


class WeekArgs(ToolArgs):
    weeks_ago: int = Field(default=0, ge=0, le=12, description="0 = this week, 1 = last week")


async def get_weekly_report(ctx: ToolContext, a: WeekArgs) -> dict:
    from app.services.analytics import week_report
    r = week_report(ctx.db, a.weeks_ago)
    out = {
        "week": f"{r.start} to {r.end}", "tasks_completed": r.tasks_completed,
        "tasks_completed_previous_week": r.previous_week_tasks_completed, "tasks_created": r.tasks_created,
        "tasks_overdue": r.tasks_overdue_now, "assignments_completed": r.assignments_completed,
        "habit_completion": f"{round(r.habit_completion_rate * 100)}%", "most_consistent_habit": r.best_habit,
        "habit_needing_attention": r.habit_to_focus_on,
        "hours_scheduled_by_category": {k: round(v / 60, 1) for k, v in _by_category(r.minutes_by_category).items()},
        "per_day": [{"day": d.day.strftime("%a"), "tasks_done": d.tasks_completed,
                     "habits": f"{d.habits_done}/{d.habits_total}"} for d in r.days],
    }
    if _ui(ctx):
        out["show_as"] = _week_charts(r)
    return out


def _by_category(minutes: dict[str, float]) -> dict[str, float]:
    """Calendar time by category, with Google calendars named after an email address shown as "Calendar"
    (an address is neither a useful label nor something to put in a chart or a Telegram picture)."""
    out: dict[str, float] = {}
    for k, v in minutes.items():
        label = "Calendar" if "@" in (k or "") else (k or "Other")
        out[label] = out.get(label, 0) + v
    return out


def _week_charts(r) -> str:
    """Ready-made OpenUI charts from the report's real numbers (small models copy these instead of retyping)."""
    q = lambda s: json.dumps(str(s), ensure_ascii=False)
    days = ", ".join(q(d.day.strftime("%a")) for d in r.days)
    done = ", ".join(str(d.tasks_completed) for d in r.days)
    lines = [f"tasks = BarChart([{days}], [Series(\"Tasks done\", [{done}])], \"grouped\", \"Day\", \"Tasks\")"]
    cats = {k: round(v / 60, 1) for k, v in _by_category(r.minutes_by_category).items() if v > 0}
    if cats:
        lines.append(f"time = PieChart([{', '.join(q(k) for k in cats)}], [{', '.join(str(v) for v in cats.values())}], "
                     "\"Hours by category\")")
    return "Charts in an openui-lang block (copy these lines, add them to root = Stack([...])):\n" + "\n".join(lines)


# ======================= memory =======================

class SaveMemoryArgs(ToolArgs):
    content: str = Field(min_length=3, max_length=500, description="One fact about the user, in third person")
    category: Literal["preference", "objective", "project", "knowledge", "decision", "observation",
                      "goal", "school", "general"] = "knowledge"


async def save_memory(ctx: ToolContext, a: SaveMemoryArgs) -> dict:
    from app.agent import memory as agent_memory  # same store as the agent: categorised, no duplicates
    m, what = agent_memory.remember(ctx.db, a.content, a.category, 3, source="chat")
    return {"saved_memory": {"id": m.id, "content": m.content, "result": what}}


def describe_save_memory(ctx, a: SaveMemoryArgs) -> str:
    return f"Remember: “{a.content}”"


# ======================= notion =======================

def _need_notion(ctx: ToolContext) -> NotionClient:
    if ctx.notion is None:
        raise ToolError("Notion isn't connected. The user can add a token in Settings → Notion.")
    return ctx.notion


class SearchNotionArgs(ToolArgs):
    query: str = ""
    kind: Literal["page", "data_source"] | None = Field(default=None, description="page or data_source (database)")


async def search_notion(ctx: ToolContext, a: SearchNotionArgs) -> dict:
    res = await _need_notion(ctx).search(a.query, a.kind, page_size=10)
    return {"results": [{"id": r["id"], "type": "database" if r.get("object") == "data_source" else "page",
                         "title": title_of(r)} for r in res]}


class NotionPageArgs(ToolArgs):
    page_id: str


async def get_notion_page(ctx: ToolContext, a: NotionPageArgs) -> dict:
    nc = _need_notion(ctx)
    page = await nc.get_page(a.page_id)
    md = blocks_to_markdown(await nc.list_children(a.page_id, limit=300))
    return {"title": title_of(page), "content": md[:12000], "truncated": len(md) > 12000}


class CreateNotionPageArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(default="", description="Markdown")
    parent_page_id: str | None = Field(default=None, description="Create under this page…")
    database_id: str | None = Field(default=None, description="…or as a row in this database (data source id)")


async def create_notion_page(ctx: ToolContext, a: CreateNotionPageArgs) -> dict:
    nc = _need_notion(ctx)
    if bool(a.parent_page_id) == bool(a.database_id):
        raise ToolError("Give exactly one of parent_page_id or database_id")
    if a.parent_page_id:
        parent, props = {"page_id": a.parent_page_id}, {"title": {"title": rich(a.title)}}
    else:
        ds = await nc.get_data_source(a.database_id)
        title_prop = next(n for n, p in schema_properties(ds).items() if p.get("type") == "title")
        parent, props = {"type": "data_source_id", "data_source_id": a.database_id}, {title_prop: {"title": rich(a.title)}}
    page = await nc.create_page(parent, props, markdown_to_blocks(a.content))
    return {"created_notion_page": {"id": page["id"], "url": page.get("url")}}


def describe_create_notion_page(ctx, a: CreateNotionPageArgs) -> str:
    return f"Create Notion page “{a.title}”" + (f" ({len(a.content)} characters)" if a.content else "")


class UpdateNotionPageArgs(ToolArgs):
    page_id: str
    title: str | None = None
    append_content: str | None = Field(default=None, description="Markdown added to the end of the page")


async def update_notion_page(ctx: ToolContext, a: UpdateNotionPageArgs) -> dict:
    nc = _need_notion(ctx)
    page = await nc.get_page(a.page_id)
    if a.title:
        prop = next((n for n, p in page.get("properties", {}).items() if p.get("type") == "title"), "title")
        await nc.update_page(a.page_id, {prop: {"title": rich(a.title)}})
    if a.append_content:
        await nc.append_blocks(a.page_id, markdown_to_blocks(a.append_content))
    return {"updated_notion_page": {"id": a.page_id, "url": page.get("url")}}


def describe_update_notion_page(ctx, a: UpdateNotionPageArgs) -> str:
    parts = [f"rename to “{a.title}”" if a.title else None,
             f"append {len(a.append_content)} characters" if a.append_content else None]
    return "Update a Notion page: " + ", ".join(p for p in parts if p)


# ======================= registry =======================

TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("get_daily_summary", "Today's overview: schedule, free time, tasks needing attention, assignments due soon, habits.",
         NoArgs, "read", get_daily_summary),
    Tool("get_tasks", "List the user's tasks.", GetTasksArgs, "read", get_tasks),
    Tool("get_weekly_report", "Weekly numbers for a progress report: tasks, habits, time by category, trends.",
         WeekArgs, "read", get_weekly_report),
    Tool("create_task", "Propose adding a task (user confirms).", CreateTaskArgs, "write", create_task, describe_create_task),
    Tool("update_task", "Propose changing a task, e.g. status=completed (user confirms). Needs task_id from get_tasks.",
         UpdateTaskArgs, "write", update_task, describe_update_task),
    Tool("delete_task", "Propose deleting a task (user confirms).", TaskIdArgs, "write", delete_task, describe_delete_task,
         destructive=True),
    Tool("add_subtasks", "Propose adding checklist steps (subtasks) to a task (user confirms). Needs task_id.",
         AddSubtasksArgs, "write", add_subtasks, describe_add_subtasks),
    Tool("get_schedule", "Calendar for a date range: events, classes and free time.", GetScheduleArgs, "read", get_schedule,
         hide_when_google=True),
    Tool("create_event", "Propose adding a calendar event (user confirms).", CreateEventArgs, "write", create_event,
         describe_create_event, hide_when_google=True),
    Tool("search_notes", "Find the user's notes (returns ids and previews).", SearchNotesArgs, "read", search_notes),
    Tool("get_note", "Read the full text of one note.", NoteIdArgs, "read", get_note),
    Tool("create_note", "Propose saving a new Markdown note, e.g. a summary or flashcards (user confirms).",
         CreateNoteArgs, "write", create_note, describe_create_note),
    Tool("get_school_assignments", "Courses (with ids) and their assignments/exams.", GetAssignmentsArgs, "read",
         get_school_assignments),
    Tool("create_course", "Propose adding a course to the School page, optionally with weekly class times "
         "(user confirms).", CreateCourseArgs, "write", create_course, describe_create_course),
    Tool("update_course", "Propose changing a School course: name, professor, semester, description, weekly class "
         "times, archived (user confirms). Needs course_id from get_school_assignments.", UpdateCourseArgs, "write",
         update_course, describe_update_course),
    Tool("create_assignment", "Propose adding an assignment or exam to a course (user confirms).", CreateAssignmentArgs,
         "write", create_assignment, describe_create_assignment),
    Tool("update_assignment", "Propose changing an assignment, e.g. completed=true (user confirms).",
         UpdateAssignmentArgs, "write", update_assignment, describe_update_assignment),
    Tool("get_habit_progress", "The user's habits with ids, today's status and streaks.", NoArgs, "read", get_habit_progress),
    Tool("log_habit", "Propose checking off a habit for a day (user confirms). Needs habit_id from get_habit_progress.",
         LogHabitArgs, "write", log_habit, describe_log_habit),
    Tool("save_memory", "Propose remembering a lasting fact or preference about the user (user confirms).",
         SaveMemoryArgs, "write", save_memory, describe_save_memory),
    Tool("search_notion", "Search the user's Notion pages and databases.", SearchNotionArgs, "read", search_notion,
         needs_notion=True),
    Tool("get_notion_page", "Read a Notion page's content.", NotionPageArgs, "read", get_notion_page, needs_notion=True),
    Tool("create_notion_page", "Propose creating a Notion page (user confirms).", CreateNotionPageArgs, "write",
         create_notion_page, describe_create_notion_page, needs_notion=True),
    Tool("update_notion_page", "Propose renaming a Notion page or appending to it (user confirms).",
         UpdateNotionPageArgs, "write", update_notion_page, describe_update_notion_page, needs_notion=True),
]}


def tool_schemas(notion_connected: bool, google_connected: bool = False,
                 principal: Principal | None = None, only: set[str] | None = None) -> list[dict]:
    """Tools offered to the model. Filtered by permission too, but that's convenience: the real check is in
    execute(), immediately before every run. `only` narrows the list to what the message is about."""
    principal = principal or Principal.local_owner()
    return [_SCHEMAS.setdefault(t.name, t.schema()) for t in TOOLS.values()
            if (only is None or t.name in only)
            and (notion_connected or not t.needs_notion) and (google_connected or not t.needs_google)
            and (not t.needs_canvas or _canvas_available())
            and not (google_connected and t.hide_when_google)
            and authorize(principal, *TOOL_PERMISSIONS[t.name])[0]]


def _canvas_available() -> bool:
    """Canvas tools are offered only once Canvas data exists locally (keeps prompts short for everyone else)."""
    try:
        from app.db.models import CanvasCourse
        from app.db.session import SessionLocal
        with SessionLocal() as db:
            return db.scalar(select(CanvasCourse.id).limit(1)) is not None
    except Exception:
        return False


def parse_args(tool: Tool, raw: Any, tz: ZoneInfo) -> ToolArgs:
    if isinstance(raw, str):
        raw = json.loads(raw or "{}")
    return tool.args.model_validate(raw or {}, context={"tz": tz})


def _as_tool_error(ctx: ToolContext, e: Exception) -> ToolError:
    if isinstance(e, ToolError):
        return e
    ctx.db.rollback()
    return ToolError(str(e))


EXPECTED_ERRORS = (ToolError, NotFound, Invalid, NotionError, GoogleApiError, GoogleAuthError, NeedsScope, ValueError)


_SCHEMAS: dict[str, dict] = {}  # schemas never change while running


class NotAllowed(ToolError):
    """Raised by the authorization check. The message is safe to show the user."""


def check_permission(tool: Tool, ctx: ToolContext) -> None:
    """THE authorization point: runs before every tool execution and every proposal, for every principal.
    Based only on the verified principal and the tool's fixed classification; nothing from the model."""
    perm, cat = TOOL_PERMISSIONS[tool.name]
    p = refresh(ctx.db, ctx.principal)  # fresh from the database: revocations apply mid-conversation
    allowed, reason = authorize(p, perm, cat)
    if not allowed or p.telegram_user_id is not None or perm in (Perm.OWNER_WRITE, Perm.OWNER_EXECUTE, Perm.OWNER_ADMIN):
        log_access(ctx.db, p, f"tool:{tool.name}", allowed, reason, perm, cat)
    if not allowed:
        if p.group_chat_id is not None and p.role.value in ("super_user", "read_only"):
            raise NotAllowed("That isn't available in group chats, because everyone in the group would see it. "
                             "Ask in a private chat with the assistant.")
        if perm in (Perm.OWNER_WRITE, Perm.OWNER_EXECUTE, Perm.OWNER_ADMIN):
            raise NotAllowed("Only the owner can do that. You could ask them to make this change.")
        raise NotAllowed("You don't have access to that information. The owner can grant it if they wish.")


async def execute(tool: Tool, ctx: ToolContext, args: ToolArgs) -> dict:
    """Run a tool. Raises ToolError with a readable message on any expected failure."""
    check_permission(tool, ctx)
    try:
        return await tool.run(ctx, args)
    except EXPECTED_ERRORS as e:
        raise _as_tool_error(ctx, e)


def describe(tool: Tool, ctx: ToolContext, args: ToolArgs) -> str:
    """The confirmation text for a write tool. Checked too: preparing a card can read private data."""
    check_permission(tool, ctx)
    try:
        return tool.describe(ctx, args) if tool.describe else tool.name
    except EXPECTED_ERRORS as e:
        raise _as_tool_error(ctx, e)


# Calendar tools live in their own module; registered here so TOOLS is complete.
from app.ai.calendar_tools import CALENDAR_TOOLS  # noqa: E402

TOOLS.update({t.name: t for t in CALENDAR_TOOLS})
from app.ai.extra_tools import EXTRA_TOOLS  # noqa: E402

TOOLS.update({t.name: t for t in EXTRA_TOOLS})
from app.ai.web_tools import WEB_TOOLS  # noqa: E402

TOOLS.update({t.name: t for t in WEB_TOOLS})
from app.ai.canvas_tools import CANVAS_TOOLS  # noqa: E402

TOOLS.update({t.name: t for t in CANVAS_TOOLS})
from app.ai.crud_tools import CRUD_TOOLS  # noqa: E402

TOOLS.update({t.name: t for t in CRUD_TOOLS})
from app.ai.academic_tools import ACADEMIC_PERMISSIONS, ACADEMIC_TOOLS  # noqa: E402

TOOLS.update({t.name: t for t in ACADEMIC_TOOLS})


# ---------- permission classification of every tool ----------
# Deny by default: a tool missing from this table makes the backend refuse to start.
R, A, W = Perm.OWNER_READ, Perm.AUTHORIZED_READ, Perm.OWNER_WRITE
TOOL_PERMISSIONS: dict[str, tuple[Perm, Category | None]] = {
    # personal overviews mixing many kinds of data: owner only
    "get_daily_summary": (R, None), "get_weekly_report": (R, None), "plan_week": (R, None),
    # readable when the category is granted
    "get_tasks": (A, Category.TASKS),
    "get_school_assignments": (A, Category.ACADEMICS),
    "get_schedule": (A, Category.CALENDAR_DETAILS),
    "get_calendar_events": (A, Category.CALENDAR_DETAILS),
    "analyze_schedule": (A, Category.CALENDAR_DETAILS),
    "find_available_slots": (A, Category.CALENDAR_AVAILABILITY),   # times only, no event names
    "get_free_time": (A, Category.CALENDAR_AVAILABILITY),          # times only, no event names
    "search_notes": (A, Category.NOTES_PERSONAL), "get_note": (A, Category.NOTES_PERSONAL),
    "get_habit_progress": (A, Category.NOTES_PERSONAL),
    "search_notion": (A, Category.INTEGRATIONS), "get_notion_page": (A, Category.INTEGRATIONS),
    # changes: owner only
    "create_task": (W, None), "update_task": (W, None), "delete_task": (W, None), "add_subtasks": (W, None),
    "create_event": (W, None), "create_note": (W, None),
    "create_assignment": (W, None), "update_assignment": (W, None),
    "create_course": (W, None), "update_course": (W, None),
    "delete_course": (W, None), "delete_assignment": (W, None),
    "create_habit": (W, None), "update_habit": (W, None), "delete_habit": (W, None), "unlog_habit": (W, None),
    "get_goals": (A, Category.NOTES_PERSONAL),
    "create_goal": (W, None), "update_goal": (W, None), "delete_goal": (W, None),
    "update_note": (W, None), "delete_note": (W, None), "update_event": (W, None), "delete_event": (W, None),
    "log_habit": (W, None), "save_memory": (W, None),
    "create_notion_page": (W, None), "update_notion_page": (W, None),
    "create_calendar_event": (W, None), "update_calendar_event": (W, None), "delete_calendar_event": (W, None),
    # Telegram groups the person may read (guests: only groups they post in; never inside a group chat)
    "list_telegram_groups": (A, Category.GROUP_SUMMARIES), "get_group_messages": (A, Category.GROUP_SUMMARIES),
    # approved programs: the owner only, always confirmed, never in group chats
    "list_programs": (R, None), "run_program": (Perm.OWNER_EXECUTE, None),
    "start_agent_task": (W, None), "save_video": (W, None),
    # the internet (through the Agent's web gate): the owner only, never guests
    "web_search": (R, None), "read_web_page": (R, None),
    # Canvas LMS (read-only). Grades are stripped for anyone but the owner in a private chat. The workload view
    # mixes Canvas with the owner's calendar, so it is owner-only like plan_week.
    "canvas_courses": (A, Category.ACADEMICS), "canvas_assignments": (A, Category.ACADEMICS),
    "canvas_calendar": (A, Category.ACADEMICS), "canvas_syllabus": (A, Category.ACADEMICS),
    "academic_workload": (R, None),
}
TOOL_PERMISSIONS.update(ACADEMIC_PERMISSIONS)
_missing = set(TOOLS) - set(TOOL_PERMISSIONS)
if _missing:
    raise RuntimeError(f"Tools without a permission classification: {sorted(_missing)}")
