"""Assistant tools for the Academic Intelligence System. Each module adds its tools to ACADEMIC_TOOLS and its
permission classification to ACADEMIC_PERMISSIONS (registered in app.ai.tools). Read tools return small structured
results; anything that changes data is a write tool (the user confirms)."""

from __future__ import annotations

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


from app.ai.routing import register_group  # noqa: E402

register_group("academic", {"academic_overview", "academic_course"},
               r"\b(academic|semester|falling behind|behind on|status|workload|course|courses|class|classes|"
               r"professor|what('s| is) due|due (today|tomorrow|this week)|exam|midterm|final|school|university)")
register_group("syllabus", {"syllabus_facts", "syllabus_compare", "syllabus_conflicts", "syllabus_deep_read",
                             "correct_syllabus_fact"},
               r"\b(syllab|policy|policies|grading|weight|percent|exam date|midterm|final|attendance|late|"
               r"integrity|plagiar|textbook|office hours|professor|instructor|strict|presentation|how many exams|"
               r"compare|requirement)")
