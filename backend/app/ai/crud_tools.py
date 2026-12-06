"""Create / edit / delete tools for everything the app manages, so the assistant can do what the screens can:
habits, goals, School courses and assignments, notes and local events. Tasks, Google Calendar events and new
courses/assignments/notes/events already had tools elsewhere.

Every change here is a write tool: it only proposes; the user confirms on a card (deletes show a red Delete card).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.ai.tools import NoArgs, Tool, ToolArgs, ToolContext, ToolError, _get
from app.db.models import Assignment, Course, Event, Goal, Habit, HabitFrequency, Note
from app.schemas.habits import GoalCreate, GoalUpdate, HabitCreate, HabitUpdate
from app.schemas.schedule import EventUpdate
from app.schemas.school import NoteUpdate
from app.services import habits as habits_svc
from app.services import schedule as schedule_svc
from app.services import school as school_svc


def _changes(a: ToolArgs, skip: set[str]) -> str:
    parts = []
    for k in sorted(a.model_fields_set - skip):
        v = getattr(a, k)
        if k in ("description", "content"):
            parts.append(f"new {k}")
        elif isinstance(v, datetime):
            parts.append(f"{k} → {v:%a %b %-d %H:%M}")
        else:
            parts.append(f"{k} → {getattr(v, 'value', v)}")
    return "; ".join(parts) or "no changes"


# ======================= habits =======================

class CreateHabitArgs(ToolArgs):
    name: str = Field(min_length=1, max_length=200)
    frequency: Literal["daily", "weekly"] = "daily"
    times_per_week: int = Field(default=1, ge=1, le=7, description="For weekly habits")
    target_value: float | None = Field(default=None, gt=0, description="e.g. 30 for 'read 30 minutes'")
    unit: str | None = Field(default=None, description="e.g. minutes, pages")
    category: str | None = None
    description: str | None = None


async def create_habit(ctx: ToolContext, a: CreateHabitArgs) -> dict:
    h = habits_svc.create_habit(ctx.db, HabitCreate(
        name=a.name, frequency=HabitFrequency(a.frequency), target_per_period=a.times_per_week if a.frequency == "weekly"
        else 1, target_value=a.target_value, unit=a.unit, category=a.category, description=a.description))
    return {"created_habit": {"id": h.id, "name": h.name}}


def describe_create_habit(ctx, a: CreateHabitArgs) -> str:
    freq = f"{a.times_per_week}× per week" if a.frequency == "weekly" else "daily"
    goal = f", {a.target_value:g} {a.unit or ''}".rstrip() if a.target_value else ""
    return f"Add habit “{a.name}” ({freq}{goal})"


class UpdateHabitArgs(ToolArgs):
    habit_id: int
    name: str | None = Field(default=None, min_length=1, max_length=200)
    frequency: Literal["daily", "weekly"] | None = None
    times_per_week: int | None = Field(default=None, ge=1, le=7)
    target_value: float | None = Field(default=None, gt=0)
    unit: str | None = None
    category: str | None = None
    description: str | None = None
    active: bool | None = Field(default=None, description="false = pause the habit")


async def update_habit(ctx: ToolContext, a: UpdateHabitArgs) -> dict:
    _get(ctx, Habit, a.habit_id, "habit")
    data = a.model_dump(exclude_unset=True, exclude={"habit_id"})
    if "times_per_week" in data:
        data["target_per_period"] = data.pop("times_per_week")
    if "frequency" in data:
        data["frequency"] = HabitFrequency(data["frequency"])
    h = habits_svc.update_habit(ctx.db, a.habit_id, HabitUpdate(**data))
    return {"updated_habit": {"id": h.id, "name": h.name, "active": h.active}}


def describe_update_habit(ctx, a: UpdateHabitArgs) -> str:
    h = _get(ctx, Habit, a.habit_id, "habit")
    return f"Update habit “{h.name}”: " + _changes(a, {"habit_id"})


class HabitIdArgs(ToolArgs):
    habit_id: int


async def delete_habit(ctx: ToolContext, a: HabitIdArgs) -> dict:
    h = _get(ctx, Habit, a.habit_id, "habit")
    name = h.name
    habits_svc.delete_habit(ctx.db, a.habit_id)
    return {"deleted_habit": name}


def describe_delete_habit(ctx, a: HabitIdArgs) -> str:
    return f"Delete habit “{_get(ctx, Habit, a.habit_id, 'habit').name}” and its history"


class UnlogHabitArgs(ToolArgs):
    habit_id: int
    day: date | None = Field(default=None, description="YYYY-MM-DD; default today")


async def unlog_habit(ctx: ToolContext, a: UnlogHabitArgs) -> dict:
    h = _get(ctx, Habit, a.habit_id, "habit")
    habits_svc.unlog_day(ctx.db, a.habit_id, a.day or ctx.today)
    return {"removed_check_off": {"habit": h.name, "day": (a.day or ctx.today).isoformat()}}


def describe_unlog_habit(ctx, a: UnlogHabitArgs) -> str:
    h = _get(ctx, Habit, a.habit_id, "habit")
    return f"Remove the check-off of “{h.name}” on {(a.day or ctx.today):%a %b %-d}"


# ======================= goals =======================

async def get_goals(ctx: ToolContext, a: NoArgs) -> dict:
    goals = habits_svc.list_goals(ctx.db)
    return {"goals": [{"id": g.id, "title": g.title, "progress": f"{round(g.progress * 100)}%",
                       "target_date": g.target_date.isoformat() if g.target_date else None,
                       "completed": g.completed, **({"description": g.description[:300]} if g.description else {})}
                      for g in goals]}


class CreateGoalArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=300)
    target_date: date | None = None
    description: str | None = None
    progress_percent: int = Field(default=0, ge=0, le=100)


async def create_goal(ctx: ToolContext, a: CreateGoalArgs) -> dict:
    g = habits_svc.create_goal(ctx.db, GoalCreate(title=a.title, target_date=a.target_date, description=a.description,
                                                  progress=a.progress_percent / 100))
    return {"created_goal": {"id": g.id, "title": g.title}}


def describe_create_goal(ctx, a: CreateGoalArgs) -> str:
    return f"Add goal “{a.title}”" + (f" by {a.target_date:%b %-d, %Y}" if a.target_date else "")


class UpdateGoalArgs(ToolArgs):
    goal_id: int
    title: str | None = Field(default=None, min_length=1, max_length=300)
    target_date: date | None = None
    description: str | None = None
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    completed: bool | None = None


async def update_goal(ctx: ToolContext, a: UpdateGoalArgs) -> dict:
    _get(ctx, Goal, a.goal_id, "goal")
    data = a.model_dump(exclude_unset=True, exclude={"goal_id"})
    if "progress_percent" in data:
        data["progress"] = data.pop("progress_percent") / 100
    g = habits_svc.update_goal(ctx.db, a.goal_id, GoalUpdate(**data))
    return {"updated_goal": {"id": g.id, "title": g.title, "progress": f"{round(g.progress * 100)}%",
                             "completed": g.completed}}


def describe_update_goal(ctx, a: UpdateGoalArgs) -> str:
    return f"Update goal “{_get(ctx, Goal, a.goal_id, 'goal').title}”: " + _changes(a, {"goal_id"})


class GoalIdArgs(ToolArgs):
    goal_id: int


async def delete_goal(ctx: ToolContext, a: GoalIdArgs) -> dict:
    title = _get(ctx, Goal, a.goal_id, "goal").title
    habits_svc.delete_goal(ctx.db, a.goal_id)
    return {"deleted_goal": title}


def describe_delete_goal(ctx, a: GoalIdArgs) -> str:
    return f"Delete goal “{_get(ctx, Goal, a.goal_id, 'goal').title}”"


# ======================= School: delete =======================

class AssignmentIdArgs(ToolArgs):
    assignment_id: int


async def delete_assignment(ctx: ToolContext, a: AssignmentIdArgs) -> dict:
    x = _get(ctx, Assignment, a.assignment_id, "assignment")
    title = x.title
    school_svc.delete_assignment(ctx.db, a.assignment_id)
    return {"deleted_assignment": title}


def describe_delete_assignment(ctx, a: AssignmentIdArgs) -> str:
    x = _get(ctx, Assignment, a.assignment_id, "assignment")
    note = " (from proto_1 only: it stays in Canvas and won't be copied back)" if x.canvas_assignment_id else ""
    return f"Delete “{x.title}” from {x.course_name}{note}"


class CourseIdArgs(ToolArgs):
    course_id: int


async def delete_course(ctx: ToolContext, a: CourseIdArgs) -> dict:
    name = _get(ctx, Course, a.course_id, "course").name
    school_svc.delete_course(ctx.db, a.course_id)
    return {"deleted_course": name}


def describe_delete_course(ctx, a: CourseIdArgs) -> str:
    c = _get(ctx, Course, a.course_id, "course")
    note = " It stays in Canvas and won't be copied back." if c.canvas_course_id else ""
    return f"Delete course “{c.name}” and its {len(c.assignments)} assignment(s) from proto_1 (notes are kept).{note}"


# ======================= notes =======================

class UpdateNoteArgs(ToolArgs):
    note_id: int
    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = Field(default=None, description="Full new Markdown text (replaces the note)")
    append: str | None = Field(default=None, description="Markdown added to the end instead of replacing")
    course_id: int | None = None


async def update_note(ctx: ToolContext, a: UpdateNoteArgs) -> dict:
    n = _get(ctx, Note, a.note_id, "note")
    data = a.model_dump(exclude_unset=True, exclude={"note_id", "append"})
    if a.append:
        data["content"] = (data.get("content", n.content) or "").rstrip() + "\n\n" + a.append
    n = school_svc.update_note(ctx.db, a.note_id, NoteUpdate(**data))
    return {"updated_note": {"id": n.id, "title": n.title}}


def describe_update_note(ctx, a: UpdateNoteArgs) -> str:
    n = _get(ctx, Note, a.note_id, "note")
    parts = []
    if a.title:
        parts.append(f"rename to “{a.title}”")
    if a.content is not None:
        parts.append(f"replace the text ({len(a.content)} characters)")
    if a.append:
        parts.append(f"add {len(a.append)} characters at the end")
    if "course_id" in a.model_fields_set:
        c = ctx.db.get(Course, a.course_id) if a.course_id else None
        parts.append(f"move to {c.name if c else 'no course'}")
    return f"Update note “{n.title}”: " + (", ".join(parts) or "no changes")


class NoteIdArgs(ToolArgs):
    note_id: int


async def delete_note(ctx: ToolContext, a: NoteIdArgs) -> dict:
    title = _get(ctx, Note, a.note_id, "note").title
    school_svc.delete_note(ctx.db, a.note_id)
    return {"deleted_note": title}


def describe_delete_note(ctx, a: NoteIdArgs) -> str:
    return f"Delete note “{_get(ctx, Note, a.note_id, 'note').title}”"


# ======================= local events (proto_1's own calendar) =======================

class UpdateEventArgs(ToolArgs):
    event_id: int = Field(description="event_id from get_schedule")
    title: str | None = Field(default=None, min_length=1, max_length=300)
    start: datetime | None = None
    end: datetime | None = None
    location: str | None = None
    category: str | None = None
    completed: bool | None = None


async def update_event(ctx: ToolContext, a: UpdateEventArgs) -> dict:
    ev = _get(ctx, Event, a.event_id, "event")
    data = a.model_dump(exclude_unset=True, exclude={"event_id"})
    if "start" in data:
        data["start_at"] = data.pop("start")
        if "end" not in data:  # moving keeps the length
            data["end_at"] = data["start_at"] + (ev.end_at - ev.start_at)
    if "end" in data:
        data["end_at"] = data.pop("end")
    ev = schedule_svc.update_event(ctx.db, a.event_id, EventUpdate(**data))
    return {"updated_event": {"id": ev.id, "title": ev.title, "start": ctx.fmt(ev.start_at), "end": ctx.fmt(ev.end_at)}}


def describe_update_event(ctx, a: UpdateEventArgs) -> str:
    return f"Update event “{_get(ctx, Event, a.event_id, 'event').title}”: " + _changes(a, {"event_id"})


class EventIdArgs(ToolArgs):
    event_id: int = Field(description="event_id from get_schedule")


async def delete_event(ctx: ToolContext, a: EventIdArgs) -> dict:
    ev = _get(ctx, Event, a.event_id, "event")
    title = ev.title
    schedule_svc.delete_event(ctx.db, a.event_id)
    return {"deleted_event": title}


def describe_delete_event(ctx, a: EventIdArgs) -> str:
    ev = _get(ctx, Event, a.event_id, "event")
    return f"Delete event “{ev.title}” ({ctx.fmt(ev.start_at)})"


CRUD_TOOLS = [
    Tool("create_habit", "Propose adding a habit to track (user confirms).", CreateHabitArgs, "write", create_habit,
         describe_create_habit),
    Tool("update_habit", "Propose changing a habit (name, frequency, target, pause) (user confirms). Needs habit_id "
         "from get_habit_progress.", UpdateHabitArgs, "write", update_habit, describe_update_habit),
    Tool("delete_habit", "Propose deleting a habit and its history (user confirms).", HabitIdArgs, "write",
         delete_habit, describe_delete_habit, destructive=True),
    Tool("unlog_habit", "Propose removing a habit check-off for a day (user confirms).", UnlogHabitArgs, "write",
         unlog_habit, describe_unlog_habit),
    Tool("get_goals", "The user's goals (targets) with ids, progress and target dates.", NoArgs, "read", get_goals),
    Tool("create_goal", "Propose adding a goal/target (user confirms).", CreateGoalArgs, "write", create_goal,
         describe_create_goal),
    Tool("update_goal", "Propose changing a goal: title, date, progress %, completed (user confirms). Needs goal_id "
         "from get_goals.", UpdateGoalArgs, "write", update_goal, describe_update_goal),
    Tool("delete_goal", "Propose deleting a goal (user confirms).", GoalIdArgs, "write", delete_goal,
         describe_delete_goal, destructive=True),
    Tool("delete_assignment", "Propose deleting a School assignment/exam (user confirms). Never affects Canvas.",
         AssignmentIdArgs, "write", delete_assignment, describe_delete_assignment, destructive=True),
    Tool("delete_course", "Propose deleting a School course and its assignments (user confirms). Never affects "
         "Canvas.", CourseIdArgs, "write", delete_course, describe_delete_course, destructive=True),
    Tool("update_note", "Propose renaming, rewriting, appending to or moving a note (user confirms). Needs note_id "
         "from search_notes.", UpdateNoteArgs, "write", update_note, describe_update_note),
    Tool("delete_note", "Propose deleting a note (user confirms).", NoteIdArgs, "write", delete_note,
         describe_delete_note, destructive=True),
    Tool("update_event", "Propose changing/moving a proto_1 calendar event by event_id (user confirms).",
         UpdateEventArgs, "write", update_event, describe_update_event),
    Tool("delete_event", "Propose deleting a proto_1 calendar event by event_id (user confirms).", EventIdArgs,
         "write", delete_event, describe_delete_event, destructive=True),
]
