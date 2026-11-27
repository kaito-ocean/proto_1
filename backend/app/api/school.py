from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db.models import Assignment, Course, Note
from app.db.session import get_db
from app.schemas.school import (AssignmentCreate, AssignmentKind, AssignmentOut, AssignmentUpdate, CourseCreate,
                                CourseOut, CourseUpdate, NoteCreate, NoteOut, NoteSummary, NoteUpdate)
from app.services import school as svc
from app.services.common import get_or_404

router = APIRouter(tags=["school"])


# ---- courses ----

@router.get("/courses", response_model=list[CourseOut])
def list_courses(include_archived: bool = False, db: Session = Depends(get_db)):
    return svc.list_courses(db, include_archived)


@router.post("/courses", response_model=CourseOut, status_code=201)
def create_course(data: CourseCreate, db: Session = Depends(get_db)):
    return svc.create_course(db, data)


@router.get("/courses/{course_id}", response_model=CourseOut)
def get_course(course_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, Course, course_id)


@router.patch("/courses/{course_id}", response_model=CourseOut)
def update_course(course_id: int, data: CourseUpdate, db: Session = Depends(get_db)):
    return svc.update_course(db, course_id, data)


@router.delete("/courses/{course_id}", status_code=204)
def delete_course(course_id: int, db: Session = Depends(get_db)):
    svc.delete_course(db, course_id)
    return Response(status_code=204)


# ---- assignments ----

@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(course_id: int | None = None, completed: bool | None = None, kind: AssignmentKind | None = None,
                     due_before: datetime | None = None, due_after: datetime | None = None,
                     db: Session = Depends(get_db)):
    return svc.list_assignments(db, course_id=course_id, completed=completed, kind=kind,
                                due_before=due_before, due_after=due_after)


@router.post("/assignments", response_model=AssignmentOut, status_code=201)
def create_assignment(data: AssignmentCreate, db: Session = Depends(get_db)):
    return svc.create_assignment(db, data)


@router.get("/assignments/{assignment_id}", response_model=AssignmentOut)
def get_assignment(assignment_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, Assignment, assignment_id)


@router.patch("/assignments/{assignment_id}", response_model=AssignmentOut)
def update_assignment(assignment_id: int, data: AssignmentUpdate, db: Session = Depends(get_db)):
    return svc.update_assignment(db, assignment_id, data)


@router.delete("/assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: int, db: Session = Depends(get_db)):
    svc.delete_assignment(db, assignment_id)
    return Response(status_code=204)


# ---- notes ----

@router.get("/notes", response_model=list[NoteSummary])
def list_notes(course_id: int | None = None, q: str | None = Query(default=None, max_length=200),
               limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db)):
    return svc.list_notes(db, course_id=course_id, q=q, limit=limit)


@router.post("/notes", response_model=NoteOut, status_code=201)
def create_note(data: NoteCreate, db: Session = Depends(get_db)):
    return svc.create_note(db, data)


@router.get("/notes/{note_id}", response_model=NoteOut)
def get_note(note_id: int, db: Session = Depends(get_db)):
    return get_or_404(db, Note, note_id)


@router.patch("/notes/{note_id}", response_model=NoteOut)
def update_note(note_id: int, data: NoteUpdate, db: Session = Depends(get_db)):
    return svc.update_note(db, note_id, data)


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, db: Session = Depends(get_db)):
    svc.delete_note(db, note_id)
    return Response(status_code=204)
