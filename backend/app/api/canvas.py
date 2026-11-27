"""Canvas LMS endpoints for the Mac app (read-only data + connection management).

The token is held in memory only (the Mac app keeps it in the Keychain and hands it over after each start). No
endpoint returns it; status only says configured/connected. Every route here is behind the per-launch API token,
so only the Mac app (i.e. the owner) can reach them.
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import CanvasAssignment, CanvasCalendarEvent, CanvasCourse, CanvasSyllabus, CanvasSyncRun
from app.db.session import get_db
from app.integrations.canvas.academic import Academic, CanvasNotFound
from app.integrations.canvas.auth import CanvasConfigError
from app.integrations.canvas.client import CanvasError
from app.integrations.canvas.state import CanvasState, canvas_in_schedule
from app.integrations.canvas.sync_service import run_out
from app.services.common import local_today, user_tz

router = APIRouter(prefix="/canvas", tags=["canvas"])


def canvas_state(request: Request) -> CanvasState:
    return request.app.state.canvas


def academic(db: Session = Depends(get_db)) -> Academic:
    return Academic(db, user_tz(db), include_grades=True)


def _http(e: Exception) -> HTTPException:
    if isinstance(e, CanvasNotFound):
        return HTTPException(404, str(e))
    if isinstance(e, CanvasConfigError):
        return HTTPException(422, str(e))
    if isinstance(e, CanvasError):
        return HTTPException(502 if e.kind in ("network", "server") else 400, str(e))
    raise e


def status_dict(state: CanvasState, db: Session) -> dict:
    last = db.scalar(select(CanvasSyncRun).order_by(CanvasSyncRun.id.desc()).limit(1))
    last_ok = state.sync.last_ok(db)
    return {
        "configured": state.configured, "base_url": state.base_url, "user_name": state.user_name,
        "error": state.last_error, "syncing": state.sync.running,
        "sync_minutes": state.sync_minutes, "syllabus_hours": state.syllabus_hours,
        "school_mirror": state.school_mirror, "in_schedule": canvas_in_schedule(db),
        "last_sync": run_out(last), "last_successful_sync": run_out(last_ok),
        "counts": {
            "courses": db.scalar(select(func.count()).select_from(CanvasCourse).where(CanvasCourse.active.is_(True))),
            "assignments": db.scalar(select(func.count()).select_from(CanvasAssignment)
                                     .where(CanvasAssignment.removed.is_(False))),
            "events": db.scalar(select(func.count()).select_from(CanvasCalendarEvent)
                                .where(CanvasCalendarEvent.removed.is_(False))),
            "syllabuses": db.scalar(select(func.count()).select_from(CanvasSyllabus)
                                    .where(CanvasSyllabus.text.is_not(None))),
        },
        "read_only": True,
    }


class CredentialsIn(BaseModel):
    base_url: str = Field(max_length=300)
    token: SecretStr
    validate_token: bool = Field(default=True, alias="validate")


class SettingsIn(BaseModel):
    sync_minutes: int | None = Field(default=None, ge=5, le=1440)
    syllabus_hours: int | None = Field(default=None, ge=1, le=24 * 60)
    school_mirror: bool | None = None
    in_schedule: bool | None = None


@router.get("/status")
async def status(live: bool = False, state: CanvasState = Depends(canvas_state), db: Session = Depends(get_db)):
    out = status_dict(state, db)
    if live and state.configured:
        out.update(await state.check())
        out["error"] = state.last_error
    return out


@router.put("/credentials")
async def set_credentials(data: CredentialsIn, state: CanvasState = Depends(canvas_state),
                          db: Session = Depends(get_db)):
    try:
        await state.set_credentials(data.base_url, data.token, validate=data.validate_token)
    except (CanvasConfigError, CanvasError) as e:
        raise _http(e)
    return status_dict(state, db)


@router.delete("/credentials")
async def clear_credentials(forget_data: bool = False, state: CanvasState = Depends(canvas_state),
                            db: Session = Depends(get_db)):
    """Forget the token (and optionally the synced data). Nothing in Canvas changes."""
    await state.clear_credentials(forget_data=forget_data)
    return status_dict(state, db)


@router.put("/settings")
def update_settings(data: SettingsIn, state: CanvasState = Depends(canvas_state), db: Session = Depends(get_db)):
    state.save_settings(**data.model_dump(exclude_none=True))
    if data.school_mirror:  # turned on: copy what's already synced right away
        from app.integrations.canvas.school_mirror import mirror
        mirror(db)
    return status_dict(state, db)


@router.post("/sync")
async def sync(syllabus: bool | None = None, state: CanvasState = Depends(canvas_state)):
    result = await state.sync.run(trigger="manual", syllabus=syllabus)
    if result.get("status") == "not_configured":
        raise HTTPException(400, result["message"])
    return result


@router.post("/sync/syllabus")
async def sync_syllabus(state: CanvasState = Depends(canvas_state)):
    """Sync now and re-read every syllabus (they are otherwise refreshed less often)."""
    return await sync(syllabus=True, state=state)


@router.get("/sync/history")
def history(limit: int = 20, db: Session = Depends(get_db)):
    rows = db.scalars(select(CanvasSyncRun).order_by(CanvasSyncRun.id.desc()).limit(min(max(limit, 1), 100)))
    return [run_out(r) for r in rows]


# ---------- data (from the local copy) ----------

@router.get("/courses")
def courses(include_archived: bool = False, ac: Academic = Depends(academic)):
    return ac.get_all_courses(include_archived)


@router.get("/courses/{course_id}")
def course(course_id: int, ac: Academic = Depends(academic)):
    try:
        return ac.get_course_details(course_id)
    except CanvasNotFound as e:
        raise _http(e)


@router.get("/courses/{course_id}/syllabus")
def syllabus(course_id: int, topic: str | None = None, q: str | None = None, full: bool = False,
             ac: Academic = Depends(academic)):
    try:
        return ac.get_course_syllabus(course_id, topic=topic, question=q, full_text=full)
    except CanvasNotFound as e:
        raise _http(e)


@router.get("/courses/{course_id}/assignments")
def course_assignments(course_id: int, ac: Academic = Depends(academic)):
    try:
        return ac.get_course_assignments(course_id)
    except CanvasNotFound as e:
        raise _http(e)


@router.get("/assignments")
def assignments(filter: str = "upcoming", days: int = 7, ac: Academic = Depends(academic)):
    if filter == "upcoming":
        return ac.get_upcoming_assignments(min(max(days, 1), 120))
    if filter == "overdue":
        return ac.get_overdue_assignments()
    if filter == "all":
        return ac.get_all_assignments()
    raise HTTPException(422, "filter must be upcoming, overdue or all")


@router.get("/courses/{course_id}/assignments/{assignment_id}")
def assignment(course_id: int, assignment_id: int, ac: Academic = Depends(academic)):
    try:
        return ac.get_assignment_details(assignment_id, course_id)
    except CanvasNotFound as e:
        raise _http(e)


@router.get("/calendar")
def calendar(start: date | None = None, end: date | None = None, ac: Academic = Depends(academic)):
    start = start or local_today(ac.tz)
    end = end or start + timedelta(days=6)
    if end < start or (end - start).days > 180:
        raise HTTPException(422, "Use an end date after the start, at most 180 days later")
    return ac.get_canvas_calendar(start, end)


@router.get("/exams")
def exams(ac: Academic = Depends(academic)):
    return ac.get_exam_schedule()


@router.get("/schedule")
def schedule(ac: Academic = Depends(academic)):
    return ac.get_academic_schedule()
