"""Courses, assignments/exams and notes."""

from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Assignment, Course, Note, utcnow
from app.schemas.school import (AssignmentCreate, AssignmentUpdate, CourseCreate, CourseUpdate, NoteCreate,
                                NoteSummary, NoteUpdate)
from app.services.common import apply_patch, get_or_404, require


# ---- courses ----

def list_courses(db: Session, include_archived: bool = False) -> list[Course]:
    stmt = select(Course).order_by(Course.archived, Course.name)
    if not include_archived:
        stmt = stmt.where(Course.archived.is_(False))
    return list(db.scalars(stmt))


def create_course(db: Session, data: CourseCreate) -> Course:
    c = Course(**data.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def update_course(db: Session, course_id: int, data: CourseUpdate) -> Course:
    c = get_or_404(db, Course, course_id)
    apply_patch(c, data.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(c)
    return c


def delete_course(db: Session, course_id: int) -> None:
    """Deletes the course and its assignments. Notes are kept (unlinked), since they're your writing."""
    c = get_or_404(db, Course, course_id)
    _forget_canvas(db, "course", c.canvas_course_id)
    for a in c.assignments:
        _forget_canvas(db, "assignment", a.canvas_assignment_id)
    db.delete(c)
    db.commit()


def _forget_canvas(db: Session, kind: str, canvas_id: int | None) -> None:
    """A deleted Canvas copy must not come back at the next Canvas sync."""
    if canvas_id:
        from app.integrations.canvas.school_mirror import remember_deleted
        remember_deleted(db, kind, canvas_id)


# ---- assignments ----

def list_assignments(db: Session, *, course_id: int | None = None, completed: bool | None = None,
                     kind: str | None = None, due_before: datetime | None = None,
                     due_after: datetime | None = None) -> list[Assignment]:
    stmt = select(Assignment)
    if course_id is not None:
        stmt = stmt.where(Assignment.course_id == course_id)
    if completed is not None:
        stmt = stmt.where(Assignment.completed.is_(completed))
    if kind:
        stmt = stmt.where(Assignment.kind == kind)
    if due_before:
        stmt = stmt.where(Assignment.due_at < due_before)
    if due_after:
        stmt = stmt.where(Assignment.due_at >= due_after)
    stmt = stmt.order_by(Assignment.due_at.is_(None), Assignment.due_at, Assignment.id)
    return list(db.scalars(stmt))


def create_assignment(db: Session, data: AssignmentCreate) -> Assignment:
    require(db, Course, data.course_id, "Course")
    a = Assignment(**data.model_dump())
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def update_assignment(db: Session, assignment_id: int, data: AssignmentUpdate) -> Assignment:
    a = get_or_404(db, Assignment, assignment_id)
    patch = data.model_dump(exclude_unset=True)
    require(db, Course, patch.get("course_id"), "Course")
    apply_patch(a, patch)
    db.commit()
    db.refresh(a)
    return a


def delete_assignment(db: Session, assignment_id: int) -> None:
    a = get_or_404(db, Assignment, assignment_id)
    _forget_canvas(db, "assignment", a.canvas_assignment_id)
    db.delete(a)
    db.commit()


# ---- notes ----

def _preview(text: str, q: str | None = None, length: int = 180) -> str:
    """First part of the note, or the text around the first search match."""
    flat = " ".join(text.split())
    if q:
        i = flat.lower().find(q.lower())
        if i > 60:
            flat = "…" + flat[i - 60:]
    return flat[:length] + ("…" if len(flat) > length else "")


def list_notes(db: Session, *, course_id: int | None = None, q: str | None = None,
               limit: int = 200) -> list[NoteSummary]:
    stmt = select(Note)
    if course_id is not None:
        stmt = stmt.where(Note.course_id == course_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Note.title.ilike(like), Note.content.ilike(like), Note.lecture.ilike(like)))
    stmt = stmt.order_by(Note.updated_at.desc()).limit(limit)
    return [
        NoteSummary(id=n.id, title=n.title, course_id=n.course_id, course_name=n.course_name, lecture=n.lecture,
                    tags=n.tags, preview=_preview(n.content, q), updated_at=n.updated_at)
        for n in db.scalars(stmt)
    ]


def create_note(db: Session, data: NoteCreate) -> Note:
    require(db, Course, data.course_id, "Course")
    n = Note(**data.model_dump())
    db.add(n)
    db.commit()
    db.refresh(n)
    return n


def update_note(db: Session, note_id: int, data: NoteUpdate) -> Note:
    n = get_or_404(db, Note, note_id)
    patch = data.model_dump(exclude_unset=True)
    require(db, Course, patch.get("course_id"), "Course")
    apply_patch(n, patch)
    n.updated_at = utcnow()
    db.commit()
    db.refresh(n)
    return n


def delete_note(db: Session, note_id: int) -> None:
    db.delete(get_or_404(db, Note, note_id))
    db.commit()
