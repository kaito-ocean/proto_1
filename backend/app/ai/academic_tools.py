"""Assistant tools for the Academic Intelligence System. Each module adds its tools to ACADEMIC_TOOLS and its
permission classification to ACADEMIC_PERMISSIONS (registered in app.ai.tools). Read tools return small structured
results; anything that changes data is a write tool (the user confirms)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.academic import context as actx
from app.academic import manager
from app.ai.tools import Tool, ToolArgs, ToolContext, ToolError
from app.security.rbac import Category, Perm

ACADEMIC_TOOLS: list[Tool] = []
ACADEMIC_PERMISSIONS: dict = {}
R, A, W = Perm.OWNER_READ, Perm.AUTHORIZED_READ, Perm.OWNER_WRITE


def register(tool: Tool, perm: Perm, category: Category | None = None) -> Tool:
    ACADEMIC_TOOLS.append(tool)
    ACADEMIC_PERMISSIONS[tool.name] = (perm, category)
    return tool


BUDGET = 5500  # the agent passes at most 6000 characters of a tool result to the model


def fit(result, budget: int = BUDGET):
    """Shorten the longest lists (from the end) until the JSON fits, and say how much was left out."""
    import json
    if not isinstance(result, dict):
        return result

    def size():
        return len(json.dumps(result, default=str))
    guard = 0
    while size() > budget and guard < 500:
        guard += 1
        lists = [(result, k) for k, v in result.items() if isinstance(v, list) and v]
        lists += [(v, k2) for v in result.values() if isinstance(v, dict)
                  for k2, v2 in v.items() if isinstance(v2, list) and v2]
        if not lists:
            for k, v in result.items():  # long text last
                if isinstance(v, str) and len(v) > 1500:
                    result[k] = v[:1500] + " …"
            break
        holder, key = max(lists, key=lambda hk: len(json.dumps(hk[0][hk[1]], default=str)))
        holder[key].pop()
        holder[f"{key}_omitted"] = holder.get(f"{key}_omitted", 0) + 1
        result["note_on_length"] = "Shortened to fit; ask for a narrower range for the rest."
    return result


def safe(fn):
    """Turn module errors (unknown course, model unavailable …) into messages the model can act on, and keep results
    under the size the model receives."""
    async def run(ctx: ToolContext, a):
        from app.academic.llm import ModelUnavailable
        try:
            out = fn(ctx, a)
            if hasattr(out, "__await__"):
                out = await out
            return fit(out)
        except (actx.CourseNotFound, ModelUnavailable, LookupError) as e:
            raise ToolError(str(e))
    run.__name__ = fn.__name__
    return run


# ---------- Phase 1: overview ----------

class StatusArgs(ToolArgs):
    view: Literal["status", "today", "tomorrow", "week"] = Field(
        default="status", description="status = whole picture; today/tomorrow = that day; week = deadlines by day")


def academic_overview(ctx: ToolContext, a: StatusArgs) -> dict:
    if a.view == "today":
        return manager.day_view(ctx.db, ctx.tz)
    if a.view == "tomorrow":
        return manager.day_view(ctx.db, ctx.tz, 1)
    if a.view == "week":
        return manager.week_view(ctx.db, ctx.tz)
    return manager.status(ctx.db, ctx.tz)


class CourseArgs(ToolArgs):
    course: str = Field(description="Course name (or part of it)")


def academic_course(ctx: ToolContext, a: CourseArgs) -> dict:
    return manager.course_info(ctx.db, a.course, ctx.tz)


register(Tool("academic_overview", "Academic picture: overall status (workload, overdue, exams, flashcards due, "
              "study hours), today's or tomorrow's classes/deadlines/study sessions, or the week's deadlines.",
              StatusArgs, "read", safe(academic_overview)), A, Category.ACADEMICS)
register(Tool("academic_course", "Everything about one course: upcoming and overdue work with progress, next exam, "
              "syllabus facts, documents, flashcards due.", CourseArgs, "read", safe(academic_course)),
         A, Category.ACADEMICS)



# ---------- Phase 2: syllabus intelligence ----------

from app.academic import syllabus_facts as sf  # noqa: E402

SyllabusCategory = Literal["grading", "exam_date", "late_policy", "attendance", "integrity", "textbooks", "contact",
                           "office_hours", "objectives", "quizzes", "projects", "important_dates",
                           "assignment_policy", "description"]


class FactsArgs(ToolArgs):
    course: str | None = Field(default=None, description="One course; omit for all courses")
    category: SyllabusCategory | None = None


def syllabus_facts(ctx: ToolContext, a: FactsArgs) -> dict:
    cid = actx.find_course(ctx.db, a.course).id if a.course else None
    rows = sf.facts_for(ctx.db, cid, a.category)
    return {"facts": [sf.fact_out(f, n) for f, n in rows[:40]], "count": len(rows),
            "rule": "Facts marked verified=false were extracted automatically and may be wrong; say so. Quote the "
                    "'quote' text when citing. If a fact isn't listed, the syllabus doesn't state it (as far as "
                    "sudoAI found)."}


class CompareArgs(ToolArgs):
    category: SyllabusCategory
    keyword: str | None = Field(default=None, description="e.g. 'homework' to compare that grading component")


def syllabus_compare(ctx: ToolContext, a: CompareArgs) -> dict:
    return sf.compare(ctx.db, a.category, a.keyword)


def syllabus_conflicts(ctx: ToolContext, a) -> dict:
    c = sf.conflicts(ctx.db)
    return {"conflicts": c, "count": len(c)}


async def syllabus_deep_read(ctx: ToolContext, a: CourseArgs) -> dict:
    from app.db.models import AcademicDocument, CanvasSyllabus
    c = actx.find_course(ctx.db, a.course)
    texts = []
    if c.canvas_course_id:
        s = ctx.db.get(CanvasSyllabus, c.canvas_course_id)
        if s and s.text:
            texts.append(("Canvas syllabus page" if s.source != "file" else f"Canvas syllabus ({s.file_name})", s.text))
    for d in ctx.db.scalars(select(AcademicDocument).where(AcademicDocument.course_id == c.id,
                                                           AcademicDocument.category == "syllabus",
                                                           AcademicDocument.status == "indexed")):
        texts.append((d.filename, "\n".join(ch.text for ch in d.chunks)))
    if not texts:
        raise ToolError(f"No syllabus text for {c.name}. Sync Canvas or upload the syllabus as a document.")
    results = [await sf.ai_facts(ctx.db, c, t, src) for src, t in texts]
    return {"course": c.name, "results": results,
            "note": "AI-read facts are unverified; quotes were checked against the syllabus text."}


class CorrectFactArgs(ToolArgs):
    fact_id: int
    value: str | None = None
    percent: float | None = Field(default=None, ge=0, le=100)
    date: str | None = Field(default=None, description="YYYY-MM-DD")
    verify_only: bool = Field(default=False, description="true = the fact is right as it is; mark it verified")


def correct_syllabus_fact(ctx: ToolContext, a: CorrectFactArgs) -> dict:
    f = sf.correct(ctx.db, a.fact_id, value=a.value, percent=a.percent, date_iso=a.date, verify_only=a.verify_only)
    return {"updated_fact": sf.fact_out(f)}


def describe_correct_fact(ctx: ToolContext, a: CorrectFactArgs) -> str:
    from app.db.models import SyllabusFact
    f = ctx.db.get(SyllabusFact, a.fact_id)
    if f is None:
        raise ToolError(f"No syllabus fact {a.fact_id}")
    if a.verify_only:
        return f"Mark syllabus fact as checked: {f.value[:120]}"
    parts = [x for x in (a.value and f"text → {a.value[:80]}", a.percent is not None and f"{a.percent:g}%",
                         a.date and f"date → {a.date}") if x]
    return f"Correct syllabus fact ({f.category}, {f.label or ''}): " + ", ".join(parts)


from app.ai.tools import NoArgs  # noqa: E402
from sqlalchemy import select  # noqa: E402

register(Tool("syllabus_facts", "Structured syllabus facts (grading weights, exam dates, policies, textbooks, "
              "contact, office hours…) with source, section, quote and whether they were verified.", FactsArgs,
              "read", safe(syllabus_facts)), A, Category.ACADEMICS)
register(Tool("syllabus_compare", "Compare one syllabus category across all courses (e.g. every late policy, "
              "homework weight per course, all exam dates).", CompareArgs, "read", safe(syllabus_compare)),
         A, Category.ACADEMICS)
register(Tool("syllabus_conflicts", "Syllabus exam dates that disagree with Canvas.", NoArgs, "read",
              safe(syllabus_conflicts)), A, Category.ACADEMICS)
register(Tool("syllabus_deep_read", "Have the AI read a course syllabus thoroughly to find facts the automatic "
              "reader missed (slow; quotes are checked).", CourseArgs, "read", safe(syllabus_deep_read)), R, None)
register(Tool("correct_syllabus_fact", "Propose correcting or confirming a syllabus fact by fact_id (user confirms).",
              CorrectFactArgs, "write", safe(correct_syllabus_fact), describe_correct_fact), W, None)



# ---------- Phase 3: assignment breakdown and progress ----------

from app.academic import breakdown as bd  # noqa: E402
from app.db.models import Assignment, Milestone  # noqa: E402


class AssignmentArgs(ToolArgs):
    assignment: str = Field(description="Assignment name (or part of it) or its assignment_id")
    course: str | None = Field(default=None, description="Course, if the name is ambiguous")


def _assignment(ctx: ToolContext, a) -> Assignment:
    return bd.find_assignment(ctx.db, a.assignment, a.course)


def assignment_details(ctx: ToolContext, a: AssignmentArgs) -> dict:
    return bd.analyze(ctx.db, _assignment(ctx, a), ctx.tz)


async def break_down_assignment(ctx: ToolContext, a: AssignmentArgs) -> dict:
    return await bd.draft(ctx.db, _assignment(ctx, a), ctx.tz)


class DraftArgs(ToolArgs):
    draft_id: str


def save_assignment_steps(ctx: ToolContext, a: DraftArgs) -> dict:
    rows = bd.save(ctx.db, a.draft_id)
    return {"saved_steps": [m.title for m in rows]}


def describe_save_steps(ctx: ToolContext, a: DraftArgs) -> str:
    d = bd.get_draft(ctx.db, a.draft_id)
    x = ctx.db.get(Assignment, d["assignment_id"])
    steps = "; ".join(f"{i + 1}. {s['title']} ({s['minutes']} min)" for i, s in enumerate(d["steps"]))
    return f"Save {len(d['steps'])} steps for “{x.title}”: {steps}"[:500]


class ProgressArgs(ToolArgs):
    assignment: str | None = Field(default=None, description="Assignment name or id")
    step: str | None = Field(default=None, description="Words from the step, e.g. 'research section'")
    milestone_id: int | None = None
    done: bool = True


def _step(ctx: ToolContext, a: ProgressArgs) -> Milestone:
    if a.milestone_id:
        m = ctx.db.get(Milestone, a.milestone_id)
        if m is None:
            raise ToolError(f"No step {a.milestone_id}")
        return m
    if not a.assignment or not a.step:
        raise ToolError("Give milestone_id, or the assignment and words from the step")
    return bd.find_step(bd.find_assignment(ctx.db, a.assignment), a.step)


def update_assignment_progress(ctx: ToolContext, a: ProgressArgs) -> dict:
    return bd.set_done(ctx.db, _step(ctx, a), a.done)


def describe_progress(ctx: ToolContext, a: ProgressArgs) -> str:
    m = _step(ctx, a)
    return f"Mark step “{m.title}” of “{m.assignment.title}” as {'done' if a.done else 'not done'}"


class EditStepArgs(ToolArgs):
    milestone_id: int
    title: str | None = None
    minutes: int | None = Field(default=None, ge=5, le=900)
    due: datetime | None = None


def edit_assignment_step(ctx: ToolContext, a: EditStepArgs) -> dict:
    m = ctx.db.get(Milestone, a.milestone_id)
    if m is None:
        raise ToolError(f"No step {a.milestone_id}")
    if a.title:
        m.title = a.title[:300]
    if a.minutes:
        m.minutes = a.minutes
    if a.due:
        m.due_at = a.due
    m.source = "manual"
    ctx.db.commit()
    return {"updated_step": bd.step_out(m, ctx.tz)}


def describe_edit_step(ctx: ToolContext, a: EditStepArgs) -> str:
    m = ctx.db.get(Milestone, a.milestone_id)
    if m is None:
        raise ToolError(f"No step {a.milestone_id}")
    parts = [x for x in (a.title and f"title → {a.title}", a.minutes and f"{a.minutes} min",
                         a.due and f"due {ctx.fmt(a.due)}") if x]
    return f"Change step “{m.title}”: " + ", ".join(parts)


class AddStepArgs(ToolArgs):
    assignment: str
    title: str = Field(min_length=1, max_length=300)
    minutes: int = Field(default=30, ge=5, le=900)
    after_step: int | None = Field(default=None, description="Step number to insert after; omit = at the end")


def add_assignment_step(ctx: ToolContext, a: AddStepArgs) -> dict:
    x = bd.find_assignment(ctx.db, a.assignment)
    steps = list(x.milestones)
    pos = len(steps) if a.after_step is None else max(0, min(a.after_step, len(steps)))
    for m in steps[pos:]:
        m.ordinal += 1
    m = Milestone(assignment_id=x.id, ordinal=pos, title=a.title, minutes=a.minutes, source="manual",
                  due_at=steps[pos - 1].due_at if pos and steps[pos - 1].due_at else x.due_at)
    ctx.db.add(m)
    ctx.db.commit()
    return {"added_step": bd.step_out(m, ctx.tz)}


def describe_add_step(ctx: ToolContext, a: AddStepArgs) -> str:
    x = bd.find_assignment(ctx.db, a.assignment)
    return f"Add step “{a.title}” ({a.minutes} min) to “{x.title}”" + (
        f" after step {a.after_step}" if a.after_step else "")


class StepIdArgs(ToolArgs):
    milestone_id: int


def remove_assignment_step(ctx: ToolContext, a: StepIdArgs) -> dict:
    m = ctx.db.get(Milestone, a.milestone_id)
    if m is None:
        raise ToolError(f"No step {a.milestone_id}")
    x, title = m.assignment, m.title
    ctx.db.delete(m)
    ctx.db.flush()
    for i, s in enumerate(sorted(x.milestones, key=lambda s: s.ordinal)):
        s.ordinal = i
    ctx.db.commit()
    return {"removed_step": title}


def describe_remove_step(ctx: ToolContext, a: StepIdArgs) -> str:
    m = ctx.db.get(Milestone, a.milestone_id)
    if m is None:
        raise ToolError(f"No step {a.milestone_id}")
    return f"Remove step “{m.title}” from “{m.assignment.title}”"


class ReorderArgs(ToolArgs):
    assignment: str
    order: list[int] = Field(description="milestone_ids in the new order")


def reorder_assignment_steps(ctx: ToolContext, a: ReorderArgs) -> dict:
    x = bd.find_assignment(ctx.db, a.assignment)
    ids = [m.id for m in x.milestones]
    if sorted(ids) != sorted(a.order):
        raise ToolError("Give every step's milestone_id exactly once: " + ", ".join(map(str, ids)))
    by_id = {m.id: m for m in x.milestones}
    for i, mid in enumerate(a.order):
        by_id[mid].ordinal = i
    ctx.db.commit()
    return {"order": [by_id[i].title for i in a.order]}


def describe_reorder(ctx: ToolContext, a: ReorderArgs) -> str:
    x = bd.find_assignment(ctx.db, a.assignment)
    by_id = {m.id: m.title for m in x.milestones}
    return f"Reorder steps of “{x.title}”: " + " → ".join(by_id.get(i, str(i)) for i in a.order)


class EstimateArgs(ToolArgs):
    assignment: str
    hours: float | None = Field(default=None, gt=0, le=200, description="Your estimate of the total work")
    difficulty: int | None = Field(default=None, ge=1, le=5, description="1 easy … 5 hard")


def set_assignment_estimate(ctx: ToolContext, a: EstimateArgs) -> dict:
    x = bd.find_assignment(ctx.db, a.assignment)
    if a.hours:
        x.estimate_minutes = int(a.hours * 60)
    if a.difficulty:
        x.difficulty = a.difficulty
    ctx.db.commit()
    return {"assignment": x.title, "estimated_work": bd.estimate(ctx.db, x)[0], "difficulty": x.difficulty}


def describe_estimate(ctx: ToolContext, a: EstimateArgs) -> str:
    x = bd.find_assignment(ctx.db, a.assignment)
    parts = [x for x in (a.hours and f"{a.hours:g} h of work", a.difficulty and f"difficulty {a.difficulty}/5") if x]
    return f"Set “{x.title}”: " + ", ".join(parts)


def remaining_workload(ctx: ToolContext, a) -> dict:
    return bd.workload(ctx.db, ctx.tz)



register(Tool("assignment_details", "One assignment: instructions, rubric, submission format, points, due date, "
              "estimated work, steps and progress, what's behind schedule.", AssignmentArgs, "read",
              safe(assignment_details)), A, Category.ACADEMICS)
register(Tool("break_down_assignment", "Draft concrete steps for an assignment from its real instructions "
              "(shown first; save with save_assignment_steps after the user agrees).", AssignmentArgs, "read",
              safe(break_down_assignment)), R, None)
register(Tool("save_assignment_steps", "Propose saving a breakdown draft as the assignment's steps (user confirms).",
              DraftArgs, "write", safe(save_assignment_steps), describe_save_steps), W, None)
register(Tool("update_assignment_progress", "Propose marking a step of an assignment done (or not done), e.g. "
              "'I finished the research section' (user confirms).", ProgressArgs, "write",
              safe(update_assignment_progress), describe_progress), W, None)
register(Tool("edit_assignment_step", "Propose changing a step's title, minutes or deadline (user confirms).",
              EditStepArgs, "write", safe(edit_assignment_step), describe_edit_step), W, None)
register(Tool("add_assignment_step", "Propose adding a step to an assignment (user confirms).", AddStepArgs,
              "write", safe(add_assignment_step), describe_add_step), W, None)
register(Tool("remove_assignment_step", "Propose removing a step (user confirms).", StepIdArgs, "write",
              safe(remove_assignment_step), describe_remove_step, destructive=True), W, None)
register(Tool("reorder_assignment_steps", "Propose a new order for an assignment's steps (user confirms).",
              ReorderArgs, "write", safe(reorder_assignment_steps), describe_reorder), W, None)
register(Tool("set_assignment_estimate", "Propose setting your own time estimate and/or difficulty for an "
              "assignment (user confirms).", EstimateArgs, "write", safe(set_assignment_estimate), describe_estimate),
         W, None)
register(Tool("remaining_workload", "How much work is left across open assignments, and what is behind schedule.",
              NoArgs, "read", safe(remaining_workload)), A, Category.ACADEMICS)



# ---------- Phase 4: smart study planner ----------

from datetime import date, timedelta  # noqa: E402

from app.academic import planner as pl  # noqa: E402
from app.academic import priority as prio  # noqa: E402
from app.db.models import Course, StudySession, utcnow  # noqa: E402


class PrioritiesArgs(ToolArgs):
    days: int = Field(default=14, ge=1, le=60, description="Look this many days ahead")


def study_priorities(ctx: ToolContext, a: PrioritiesArgs) -> dict:
    rows = [prio.explain(x, ctx.tz) for x in prio.score_all(ctx.db, horizon_days=a.days)]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r["title"])
    return {"ranked": rows[:15], "groups": groups,
            "how": "score 0-100 from deadline, grade weight, work left vs time left, difficulty, progress and course "
                   "importance (weights in Settings → Academics). Explain using 'why'."}


def _google(ctx: ToolContext):
    return ctx.gcal if ctx.gcal is not None and getattr(ctx.gcal.auth, "connected", False) else None


class PlanArgs(ToolArgs):
    days: int = Field(default=7, ge=1, le=21, description="1 = today only, 7 = a week")
    start_date: date | None = Field(default=None, description="Default today")
    hours_today: float | None = Field(default=None, gt=0, le=14, description="If the user said how long they have today")


async def plan_study(ctx: ToolContext, a: PlanArgs) -> dict:
    plan = await pl.build(ctx.db, _google(ctx), ctx.tz, start=a.start_date, days=a.days, hours_today=a.hours_today)
    pid = pl.save_proposal(ctx.db, plan)
    rows = pl.proposal(ctx.db, pid) if plan["sessions"] else []
    return {"plan_id": pid if rows else None, "window": plan["window"],
            "sessions": [pl.session_out(r, ctx.tz) for r in rows][:30], "session_count": len(rows),
            "study_hours": round(sum((r.end_at - r.start_at).total_seconds() for r in rows) / 3600, 1),
            "not_enough_time": plan["shortfalls"], "top_priorities": plan["priorities"][:5],
            "next": ("Present the sessions grouped by day with the main reason. Nothing is in the calendar yet: if the "
                     "user agrees, call schedule_study_plan with this plan_id (or only some session_ids).")
            if rows else "No free time or no open work in this window; say so."}


class SchedulePlanArgs(ToolArgs):
    plan_id: str
    session_ids: list[int] | None = Field(default=None, description="Only these sessions; omit = all")


async def schedule_study_plan(ctx: ToolContext, a: SchedulePlanArgs) -> dict:
    return await pl.schedule(ctx.db, a.plan_id, ctx.gcal, ctx.gsync, a.session_ids)


def describe_schedule_plan(ctx: ToolContext, a: SchedulePlanArgs) -> str:
    rows = [r for r in pl.proposal(ctx.db, a.plan_id) if not a.session_ids or r.id in a.session_ids]
    where = "Google Calendar" if _google(ctx) else "your sudoAI calendar"
    first = "; ".join(f"{r.start_at.astimezone(ctx.tz):%a %H:%M} {r.title}" for r in rows[:4])
    return f"Add {len(rows)} study sessions to {where} (existing events untouched): {first}" + (
        " …" if len(rows) > 4 else "")


async def replan_study(ctx: ToolContext, a: PlanArgs) -> dict:
    missed = pl.mark_missed(ctx.db)
    stale = pl.stale_future_sessions(ctx.db)
    out = await plan_study(ctx, a)
    return {"missed_sessions": missed,
            "sessions_for_finished_work": [pl.session_out(r, ctx.tz) for r in stale],
            **out, "replan_note": "Missed sessions were marked; their work is in the new proposal. Sessions for "
                                  "finished work can be removed with remove_study_session (user confirms)."}


class SessionIdArgs(ToolArgs):
    session_id: int


async def remove_study_session(ctx: ToolContext, a: SessionIdArgs) -> dict:
    return {"removed": await pl.unschedule(ctx.db, a.session_id, ctx.gcal)}


def describe_remove_session(ctx: ToolContext, a: SessionIdArgs) -> str:
    r = ctx.db.get(StudySession, a.session_id)
    if r is None:
        raise ToolError(f"No study session {a.session_id}")
    return f"Remove study session “{r.title}” ({r.start_at.astimezone(ctx.tz):%a %b %-d %H:%M}) and its calendar event"


class LogStudyArgs(ToolArgs):
    minutes: int = Field(ge=5, le=720)
    assignment: str | None = Field(default=None, description="What was studied (assignment name)")
    session_id: int | None = Field(default=None, description="A planned session that was done")


def log_study_time(ctx: ToolContext, a: LogStudyArgs) -> dict:
    aid = bd.find_assignment(ctx.db, a.assignment, include_done=True).id if a.assignment else None
    r = pl.log_study(ctx.db, session_id=a.session_id, assignment_id=aid, minutes=a.minutes)
    return {"logged": r.title, "minutes": a.minutes}


def describe_log_study(ctx: ToolContext, a: LogStudyArgs) -> str:
    what = a.assignment or (ctx.db.get(StudySession, a.session_id).title if a.session_id and
                            ctx.db.get(StudySession, a.session_id) else "study")
    return f"Log {a.minutes} min of study: {what}"


class HoursArgs(ToolArgs):
    hours: float = Field(gt=0, le=14)


def what_to_study(ctx: ToolContext, a: HoursArgs) -> dict:
    return pl.suggest_now(ctx.db, ctx.tz, a.hours)


class DaysArgs(ToolArgs):
    days: int = Field(default=7, ge=1, le=90)


def study_time_report(ctx: ToolContext, a: DaysArgs) -> dict:
    now = utcnow()
    rows = list(ctx.db.scalars(select(StudySession).where(StudySession.start_at >= now - timedelta(days=a.days),
                                                          StudySession.start_at <= now)))
    by_course: dict[str, float] = {}
    for r in rows:
        if r.status == "done":
            name = r.course_id and ctx.db.get(Course, r.course_id)
            key = name.name if name else "Other"
            by_course[key] = by_course.get(key, 0) + (r.minutes_done or (r.end_at - r.start_at).seconds // 60) / 60
    done = sum(1 for r in rows if r.status == "done")
    missed = sum(1 for r in rows if r.status == "missed")
    return {"days": a.days, "hours_by_course": {k: round(v, 1) for k, v in by_course.items()},
            "total_hours": round(sum(by_course.values()), 1), "sessions_done": done, "sessions_missed": missed,
            "note": "Only study you logged or planned sessions you marked done are counted."}


def exam_readiness(ctx: ToolContext, a: DaysArgs) -> dict:
    from app.academic import manager as mgr
    from app.db.models import Flashcard
    now = utcnow()
    out = []
    for x in prio.score_all(ctx.db, now, horizon_days=a.days):
        e = x.assignment
        if e.kind != "exam" or not e.due_at or e.due_at < now:
            continue
        studied = mgr.study_minutes_course(ctx.db, e.course_id, now - timedelta(days=21), now)
        cards = list(ctx.db.scalars(select(Flashcard).where(Flashcard.course_id == e.course_id)))
        mastered = sum(1 for c in cards if c.repetitions >= 3 and c.interval_days >= 6)
        steps = e.milestones
        done = sum(1 for m in steps if m.done)
        days_left = (e.due_at - now).total_seconds() / 86400
        signals = [f"{studied // 60} h {studied % 60} min studied for this course in 3 weeks (logged)",
                   f"{x.remaining_min // 60} h estimated prep left"]
        if steps:
            signals.append(f"prep steps {done}/{len(steps)} done")
        if cards:
            signals.append(f"{mastered}/{len(cards)} flashcards well known")
        risk = ("not started" if studied == 0 and done == 0 else
                "at risk" if x.remaining_min / 60 > days_left * 2 else "on track")
        out.append({"exam": e.title, "course": e.course_name, "when": actx.when(e.due_at, ctx.tz),
                    "days_left": round(days_left, 1), "assessment": risk, "signals": signals})
    return {"exams": out, "caveat": "Based only on what sudoAI tracks (logged study, steps, flashcards); it can't "
                                    "see studying you didn't log."}


register(Tool("study_priorities", "Ranked open assignments with a 0-100 priority score, group (urgent, important, "
              "exam preparation, long-term project, overdue, low priority) and the reasons.", PrioritiesArgs, "read",
              safe(study_priorities)), A, Category.ACADEMICS)
register(Tool("plan_study", "Plan study sessions in the user's real free time (today or a week): prioritised, split "
              "into sessions with breaks, before each deadline. Proposes only; nothing goes to the calendar.",
              PlanArgs, "read", safe(plan_study)), R, None)
register(Tool("schedule_study_plan", "Propose adding a planned set of study sessions to the calendar (user confirms).",
              SchedulePlanArgs, "write", safe(schedule_study_plan), describe_schedule_plan), W, None)
register(Tool("replan_study", "Re-plan after changes (missed sessions, finished work, new or moved deadlines): marks "
              "missed sessions and proposes a new plan.", PlanArgs, "read", safe(replan_study)), R, None)
register(Tool("remove_study_session", "Propose removing a study session sudoAI planned, with its calendar event "
              "(user confirms).", SessionIdArgs, "write", safe(remove_study_session), describe_remove_session,
              destructive=True), W, None)
register(Tool("log_study_time", "Propose logging study time (e.g. 'I studied finance for 2 hours') (user confirms).",
              LogStudyArgs, "write", safe(log_study_time), describe_log_study), W, None)
register(Tool("what_to_study", "Given the hours the user has now, which assignments to work on and for how long.",
              HoursArgs, "read", safe(what_to_study)), A, Category.ACADEMICS)
register(Tool("study_time_report", "Logged study hours by course, sessions done and missed.", DaysArgs, "read",
              safe(study_time_report)), A, Category.ACADEMICS)
register(Tool("exam_readiness", "For exams in the next N days: logged study, prep steps, flashcards, prep left, "
              "and an on track / at risk / not started assessment.", DaysArgs, "read", safe(exam_readiness)),
         A, Category.ACADEMICS)



# ---------- Phase 5: materials, cited answers, flashcards, quizzes ----------

from app.academic import documents as docs  # noqa: E402
from app.academic import retrieval  # noqa: E402
from app.academic import study  # noqa: E402
from app.db.models import AcademicDocument, AcademicJob  # noqa: E402

StudyMode = Literal["explain", "beginner", "summary", "formula", "exam_prep", "socratic", "compare", "examples"]


def _course_id(ctx: ToolContext, course: str | None) -> int | None:
    return actx.find_course(ctx.db, course).id if course else None


def _doc(ctx: ToolContext, ref: str | int) -> AcademicDocument:
    if isinstance(ref, int) or str(ref).isdigit():
        d = ctx.db.get(AcademicDocument, int(ref))
        if d:
            return d
    words = [w for w in str(ref).lower().split() if len(w) > 1]
    rows = list(ctx.db.scalars(select(AcademicDocument)))
    scored = sorted(((sum(1 for w in words if w in f"{d.title} {d.filename}".lower()), d) for d in rows),
                    key=lambda x: -x[0])
    if not scored or scored[0][0] == 0:
        raise ToolError(f"No document matches '{ref}'. Use list_materials.")
    return scored[0][1]


class SearchArgs(ToolArgs):
    query: str = Field(description="The question or topic")
    course: str | None = None
    document: str | None = Field(default=None, description="One document (title or id)")
    mode: StudyMode = "explain"


async def search_materials(ctx: ToolContext, a: SearchArgs) -> dict:
    doc_ids = [_doc(ctx, a.document).id] if a.document else None
    hits = await retrieval.search(ctx.db, a.query, course_id=_course_id(ctx, a.course), document_ids=doc_ids, k=5)
    if not hits:
        return {"sources": [], "rule": "Nothing in the user's materials matches. Say so; you may then explain from "
                                       "general knowledge, clearly labelled as not from their materials."}
    block, refs = study.sources_block(hits)
    return {"sources_text": block, "sources": refs, "rule": study.ANSWER_RULES, "mode": study.MODES[a.mode]}


class ListMaterialsArgs(ToolArgs):
    course: str | None = None
    category: str | None = None


def list_materials(ctx: ToolContext, a: ListMaterialsArgs) -> dict:
    q = select(AcademicDocument).order_by(AcademicDocument.created_at.desc())
    if a.course:
        q = q.where(AcademicDocument.course_id == _course_id(ctx, a.course))
    if a.category:
        q = q.where(AcademicDocument.category == a.category)
    rows = list(ctx.db.scalars(q.limit(40)))
    jobs_left = ctx.db.scalar(select(func.count()).select_from(AcademicJob).where(
        AcademicJob.status.in_(("queued", "running")))) or 0
    return {"documents": [docs.doc_out(d) for d in rows], "count": len(rows),
            **({"still_processing_jobs": jobs_left} if jobs_left else {})}


class SummarizeArgs(ToolArgs):
    document: str = Field(description="Document title or id")
    style: Literal["summary", "key_concepts", "formulas", "glossary", "study_notes", "concept_map"] = "summary"
    from_page: int | None = Field(default=None, ge=1)
    to_page: int | None = Field(default=None, ge=1)


async def summarize_material(ctx: ToolContext, a: SummarizeArgs) -> dict:
    d = _doc(ctx, a.document)
    pages = (a.from_page, a.to_page or a.from_page) if a.from_page else None
    return await study.summarize_document(ctx.db, d, a.style, pages)


class CardsArgs(ToolArgs):
    topic: str = Field(description="What the cards should cover, e.g. 'chapter 5 bonds' or 'midterm topics'")
    count: int = Field(default=10, ge=1, le=40)
    course: str | None = None
    document: str | None = None
    kinds: list[Literal["qa", "definition", "formula", "mcq", "compare"]] | None = None


async def make_flashcards(ctx: ToolContext, a: CardsArgs) -> dict:
    doc_ids = [_doc(ctx, a.document).id] if a.document else None
    return await study.generate_cards(ctx.db, query=a.topic, count=a.count, course_id=_course_id(ctx, a.course),
                                      document_ids=doc_ids, kinds=a.kinds)


class ReviewArgs(ToolArgs):
    course: str | None = None
    limit: int = Field(default=10, ge=1, le=30)


def review_flashcards(ctx: ToolContext, a: ReviewArgs) -> dict:
    cards = study.due_cards(ctx.db, _course_id(ctx, a.course), a.limit)
    return {"due_cards": [study.card_out(c, reveal=False) for c in cards], "count": len(cards),
            "how": "Ask one card at a time (show front only). After the user answers, reveal the back and call "
                   "record_flashcard_review with how well they knew it."}


class RecordArgs(ToolArgs):
    card_id: int
    grade: int = Field(ge=0, le=5, description="0-2 forgot, 3 hard, 4 good, 5 easy")


def record_flashcard_review(ctx: ToolContext, a: RecordArgs) -> dict:
    return study.review(ctx.db, a.card_id, a.grade)


class StatsArgs(ToolArgs):
    course: str | None = None


def flashcard_stats(ctx: ToolContext, a: StatsArgs) -> dict:
    cid = _course_id(ctx, a.course)
    return {**study.deck_stats(ctx.db, cid), "often_forgotten": study.weak_cards(ctx.db, cid)}


class QuizArgs(ToolArgs):
    topic: str
    count: int = Field(default=5, ge=1, le=20)
    course: str | None = None
    document: str | None = None
    types: list[Literal["mcq", "true_false", "short", "calculation", "concept"]] | None = None


async def make_quiz(ctx: ToolContext, a: QuizArgs) -> dict:
    doc_ids = [_doc(ctx, a.document).id] if a.document else None
    q = await study.generate_quiz(ctx.db, query=a.topic, count=a.count, course_id=_course_id(ctx, a.course),
                                  document_ids=doc_ids, types=a.types)
    return {**q, "how": "Show the questions (not the answers). When the user answers, call grade_quiz."}


class GradeQuizArgs(ToolArgs):
    quiz_id: int
    answers: list[str] = Field(description="The user's answers in question order ('B', 'true', '42', text)")


async def grade_quiz(ctx: ToolContext, a: GradeQuizArgs) -> dict:
    return await study.grade_quiz(ctx.db, a.quiz_id, a.answers)


class DocRefArgs(ToolArgs):
    document: str


def delete_material(ctx: ToolContext, a: DocRefArgs) -> dict:
    return {"deleted": docs.delete_document(ctx.db, _doc(ctx, a.document).id)}


def describe_delete_material(ctx: ToolContext, a: DocRefArgs) -> str:
    d = _doc(ctx, a.document)
    return f"Delete “{d.title}” ({d.filename}) and its search index"


class UpdateMaterialArgs(ToolArgs):
    document: str
    course: str | None = None
    category: Literal["lecture_notes", "textbook", "slides", "homework", "study_guide", "exam_review", "paper",
                      "notes", "syllabus", "transcript", "other"] | None = None
    title: str | None = None


def update_material(ctx: ToolContext, a: UpdateMaterialArgs) -> dict:
    d = _doc(ctx, a.document)
    if a.course:
        d.course_id = _course_id(ctx, a.course)
    if a.category:
        d.category = a.category
    if a.title:
        d.title = a.title[:500]
    ctx.db.commit()
    return {"updated": docs.doc_out(d)}


def describe_update_material(ctx: ToolContext, a: UpdateMaterialArgs) -> str:
    d = _doc(ctx, a.document)
    parts = [x for x in (a.course and f"course → {a.course}", a.category and f"type → {a.category}",
                         a.title and f"title → {a.title}") if x]
    return f"Update “{d.title}”: " + ", ".join(parts)


from sqlalchemy import func  # noqa: E402

register(Tool("search_materials", "Find passages in the user's study materials (uploads, slides, notes, syllabuses, "
              "lecture transcripts) to answer a question with citations. Use for any question about course content.",
              SearchArgs, "read", safe(search_materials)), A, Category.ACADEMICS)
register(Tool("list_materials", "The user's study materials (documents) by course/type and processing status.",
              ListMaterialsArgs, "read", safe(list_materials)), A, Category.ACADEMICS)
register(Tool("summarize_material", "Summarise a whole document or a page range: summary, key concepts, formula "
              "sheet, glossary, study notes or concept map (with page references).", SummarizeArgs, "read",
              safe(summarize_material)), A, Category.ACADEMICS)
register(Tool("make_flashcards", "Create flashcards from the user's materials on a topic (stored, each with its "
              "source).", CardsArgs, "read", safe(make_flashcards)), W, None)
register(Tool("review_flashcards", "Flashcards due for review (spaced repetition).", ReviewArgs, "read",
              safe(review_flashcards)), A, Category.ACADEMICS)
register(Tool("record_flashcard_review", "Record how well the user knew a flashcard (schedules its next review).",
              RecordArgs, "read", safe(record_flashcard_review)), W, None)
register(Tool("flashcard_stats", "Flashcard progress: due, mastered, accuracy, concepts often forgotten.",
              StatsArgs, "read", safe(flashcard_stats)), A, Category.ACADEMICS)
register(Tool("make_quiz", "Create a practice quiz from the user's materials (labelled as practice, not a real "
              "exam).", QuizArgs, "read", safe(make_quiz)), W, None)
register(Tool("grade_quiz", "Grade the user's answers to a practice quiz and explain mistakes.", GradeQuizArgs,
              "read", safe(grade_quiz)), W, None)
register(Tool("delete_material", "Propose deleting a study material document (user confirms).", DocRefArgs, "write",
              safe(delete_material), describe_delete_material, destructive=True), W, None)
register(Tool("update_material", "Propose changing a document's course, type or title (user confirms).",
              UpdateMaterialArgs, "write", safe(update_material), describe_update_material), W, None)



# ---------- Phase 6: grades and GPA ----------

from app.academic import grades as gr  # noqa: E402
from app.db.models import GradeCategory, GradeEntry, PastTerm  # noqa: E402


def _gsafe(fn):
    async def run(ctx, a):
        try:
            return await safe(fn)(ctx, a)
        except gr.NeedInfo as e:
            return {"need_information": str(e), "rule": "Ask the user for this; don't assume it."}
    run.__name__ = fn.__name__
    return run


class GradeCourseArgs(ToolArgs):
    course: str | None = Field(default=None, description="Omit for all courses")


def grades_overview(ctx: ToolContext, a: GradeCourseArgs) -> dict:
    if a.course:
        return gr.course_grade(ctx.db, actx.find_course(ctx.db, a.course))
    return {"courses": [{k: v for k, v in gr.course_grade(ctx.db, c).items() if k != "entries"}
                        for c in actx.courses(ctx.db)], "trends": gr.trends(ctx.db)}


class RequiredArgs(ToolArgs):
    course: str
    target: str = Field(description="Letter (A, B+) or percent (90)")
    item: str = Field(default="Final", description="The grade category the score is for, e.g. Final, Midterm")
    assume_others: float | None = Field(default=None, ge=0, le=100,
                                        description="The % the user expects in the other categories (e.g. 'if I get "
                                                    "90% on everything else' → 90)")


def required_score(ctx: ToolContext, a: RequiredArgs) -> dict:
    return gr.required_score(ctx.db, actx.find_course(ctx.db, a.course), a.target, a.item, a.assume_others)


class Scenario(ToolArgs):
    category: str
    percent: float = Field(ge=0, le=120)


class WhatIfArgs(ToolArgs):
    course: str
    scenarios: list[Scenario]


def what_if_grade(ctx: ToolContext, a: WhatIfArgs) -> dict:
    return gr.what_if(ctx.db, actx.find_course(ctx.db, a.course), [x.model_dump() for x in a.scenarios])


class GpaArgs(ToolArgs):
    hypothetical: dict[str, str] | None = Field(default=None, description="Course → letter, for what-if GPA")


def gpa_report(ctx: ToolContext, a: GpaArgs) -> dict:
    return gr.gpa(ctx.db, a.hypothetical)


class AddGradeArgs(ToolArgs):
    course: str
    title: str
    earned: float = Field(ge=0)
    possible: float = Field(gt=0)
    category: str | None = None


def _cat(ctx, course_id: int, name: str | None) -> GradeCategory | None:
    if not name:
        return None
    for c in ctx.db.scalars(select(GradeCategory).where(GradeCategory.course_id == course_id)):
        if name.lower().rstrip("s") in c.name.lower() or c.name.lower().rstrip("s") in name.lower():
            return c
    raise ToolError(f"No grade category '{name}'. Add it with set_grade_category first.")


def add_grade(ctx: ToolContext, a: AddGradeArgs) -> dict:
    c = actx.find_course(ctx.db, a.course)
    cat = _cat(ctx, c.id, a.category)
    e = GradeEntry(course_id=c.id, title=a.title[:300], points_earned=a.earned, points_possible=a.possible,
                   category_id=cat.id if cat else None, source="manual", graded_at=utcnow())
    ctx.db.add(e)
    ctx.db.commit()
    if not cat:
        gr.recategorise(ctx.db, c.id)
    return {"added_grade": a.title, "percent": round(100 * a.earned / a.possible, 1)}


def describe_add_grade(ctx: ToolContext, a: AddGradeArgs) -> str:
    c = actx.find_course(ctx.db, a.course)
    return f"Add grade to {c.name}: {a.title} {a.earned:g}/{a.possible:g}" + (f" ({a.category})" if a.category else "")


class GradeIdArgs(ToolArgs):
    grade_id: int


def delete_grade(ctx: ToolContext, a: GradeIdArgs) -> dict:
    e = ctx.db.get(GradeEntry, a.grade_id)
    if e is None or e.source != "manual":
        raise ToolError("Only grades you entered yourself can be deleted (Canvas grades come from Canvas).")
    t = e.title
    ctx.db.delete(e)
    ctx.db.commit()
    return {"deleted_grade": t}


def describe_delete_grade(ctx: ToolContext, a: GradeIdArgs) -> str:
    e = ctx.db.get(GradeEntry, a.grade_id)
    if e is None:
        raise ToolError(f"No grade {a.grade_id}")
    return f"Delete your grade entry “{e.title}” ({e.points_earned:g}/{e.points_possible:g})"


class CategoryArgs(ToolArgs):
    course: str
    name: str
    weight: float = Field(ge=0, le=100, description="Percent of the course grade")
    drop_lowest: int = Field(default=0, ge=0, le=10)
    match: list[str] | None = Field(default=None, description="Words in assignment names that belong here")


def set_grade_category(ctx: ToolContext, a: CategoryArgs) -> dict:
    c = actx.find_course(ctx.db, a.course)
    for old in ctx.db.scalars(select(GradeCategory).where(GradeCategory.course_id == c.id,
                                                          GradeCategory.source == "syllabus",
                                                          GradeCategory.confirmed.is_(False))):
        ctx.db.delete(old)  # once you set weights yourself, unconfirmed syllabus guesses are dropped
    ctx.db.flush()
    cat = ctx.db.scalar(select(GradeCategory).where(GradeCategory.course_id == c.id, GradeCategory.name == a.name))
    if cat is None:
        cat = GradeCategory(course_id=c.id, name=a.name[:120], weight=a.weight)
        ctx.db.add(cat)
    cat.weight, cat.drop_lowest, cat.source, cat.confirmed = a.weight, a.drop_lowest, "manual", True
    cat.match = [w.lower() for w in a.match] if a.match else cat.match
    ctx.db.commit()
    gr.recategorise(ctx.db, c.id)
    return {"category": a.name, "weight": a.weight, "course": c.name}


def describe_set_category(ctx: ToolContext, a: CategoryArgs) -> str:
    c = actx.find_course(ctx.db, a.course)
    return f"Set {c.name} grading: {a.name} = {a.weight:g}%" + (f", drop lowest {a.drop_lowest}" if a.drop_lowest
                                                               else "")


class CreditsArgs(ToolArgs):
    course: str
    credits: float = Field(gt=0, le=20)


def set_course_credits(ctx: ToolContext, a: CreditsArgs) -> dict:
    c = actx.find_course(ctx.db, a.course)
    c.credits = a.credits
    ctx.db.commit()
    return {"course": c.name, "credits": a.credits}


def describe_credits(ctx: ToolContext, a: CreditsArgs) -> str:
    return f"Set {actx.find_course(ctx.db, a.course).name} to {a.credits:g} credits"


class PastTermArgs(ToolArgs):
    term: str
    credits: float = Field(gt=0, le=60)
    gpa: float = Field(ge=0, le=4.5)
    official: bool = True


def add_past_term(ctx: ToolContext, a: PastTermArgs) -> dict:
    row = ctx.db.scalar(select(PastTerm).where(PastTerm.name == a.term)) or PastTerm(name=a.term[:100], credits=0,
                                                                                      gpa=0)
    row.credits, row.gpa, row.official = a.credits, a.gpa, a.official
    ctx.db.add(row)
    ctx.db.commit()
    return {"term": a.term, "credits": a.credits, "gpa": a.gpa}


def describe_past_term(ctx: ToolContext, a: PastTermArgs) -> str:
    return f"Save past term {a.term}: {a.credits:g} credits, GPA {a.gpa:.2f}" + ("" if a.official else " (unofficial)")


class ScaleRow(ToolArgs):
    letter: str
    min: float = Field(ge=0, le=100)
    points: float = Field(ge=0, le=5)


class ScaleArgs(ToolArgs):
    scale: list[ScaleRow]


def set_grading_scale(ctx: ToolContext, a: ScaleArgs) -> dict:
    s = acad.save(ctx.db, {"grading_scale": [r.model_dump() for r in a.scale]})
    return {"grading_scale": s.grading_scale}


def describe_scale(ctx: ToolContext, a: ScaleArgs) -> str:
    return "Set the grading scale: " + ", ".join(f"{r.letter} ≥{r.min:g}% = {r.points:g}" for r in a.scale)


from app.academic import settings as acad  # noqa: E402

register(Tool("grades_overview", "Current grades: per course (weighted by category when known, Canvas's official "
              "score when available) with formula, or all courses with trends, strongest/weakest.", GradeCourseArgs,
              "read", _gsafe(grades_overview)), R, None)
register(Tool("required_score", "What score is needed on an exam/category (e.g. the final) to reach a target grade; "
              "with the formula and assumptions.", RequiredArgs, "read", _gsafe(required_score)), R, None)
register(Tool("what_if_grade", "Projected course grade if some categories end at given percentages.", WhatIfArgs,
              "read", _gsafe(what_if_grade)), R, None)
register(Tool("gpa_report", "Projected semester and cumulative GPA (credits × grade points), with what-if letters.",
              GpaArgs, "read", _gsafe(gpa_report)), R, None)
register(Tool("add_grade", "Propose adding a grade the user received (user confirms).", AddGradeArgs, "write",
              safe(add_grade), describe_add_grade), W, None)
register(Tool("delete_grade", "Propose deleting a grade the user entered (user confirms).", GradeIdArgs, "write",
              safe(delete_grade), describe_delete_grade, destructive=True), W, None)
register(Tool("set_grade_category", "Propose setting a grading category and weight for a course (user confirms).",
              CategoryArgs, "write", safe(set_grade_category), describe_set_category), W, None)
register(Tool("set_course_credits", "Propose setting a course's credits (for GPA) (user confirms).", CreditsArgs,
              "write", safe(set_course_credits), describe_credits), W, None)
register(Tool("add_past_term", "Propose saving a past semester's GPA and credits (user confirms).", PastTermArgs,
              "write", safe(add_past_term), describe_past_term), W, None)
register(Tool("set_grading_scale", "Propose the university's letter grade scale (user confirms).", ScaleArgs,
              "write", safe(set_grading_scale), describe_scale), W, None)



# ---------- Phase 7: lectures ----------

from app.academic import lectures as lec_mod  # noqa: E402
from app.db.models import Lecture, TranscriptSegment  # noqa: E402


class LectureListArgs(ToolArgs):
    course: str | None = None


def list_lectures(ctx: ToolContext, a: LectureListArgs) -> dict:
    q = select(Lecture).order_by(Lecture.recorded_on.desc(), Lecture.id.desc())
    if a.course:
        q = q.where(Lecture.course_id == _course_id(ctx, a.course))
    return {"lectures": [lec_mod.lecture_out(x) for x in ctx.db.scalars(q.limit(30))]}


class LectureArgs(ToolArgs):
    lecture: str | None = Field(default=None, description="Lecture title words or id; omit/'last' = most recent")
    course: str | None = None


def lecture_summary(ctx: ToolContext, a: LectureArgs) -> dict:
    x = lec_mod.find_lecture(ctx.db, a.lecture, _course_id(ctx, a.course))
    out = lec_mod.lecture_out(x)
    if x.status != "done":
        return {**out, "note": "Still being processed; the summary comes when it's finished."}
    return {**out, "summary": x.summary, "rule": "The summary contains only what was said. Keep [mm:ss] times when "
                                                  "quoting; label any extra explanation as yours."}


class LectureSearchArgs(ToolArgs):
    query: str
    course: str | None = None
    lecture: str | None = None


async def search_lectures(ctx: ToolContext, a: LectureSearchArgs) -> dict:
    doc_ids = None
    if a.lecture:
        x = lec_mod.find_lecture(ctx.db, a.lecture, _course_id(ctx, a.course))
        doc_ids = [x.document_id] if x.document_id else [-1]
    hits = await retrieval.search(ctx.db, a.query, course_id=_course_id(ctx, a.course), document_ids=doc_ids,
                                  category="transcript", k=5)
    block, refs = study.sources_block(hits)
    return {"passages": block, "sources": refs,
            "rule": "Say what the professor said, citing the lecture and time; if nothing matches, say so." if hits
            else "Nothing in the lecture transcripts matches."}


class TranscriptArgs(ToolArgs):
    lecture: str | None = None
    course: str | None = None
    from_minute: float | None = Field(default=None, ge=0)
    to_minute: float | None = Field(default=None, ge=0)


def lecture_transcript(ctx: ToolContext, a: TranscriptArgs) -> dict:
    x = lec_mod.find_lecture(ctx.db, a.lecture, _course_id(ctx, a.course))
    lo, hi = (a.from_minute or 0) * 60, (a.to_minute * 60 if a.to_minute else 10 ** 9)
    segs = [s for s in x.segments if lo <= s.start_s <= hi]
    lines, size = [], 0
    for s in segs:
        line = f"[{lec_mod.fmt_time(s.start_s)}] (#{s.id}) {s.text}"
        size += len(line)
        if size > 4500:
            break
        lines.append(line)
    return {"lecture": x.title, "lines": lines, "more": len(lines) < len(segs),
            "note": "Automatic transcript; may contain recognition errors. #numbers are segment ids for corrections."}


class CorrectSegmentArgs(ToolArgs):
    segment_id: int
    text: str = Field(min_length=1)


def correct_transcript(ctx: ToolContext, a: CorrectSegmentArgs) -> dict:
    s = lec_mod.correct_segment(ctx.db, a.segment_id, a.text)
    return {"corrected": s.id, "text": s.text}


def describe_correct_segment(ctx: ToolContext, a: CorrectSegmentArgs) -> str:
    s = ctx.db.get(TranscriptSegment, a.segment_id)
    if s is None:
        raise ToolError(f"No segment {a.segment_id}")
    return f"Correct transcript at {lec_mod.fmt_time(s.start_s)}: “{s.text[:80]}” → “{a.text[:80]}”"


class LectureRefArgs(ToolArgs):
    lecture: str


def delete_lecture(ctx: ToolContext, a: LectureRefArgs) -> dict:
    x = lec_mod.find_lecture(ctx.db, a.lecture)
    title, path, doc_id = x.title, x.audio_path, x.document_id
    if doc_id:
        docs.delete_document(ctx.db, doc_id)
    ctx.db.delete(ctx.db.get(Lecture, x.id))
    ctx.db.commit()
    try:
        __import__("pathlib").Path(path).unlink(missing_ok=True)
    except OSError:
        pass
    return {"deleted_lecture": title}


def describe_delete_lecture(ctx: ToolContext, a: LectureRefArgs) -> str:
    x = lec_mod.find_lecture(ctx.db, a.lecture)
    return f"Delete lecture “{x.title}”: recording, transcript and summary"


register(Tool("list_lectures", "Lecture recordings with processing status.", LectureListArgs, "read",
              safe(list_lectures)), A, Category.ACADEMICS)
register(Tool("lecture_summary", "The summary of a lecture recording (default: the most recent).", LectureArgs,
              "read", safe(lecture_summary)), A, Category.ACADEMICS)
register(Tool("search_lectures", "Find where in lecture recordings something was said (e.g. what the professor said "
              "about the final), with times.", LectureSearchArgs, "read", safe(search_lectures)), A, Category.ACADEMICS)
register(Tool("lecture_transcript", "Read part of a lecture transcript (by minutes), with segment ids.",
              TranscriptArgs, "read", safe(lecture_transcript)), A, Category.ACADEMICS)
register(Tool("correct_transcript", "Propose correcting a transcript segment (user confirms).", CorrectSegmentArgs,
              "write", safe(correct_transcript), describe_correct_segment), W, None)
register(Tool("delete_lecture", "Propose deleting a lecture recording and its transcript (user confirms).",
              LectureRefArgs, "write", safe(delete_lecture), describe_delete_lecture, destructive=True), W, None)



# ---------- Phase 8: analytics ----------

from app.academic import analytics as an  # noqa: E402


class ReportArgs(ToolArgs):
    period: Literal["daily", "weekly", "monthly"] = "weekly"


def academic_report(ctx: ToolContext, a: ReportArgs) -> dict:
    fn = {"daily": an.daily, "weekly": an.weekly, "monthly": an.monthly}[a.period]
    return fn(ctx.db, ctx.tz)


def academic_risks(ctx: ToolContext, a) -> dict:
    return an.risks(ctx.db, ctx.tz)


def course_attention(ctx: ToolContext, a) -> dict:
    return an.course_attention(ctx.db, ctx.tz)


class AcademicSettingsArgs(ToolArgs):
    session_minutes: int | None = Field(default=None, ge=15, le=240)
    break_minutes: int | None = Field(default=None, ge=0, le=60)
    max_study_hours_per_day: float | None = Field(default=None, ge=0.5, le=14)
    reminder_days: list[int] | None = Field(default=None, description="e.g. [7, 3, 1, 0]")
    course: str | None = Field(default=None, description="With importance: which course")
    importance: float | None = Field(default=None, ge=0.5, le=2, description="Course importance 0.5–2 (1 = normal)")
    weekly_report: bool | None = None
    monthly_report: bool | None = None


def update_academic_settings(ctx: ToolContext, a: AcademicSettingsArgs) -> dict:
    patch = a.model_dump(exclude_none=True, exclude={"course", "importance"})
    if a.importance is not None:
        if not a.course:
            raise ToolError("Which course is the importance for?")
        imp = dict(acad.get(ctx.db).course_importance)
        imp[str(actx.find_course(ctx.db, a.course).id)] = a.importance
        patch["course_importance"] = imp
    s2 = acad.save(ctx.db, patch)
    return {"saved": list(patch)}


def describe_academic_settings(ctx: ToolContext, a: AcademicSettingsArgs) -> str:
    parts = [f"{k.replace('_', ' ')} → {v}" for k, v in a.model_dump(exclude_none=True).items()]
    return "Change academic settings: " + ", ".join(parts)


register(Tool("academic_report", "Daily, weekly or monthly academic report (deadlines, completed work, study hours, "
              "exam prep, remaining work, grades, GPA, consistency, areas to improve) with what it's based on.",
              ReportArgs, "read", safe(academic_report)), R, None)
register(Tool("academic_risks", "Am I falling behind? Risks with evidence (overdue, behind on steps, work vs free "
              "time, declining grades, unprepared exams).", NoArgs, "read", safe(academic_risks)), R, None)
register(Tool("course_attention", "Which course needs more attention, and why.", NoArgs, "read",
              safe(course_attention)), R, None)
register(Tool("update_academic_settings", "Propose changing study session length, breaks, daily study cap, reminder "
              "days, reports, or a course's importance (user confirms).", AcademicSettingsArgs, "write",
              safe(update_academic_settings), describe_academic_settings), W, None)


from app.ai.routing import register_group  # noqa: E402

# Keywords are kept specific: every extra group means more tool descriptions for the model to read.
# "writes" are offered only when the message asks for a change (or the group's own intent words appear).
register_group("academic", {"academic_overview", "academic_course"},
               r"\b(academic|semester|falling behind|behind on|course (info|details|overview)|tell me about my|"
               r"how am i doing|my courses|my classes|university)")
register_group("syllabus", {"syllabus_facts", "syllabus_compare", "syllabus_conflicts", "syllabus_deep_read",
                            "correct_syllabus_fact"},
               r"\b(syllab|polic(y|ies)|grading (scale|breakdown|structure)|exam dates?|attendance|late (work|policy|"
               r"submission)|integrity|plagiar|textbook|office hours|strict|how many exams|presentations?)",
               writes={"correct_syllabus_fact"}, intent=r"\b(correct|actually|wrong|verify|confirm)")
register_group("assignments", {"assignment_details", "break_down_assignment", "save_assignment_steps",
                               "update_assignment_progress", "edit_assignment_step", "add_assignment_step",
                               "remove_assignment_step", "reorder_assignment_steps", "set_assignment_estimate",
                               "remaining_workload"},
               r"\b(break ?down|breakdown|steps?\b|milestone|subtask|progress|finished|done with|left to (do|finish)|"
               r"remaining|behind schedule|how much work|rubric|instructions|estimate)",
               writes={"save_assignment_steps", "update_assignment_progress", "edit_assignment_step",
                       "add_assignment_step", "remove_assignment_step", "reorder_assignment_steps",
                       "set_assignment_estimate"},
               intent=r"\b(finished|done with|completed|save|add|remove|reorder|estimate|hours|difficult)")
register_group("planner", {"study_priorities", "plan_study", "schedule_study_plan", "replan_study",
                           "remove_study_session", "log_study_time", "what_to_study", "study_time_report",
                           "exam_readiness"},
               r"\b(study plan|plan (my )?(study|studying|week|day)|studied|study (time|session)|priorit|focus on|"
               r"work on|what should i (do|study|work)|i have \d+(\.\d+)? ?(h|hours?)|hours? (available|free)|"
               r"replan|re-plan|move my study|prepared|ready for)",
               writes={"schedule_study_plan", "remove_study_session", "log_study_time"},
               intent=r"\b(studied|add|calendar|schedule them|remove|cancel|log)")
register_group("study", {"search_materials", "list_materials", "summarize_material", "make_flashcards",
                         "review_flashcards", "record_flashcard_review", "flashcard_stats", "make_quiz", "grade_quiz",
                         "delete_material", "update_material"},
               r"\b(explain|define|definition|summari[sz]e (my|the|this|chapter|lecture|slides)|chapter|slides?|"
               r"materials?|documents?|pdf|textbook|flashcards?|quiz|practice (question|test)|memori[sz]e|formula|"
               r"concept|socratic|teach me|help me understand|find everything|my files)",
               writes={"delete_material", "update_material"}, intent=r"\b(delete|remove|rename|move|update)")
register_group("grades", {"grades_overview", "required_score", "what_if_grade", "gpa_report", "add_grade",
                          "delete_grade", "set_grade_category", "set_course_credits", "add_past_term",
                          "set_grading_scale"},
               r"\b(grades?\b|gpa|scored|got (an?|\d)|what do i need|need on|credits?|weighted|weights?|what if|"
               r"what happens if|transcript|letter grade)",
               writes={"add_grade", "delete_grade", "set_grade_category", "set_course_credits", "add_past_term",
                       "set_grading_scale"},
               intent=r"\b(i got|scored|received|is \d+ credits|credits|weights? (are|is)|is (homework|exams?|the "
                      r"final)|my scale|delete)")
register_group("lectures", {"list_lectures", "lecture_summary", "search_lectures", "lecture_transcript",
                            "correct_transcript", "delete_lecture"},
               r"\b(lectures?|recording|recorded|transcri|professor said|prof said|what did (the )?(professor|prof|"
               r"teacher|instructor) say|in class today|yesterday's class)",
               writes={"correct_transcript", "delete_lecture"}, intent=r"\b(correct|fix|delete|remove)")
register_group("analytics", {"academic_report", "academic_risks", "course_attention", "update_academic_settings"},
               r"\b(report|falling behind|risks?|attention|struggl|performance|how am i doing|consisten|"
               r"session length|study sessions? (of|to)|remind me \d)",
               writes={"update_academic_settings"}, intent=r"\b(make|set|change|remind me)")
