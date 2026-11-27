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


def safe(fn):
    """Turn module errors (unknown course, model unavailable …) into messages the model can act on."""
    async def run(ctx: ToolContext, a):
        from app.academic.llm import ModelUnavailable
        try:
            out = fn(ctx, a)
            if hasattr(out, "__await__"):
                out = await out
            return out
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


from app.ai.routing import register_group  # noqa: E402

register_group("academic", {"academic_overview", "academic_course"},
               r"\b(academic|semester|falling behind|behind on|status|workload|course|courses|class|classes|"
               r"professor|what('s| is) due|due (today|tomorrow|this week)|exam|midterm|final|school|university)")
register_group("syllabus", {"syllabus_facts", "syllabus_compare", "syllabus_conflicts", "syllabus_deep_read",
                             "correct_syllabus_fact"},
               r"\b(syllab|policy|policies|grading|weight|percent|exam date|midterm|final|attendance|late|"
               r"integrity|plagiar|textbook|office hours|professor|instructor|strict|presentation|how many exams|"
               r"compare|requirement)")
register_group("assignments", {"assignment_details", "break_down_assignment", "save_assignment_steps",
                                "update_assignment_progress", "edit_assignment_step", "add_assignment_step",
                                "remove_assignment_step", "reorder_assignment_steps", "set_assignment_estimate",
                                "remaining_workload"},
               r"\b(break ?down|breakdown|steps?|milestone|subtask|progress|finished|done with|completed|left to|"
               r"remaining|behind|how much work|how much time|reserve|estimate|assignment|project|essay|paper|"
               r"report|problem set|homework|instructions|rubric)")
