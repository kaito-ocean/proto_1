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


from app.ai.routing import register_group  # noqa: E402

register_group("academic", {"academic_overview", "academic_course"},
               r"\b(academic|semester|falling behind|behind on|status|workload|course|courses|class|classes|"
               r"professor|what('s| is) due|due (today|tomorrow|this week)|exam|midterm|final|school|university)")
