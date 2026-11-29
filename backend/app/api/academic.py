"""Mac app endpoints for the Academic Intelligence System. Behind the per-launch API token (owner only).
Buttons in the app are the confirmation (like the other screens); the AI and Telegram still use confirm cards."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic import analytics as an
from app.academic import context as actx
from app.academic import documents as docs
from app.academic import grades as gr
from app.academic import lectures
from app.academic import manager
from app.academic import planner as pl
from app.academic import priority as prio
from app.academic import settings as acad
from app.academic import study
from app.db.models import AcademicDocument, AcademicJob, DocumentChunk, Flashcard, Lecture
from app.db.session import get_db
from app.services.common import user_tz

router = APIRouter(prefix="/academic", tags=["academic"])


def _gcal(request: Request):
    g = getattr(request.app.state, "gcal", None)
    return g if g is not None and getattr(g.auth, "connected", False) else None


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    tz = user_tz(db)
    jobs = list(db.scalars(select(AcademicJob).where(AcademicJob.status.in_(("queued", "running")))))
    return {"status": manager.status(db, tz), "today": manager.day_view(db, tz), "risks": an.risks(db, tz),
            "priorities": [prio.explain(x, tz) for x in prio.score_all(db, horizon_days=21)[:8]],
            "jobs": [{"kind": j.kind, "status": j.status, "progress": j.progress, "message": j.message} for j in jobs],
            "flashcards": study.deck_stats(db)}


@router.get("/report/{period}")
def report(period: str, db: Session = Depends(get_db)):
    fn = {"daily": an.daily, "weekly": an.weekly, "monthly": an.monthly}.get(period)
    if fn is None:
        raise HTTPException(404, "daily, weekly or monthly")
    r = fn(db, user_tz(db))
    return {"report": r, "text": an.report_text(period, r) if period != "daily" else None}


# ---------- study plan ----------

class PlanIn(BaseModel):
    days: int = Field(default=7, ge=1, le=21)


@router.post("/plan")
async def plan(data: PlanIn, request: Request, db: Session = Depends(get_db)):
    tz = user_tz(db)
    p = await pl.build(db, _gcal(request), tz, days=data.days)
    pid = pl.save_proposal(db, p)
    rows = pl.proposal(db, pid) if p["sessions"] else []
    return {"plan_id": pid if rows else None, "window": p["window"], "shortfalls": p["shortfalls"],
            "sessions": [pl.session_out(r, tz) for r in rows]}


class ScheduleIn(BaseModel):
    session_ids: list[int] | None = None


@router.post("/plan/{plan_id}/schedule")
async def schedule(plan_id: str, data: ScheduleIn, request: Request, db: Session = Depends(get_db)):
    try:
        return await pl.schedule(db, plan_id, _gcal(request), getattr(request.app.state, "gsync", None),
                                 data.session_ids)
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.get("/sessions")
def sessions(db: Session = Depends(get_db)):
    from app.db.models import StudySession, utcnow
    tz = user_tz(db)
    rows = db.scalars(select(StudySession).where(StudySession.start_at >= utcnow() - __import__("datetime")
                                                 .timedelta(days=7)).order_by(StudySession.start_at))
    return [pl.session_out(r, tz) for r in rows if r.status in ("scheduled", "done", "missed")]


# ---------- documents ----------

@router.get("/documents")
def list_documents(course_id: int | None = None, db: Session = Depends(get_db)):
    q = select(AcademicDocument).order_by(AcademicDocument.created_at.desc())
    if course_id:
        q = q.where(AcademicDocument.course_id == course_id)
    return [docs.doc_out(d) for d in db.scalars(q)]


@router.post("/documents")
async def upload_document(request: Request, course_id: int | None = None, category: str = "notes",
                          db: Session = Depends(get_db)):
    name = unquote(request.headers.get("x-filename") or "document")
    data = await request.body()
    if not data:
        raise HTTPException(422, "Empty file")
    try:
        d, created = docs.add_document(db, data, name, course_id=course_id, category=category, source="upload")
    except docs.DocumentError as e:
        raise HTTPException(422, str(e))
    return {**docs.doc_out(d), "created": created}


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    try:
        return {"deleted": docs.delete_document(db, doc_id)}
    except docs.DocumentError as e:
        raise HTTPException(404, str(e))


def _doc(db: Session, doc_id: int) -> AcademicDocument:
    d = db.get(AcademicDocument, doc_id)
    if d is None:
        raise HTTPException(404, "No such document")
    return d


@router.get("/documents/{doc_id}/file")
def document_file(doc_id: int, db: Session = Depends(get_db)):
    """The stored copy, shown inside the app (PDF viewer) or opened in Preview."""
    d = _doc(db, doc_id)
    if not d.path or not Path(d.path).is_file():
        raise HTTPException(404, "This document has no stored file (it was saved as text). Open its text instead.")
    return FileResponse(d.path, media_type=d.mime or "application/octet-stream",
                        headers={"Content-Disposition": f'inline; filename="{quote(d.filename or "document")}"'})


@router.get("/documents/{doc_id}/text")
def document_text(doc_id: int, db: Session = Depends(get_db)):
    """Readable text of any document: the saved text file, or the indexed text, or the lecture transcript."""
    d = _doc(db, doc_id)
    text = None
    if d.path and Path(d.path).suffix.lower() in (".md", ".txt", ".markdown") and Path(d.path).is_file():
        text = Path(d.path).read_text(errors="replace")
    if not text:
        lec = db.scalar(select(Lecture).where(Lecture.document_id == d.id))
        if lec and lec.segments:
            text = "\n".join(f"[{lectures.fmt_time(seg.start_s)}] {seg.text}" for seg in lec.segments)
    if not text:
        chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == d.id).order_by(DocumentChunk.id))
        text = "\n\n".join(c.text for c in chunks)
    return {"document_id": d.id, "title": d.title, "text": text or ""}


# ---------- lectures ----------

@router.get("/lectures")
def list_lectures(course_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Lecture).order_by(Lecture.id.desc())
    if course_id:
        q = q.where(Lecture.course_id == course_id)
    return [{**lectures.lecture_out(x), "course_id": x.course_id, "summary": x.summary,
             "has_audio": bool(x.audio_path and Path(x.audio_path).is_file())} for x in db.scalars(q)]


class LectureUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    summary: str | None = Field(default=None, max_length=200_000)
    course_id: int | None = None


@router.patch("/lectures/{lecture_id}")
def update_lecture(lecture_id: int, data: LectureUpdate, db: Session = Depends(get_db)):
    from app.db.models import Course
    x = db.get(Lecture, lecture_id)
    if x is None:
        raise HTTPException(404, "No such lecture")
    patch = data.model_dump(exclude_unset=True)
    if "course_id" in patch and patch["course_id"] is not None and db.get(Course, patch["course_id"]) is None:
        raise HTTPException(422, "No such course")
    for k, v in patch.items():
        setattr(x, k, v)
    db.commit()
    return {**lectures.lecture_out(x), "course_id": x.course_id, "summary": x.summary,
            "has_audio": bool(x.audio_path and Path(x.audio_path).is_file())}


@router.delete("/lectures/{lecture_id}")
def delete_lecture(lecture_id: int, db: Session = Depends(get_db)):
    try:
        return {"deleted": lectures.delete_lecture(db, lecture_id)}
    except lectures.LectureError as e:
        raise HTTPException(404, str(e))


@router.get("/lectures/{lecture_id}/audio")
def lecture_audio(lecture_id: int, db: Session = Depends(get_db)):
    x = db.get(Lecture, lecture_id)
    if x is None or not x.audio_path or not Path(x.audio_path).is_file():
        raise HTTPException(404, "The recording file is missing")
    return FileResponse(x.audio_path, filename=Path(x.audio_path).name)


@router.post("/lectures")
async def upload_lecture(request: Request, course_id: int | None = None, title: str | None = None,
                         db: Session = Depends(get_db)):
    name = unquote(request.headers.get("x-filename") or "lecture.m4a")
    data = await request.body()
    if not data:
        raise HTTPException(422, "Empty file")
    try:
        x, created = lectures.add_lecture(db, data, name, course_id=course_id, title=title)
    except lectures.LectureError as e:
        raise HTTPException(422, str(e))
    return {**lectures.lecture_out(x), "created": created}


# ---------- flashcards ----------

@router.get("/flashcards/due")
def due(course_id: int | None = None, db: Session = Depends(get_db)):
    return {"cards": [study.card_out(c) for c in study.due_cards(db, course_id, limit=50)],
            "stats": study.deck_stats(db, course_id)}


class ReviewIn(BaseModel):
    grade: int = Field(ge=0, le=5)


@router.post("/flashcards/{card_id}/review")
def review(card_id: int, data: ReviewIn, db: Session = Depends(get_db)):
    try:
        return study.review(db, card_id, data.grade)
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.delete("/flashcards/{card_id}")
def delete_card(card_id: int, db: Session = Depends(get_db)):
    c = db.get(Flashcard, card_id)
    if c is None:
        raise HTTPException(404, "No such card")
    db.delete(c)
    db.commit()
    return {"deleted": card_id}


# ---------- grades ----------

@router.get("/grades")
def grades(db: Session = Depends(get_db)):
    return {"courses": [gr.course_grade(db, c) for c in actx.courses(db)], "gpa": gr.gpa(db),
            "trends": gr.trends(db)}


@router.get("/grades/history")
def grade_history(course_id: int | None = None, db: Session = Depends(get_db)):
    return gr.history(db, course_id)


class RequiredIn(BaseModel):
    course_id: int
    target: str
    item: str = "Final"
    assume_others: float | None = Field(default=None, ge=0, le=100)


@router.post("/grades/required")
def required(data: RequiredIn, db: Session = Depends(get_db)):
    from app.db.models import Course
    c = db.get(Course, data.course_id)
    if c is None:
        raise HTTPException(404, "No such course")
    try:
        return gr.required_score(db, c, data.target, data.item, data.assume_others)
    except gr.NeedInfo as e:
        return {"need_information": str(e)}


# ---------- settings ----------

@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return acad.get(db).model_dump()


@router.put("/settings")
def put_settings(patch: dict, db: Session = Depends(get_db)):
    unknown = set(patch) - set(acad.AcademicSettings.model_fields)
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
    try:
        return acad.save(db, patch).model_dump()
    except ValueError as e:
        raise HTTPException(422, str(e).splitlines()[-1])
