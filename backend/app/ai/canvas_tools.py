"""Canvas LMS tools for the assistant. All read-only; they read the local Canvas copy (kept fresh by the sync).

Results are small structured summaries (never raw Canvas JSON): course name, ready-to-quote `when` text, status,
and links. Grades/scores are only included for the owner in a private chat or the Mac app.
"""

from __future__ import annotations

import json

from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import Field

from app.ai.tools import Tool, ToolArgs, ToolContext, ToolError
from app.integrations.canvas.academic import Academic, CanvasNotFound
from app.integrations.canvas.syllabus import TOPICS
from app.services import schedule as schedule_svc
from app.services import scheduling_engine as engine
from app.services import settings as settings_svc
from app.services.common import day_bounds

TopicName = Literal["grading", "exams", "quizzes", "attendance", "late_policy", "objectives", "textbooks",
                    "important_dates", "projects", "contact"]
assert set(TopicName.__args__) == set(TOPICS)


def _ac(ctx: ToolContext) -> Academic:
    return Academic(ctx.db, ctx.tz, include_grades=ctx.principal.private)


BUDGET = 5500  # the agent sends at most 6000 characters of a tool result to the model; stay under it
_LIST_KEYS = ("assignments", "items", "exams", "matches", "courses", "class_meetings", "days",
              "also_mentioned_in_syllabuses", "matching_passages")


def fit(result: dict, budget: int = BUDGET) -> dict:
    """Shorten long lists (from the end: the latest/least urgent items) until the JSON fits the budget, and say
    how many were left out, so the model never gets cut-off JSON or silently partial data."""
    def size() -> int:
        return len(json.dumps(result, default=str))
    if size() <= budget:
        return result
    for key in ("description", "text"):  # long free text first
        for holder in [result, *(v for v in result.values() if isinstance(v, dict))]:
            if isinstance(holder.get(key), str) and len(holder[key]) > 1500:
                holder[key] = holder[key][:1500] + " …"
                holder["truncated"] = True
    for key in _LIST_KEYS:
        items = result.get(key)
        if not isinstance(items, list):
            continue
        dropped = 0
        while items and size() > budget:
            items.pop()
            dropped += 1
        if dropped:
            result[f"{key}_omitted"] = dropped
            result["note_on_length"] = ("Only the first items are shown. Ask for a shorter period or one course "
                                        "to see the rest.")
        if size() <= budget:
            break
    return result


def _wrap(fn):
    async def run(ctx: ToolContext, a):
        try:
            return fit(fn(ctx, a))
        except CanvasNotFound as e:
            raise ToolError(str(e))
    return run


class CanvasCoursesArgs(ToolArgs):
    course: str | None = Field(default=None, description="Course name/code for one course's details (instructor, "
                                                         "dates, next deadlines); omit to list all courses")
    include_archived: bool = False


def canvas_courses(ctx: ToolContext, a: CanvasCoursesArgs) -> dict:
    ac = _ac(ctx)
    return ac.get_course_details(a.course) if a.course else ac.get_all_courses(a.include_archived)


class CanvasAssignmentsArgs(ToolArgs):
    filter: Literal["upcoming", "overdue", "all", "not_submitted", "search"] = Field(
        default="upcoming", description="upcoming = due within `days`; not_submitted = open work in any period")
    days: int = Field(default=7, ge=1, le=120, description="For upcoming: 1 = today+tomorrow window, 7 = a week")
    course: str | None = Field(default=None, description="Limit to one course (name or code)")
    search: str | None = Field(default=None, description="For filter=search: words from the assignment name")
    include_submitted: bool = Field(default=False, description="For upcoming: also list work already submitted")


def canvas_assignments(ctx: ToolContext, a: CanvasAssignmentsArgs) -> dict:
    """Canvas work plus the assignments the user added by hand on the School page: one list, nothing twice."""
    try:
        out = _canvas_assignments(ctx, a)
    except CanvasNotFound:
        if not a.course or not _school_course_exists(ctx, a.course):
            raise
        out = {"assignments": [], "count": 0, "note": f"'{a.course}' is a School course that isn't in Canvas."}
    out = _with_school_items(ctx, a, out)
    if a.filter == "search" and not out.get("matches"):
        raise ToolError(f"No assignment matches '{a.search}' in Canvas or on the School page.")
    return out


def _school_course_exists(ctx: ToolContext, name: str) -> bool:
    from sqlalchemy import select
    from app.db.models import Course
    words = [w[:5] for w in name.lower().split() if len(w) >= 3]
    return any(words and all(w in c.name.lower() for w in words) for c in ctx.db.scalars(select(Course)))


def _with_school_items(ctx: ToolContext, a: CanvasAssignmentsArgs, out: dict) -> dict:
    from sqlalchemy import select
    from app.db.models import Assignment
    key = "matches" if "matches" in out else "assignments"
    rows = out.get(key) or []
    school = list(ctx.db.scalars(select(Assignment)))
    by_canvas = {x.canvas_assignment_id: x.id for x in school if x.canvas_assignment_id}
    for r in rows:
        if r.get("assignment_id") in by_canvas:
            r["school_id"] = by_canvas[r["assignment_id"]]  # use with update_assignment to edit the School copy
    ac = _ac(ctx)
    now = ac.now
    until = now + timedelta(days=a.days)
    course_words = [w for w in (a.course or "").lower().split() if len(w) >= 3]
    words = [w[:5] for w in (a.search or "").lower().split() if len(w) >= 2]
    own = []
    for x in school:
        if x.canvas_assignment_id or (x.course and x.course.archived):
            continue
        cname = x.course_name or ""
        if course_words and not any(w[:5] in cname.lower() for w in course_words):
            continue
        status = ("done" if x.completed else "overdue" if x.due_at and x.due_at < now else
                  "no_due_date" if x.due_at is None else "unsubmitted")
        keep = {"upcoming": x.due_at is not None and now <= x.due_at <= until and (a.include_submitted or not x.completed),
                "overdue": status == "overdue", "not_submitted": status in ("unsubmitted", "overdue", "no_due_date"),
                "all": True, "search": bool(words) and all(w in x.title.lower() for w in words)}[a.filter]
        if keep:
            own.append((x.due_at, {"school_id": x.id, "course": cname, "name": x.title, "type": x.kind,
                                   "due": ac.when(x.due_at) or "no due date", "due_relative": ac.relative(x.due_at),
                                   "status": {"done": "done", "overdue": "overdue (not done)", "no_due_date":
                                              "no due date", "unsubmitted": "not done yet"}[status],
                                   "status_code": status, "priority": x.priority.value,
                                   "source": "School page (added by you, not in Canvas)"}))
    if own:
        from app.db.models import CanvasAssignment
        due = {c.id: c.due_at for c in ctx.db.scalars(select(CanvasAssignment).where(
            CanvasAssignment.id.in_([r["assignment_id"] for r in rows if "assignment_id" in r])))}
        combined = [(due.get(r.get("assignment_id")), r) for r in rows] + \
                   [(d, {k: v for k, v in r.items() if v is not None}) for d, r in own]
        far = datetime.max.replace(tzinfo=now.tzinfo)
        combined.sort(key=lambda x: (x[0] is None, x[0] or far))  # by due date, undated last
        out[key] = [r for _, r in combined]
        if "count" in out:
            out["count"] = out["count"] + len(own)
        if "per_course" in out:
            for _, r in own:
                out["per_course"][r["course"]] = out["per_course"].get(r["course"], 0) + 1
            out["per_course"] = dict(sorted(out["per_course"].items(), key=lambda kv: -kv[1]))
    return out


def _canvas_assignments(ctx: ToolContext, a: CanvasAssignmentsArgs) -> dict:
    ac = _ac(ctx)
    if a.filter == "upcoming":
        return ac.get_upcoming_assignments(a.days, a.course, a.include_submitted)
    if a.filter == "overdue":
        out = ac.get_overdue_assignments()
    elif a.filter == "search":
        if not a.search:
            raise ToolError("Give search words for filter=search")
        rows = ac.find_assignment(a.search, a.course)
        return {"matches": [ac.assignment_row(r, detail=len(rows) == 1) for r in rows], **ac.synced()}
    elif a.filter == "not_submitted":
        rows = [r for r in ac.get_all_assignments()["assignments"]
                if r["status_code"] in ("unsubmitted", "overdue", "no_due_date")]
        out = {"assignments": rows, "count": len(rows), **ac.synced()}
    else:
        out = ac.get_course_assignments(a.course) if a.course else ac.get_all_assignments()
    if a.course and a.filter in ("overdue", "not_submitted"):
        c = ac.find_course(a.course)
        out["assignments"] = [r for r in out["assignments"] if r["course_id"] == c.id]
        out["count"] = len(out["assignments"])
    return out  # long lists are shortened (and the omission reported) by fit()


class CanvasCalendarArgs(ToolArgs):
    view: Literal["range", "today", "exams", "class_meetings"] = "range"
    start_date: date | None = Field(default=None, description="For range: default today")
    days: int = Field(default=7, ge=1, le=60, description="For range: number of days")


def canvas_calendar(ctx: ToolContext, a: CanvasCalendarArgs) -> dict:
    ac = _ac(ctx)
    if a.view == "today":
        return ac.get_academic_events_today()
    if a.view == "exams":
        return ac.get_exam_schedule()
    if a.view == "class_meetings":
        return ac.get_academic_schedule()
    start = a.start_date or ctx.today
    return ac.get_canvas_calendar(start, start + timedelta(days=a.days - 1))


class CanvasSyllabusArgs(ToolArgs):
    course: str = Field(description="Course name or code")
    topic: TopicName | None = Field(default=None, description="Section to look up")
    question: str | None = Field(default=None, description="Words to find in the syllabus, e.g. 'missed exam'")
    full_text: bool = Field(default=False, description="Whole syllabus text, only for summaries")


def canvas_syllabus(ctx: ToolContext, a: CanvasSyllabusArgs) -> dict:
    return _ac(ctx).get_course_syllabus(a.course, topic=a.topic, question=a.question, full_text=a.full_text)


class WorkloadArgs(ToolArgs):
    start_date: date | None = Field(default=None, description="Default today")
    days: int = Field(default=7, ge=1, le=14)


async def academic_workload(ctx: ToolContext, a: WorkloadArgs) -> dict:
    """Canvas deadlines/exams per day next to the user's calendar load and free time (Google + local + classes)."""
    from app.ai.calendar_tools import _fresh
    await _fresh(ctx)
    ac = _ac(ctx)
    start = a.start_date or ctx.today
    deadlines = ac.deadlines_by_day(start, a.days)
    busy_view = engine.analyze(ctx.db, start, a.days)
    prefs = settings_svc.get_scheduling(ctx.db)
    days = []
    for d in busy_view["days"]:
        due = deadlines.get(d["date"], [])
        s, e = day_bounds(date.fromisoformat(d["date"]), ctx.tz)
        canvas_busy = ac.timed_events(s, e)
        calendar_items = [i for i in schedule_svc.get_schedule(ctx.db, s, e, ctx.tz)
                          if schedule_svc.is_busy(i) and i.kind != "canvas"]  # Canvas vs your other plans only
        clashes = [f"Canvas “{title}” ({cs.astimezone(ctx.tz):%H:%M}) overlaps “{i.title}” "
                   f"({i.start_at.astimezone(ctx.tz):%H:%M}–{i.end_at.astimezone(ctx.tz):%H:%M})"
                   for cs, ce, title in canvas_busy for i in calendar_items
                   if cs < i.end_at and i.start_at < ce and i.title.strip().lower() != title.strip().lower()]
        load = len(due) + (1 if d["busy_minutes"] >= 360 else 0)
        days.append({
            "date": d["date"], "weekday": d["weekday"],
            "deadlines_and_exams": [f"{x.get('course')}: {x.get('name') or x.get('title')} — {x.get('due') or x.get('when')}"
                                    for x in due],
            "calendar_busy_hours": round(d["busy_minutes"] / 60, 1),
            "free_hours_in_working_time": round(d["free_minutes"] / 60, 1),
            "longest_free_block": d["longest_free"],
            "canvas_timed_events": [f"{cs.astimezone(ctx.tz):%H:%M}–{ce.astimezone(ctx.tz):%H:%M} {t}"
                                    for cs, ce, t in canvas_busy],
            **({"conflicts": clashes} if clashes else {}),
            "load": "heavy" if load >= 3 or (due and d["free_minutes"] < 90) else ("medium" if load >= 1 else "light"),
        })
    heavy = [f"{x['weekday']} {x['date']}" for x in days if x["load"] == "heavy"]
    return {"days": days, "heavy_days": heavy,
            "total_deadlines": sum(len(v) for v in deadlines.values()),
            "total_free_hours": busy_view["total_free_hours"], "working_hours": busy_view["working_hours"],
            "calendar_source": "Google Calendar + proto_1 schedule" if ctx.gcal is not None and getattr(
                ctx.gcal.auth, "connected", False) else "proto_1 schedule only (Google Calendar not connected)",
            "how_to_schedule_study": "Use find_available_slots (activity='study') for study sessions; propose events "
                                     "only after the user picks. Never add Canvas items to the calendar unasked.",
            **ac.synced()}


async def academic_workload_fitted(ctx: ToolContext, a: WorkloadArgs) -> dict:
    try:
        return fit(await academic_workload(ctx, a))
    except CanvasNotFound as e:
        raise ToolError(str(e))


CANVAS_TOOLS = [
    Tool("canvas_courses", "Canvas: the user's university courses (or one course's instructor, dates, next "
         "deadlines).", CanvasCoursesArgs, "read", _wrap(canvas_courses), needs_canvas=True),
    Tool("canvas_assignments", "Canvas: assignments and deadlines (upcoming, overdue, not submitted, by course, "
         "search by name) with due dates and submission status.", CanvasAssignmentsArgs, "read",
         _wrap(canvas_assignments), needs_canvas=True),
    Tool("canvas_calendar", "Canvas calendar: academic events and deadlines for a date range, today, the exam "
         "schedule, or class meeting times.", CanvasCalendarArgs, "read", _wrap(canvas_calendar), needs_canvas=True),
    Tool("canvas_syllabus", "Canvas: look something up in a course syllabus (grading, exams, late policy, "
         "attendance, textbooks, contact, …) with verbatim excerpts.", CanvasSyllabusArgs, "read",
         _wrap(canvas_syllabus), needs_canvas=True),
    Tool("academic_workload", "Canvas deadlines and exams per day next to calendar busy/free time: heavy days, "
         "conflicts, available study time.", WorkloadArgs, "read", academic_workload_fitted, needs_canvas=True),
]
CANVAS_TOOL_NAMES = {t.name for t in CANVAS_TOOLS}
