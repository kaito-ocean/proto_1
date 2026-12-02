from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import Priority
from app.db.session import get_db
from app.schemas.tasks import (ProjectIn, ProjectOut, StatusFilter, SubtaskIn, TaskCreate, TaskOut, TaskOverview,
                               TaskSort, TaskStats, TaskUpdate, TaskView)
from app.services import settings as settings_svc
from app.services import task_ai
from app.services import task_parse
from app.services import tasks as svc
from app.services.common import user_tz
from app.services.llm.base import ModelOptions

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskOut])
def list_tasks(
    status: StatusFilter | None = None,
    priority: Priority | None = None,
    q: str | None = Query(default=None, max_length=200),
    due_before: datetime | None = None,
    due_after: datetime | None = None,
    course_id: int | None = None,
    sort: TaskSort = "due_at",
    limit: int = Query(default=200, ge=1, le=1000),
    view: TaskView | None = None,
    project_id: int | None = None,
    tag: str | None = Query(default=None, max_length=60),
    db: Session = Depends(get_db),
):
    return svc.list_tasks(db, status=status, priority=priority, q=q, due_before=due_before,
                          due_after=due_after, course_id=course_id, sort=sort, limit=limit, view=view,
                          project_id=project_id, tag=tag)


@router.post("", response_model=TaskOut, status_code=201)
def create_task(data: TaskCreate, db: Session = Depends(get_db)):
    return svc.create_task(db, data)


@router.get("/stats", response_model=TaskStats)
def task_stats(db: Session = Depends(get_db)):
    return svc.stats(db)


@router.get("/overview", response_model=TaskOverview)
def overview(db: Session = Depends(get_db)):
    return svc.overview(db)


class ParseIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/parse")
def parse(body: ParseIn, db: Session = Depends(get_db)):
    """Preview what quick add understood ("Essay tomorrow 5pm !high #school") without creating anything."""
    return task_parse.parse(body.text, db, user_tz(db))


@router.post("/quick", response_model=TaskOut, status_code=201)
def quick_add(body: ParseIn, db: Session = Depends(get_db)):
    r = task_parse.parse(body.text, db, user_tz(db))
    return svc.create_task(db, TaskCreate(
        title=r["title"][:300], due_at=r["due_at"], due_has_time=r["due_has_time"],
        priority=r["priority"] or Priority.medium, project_id=r["project_id"], tags=r["tags"] or None,
        repeat=r["repeat"], repeat_every=r["repeat_every"]))


class ReorderIn(BaseModel):
    ids: list[int] = Field(max_length=2000)


@router.post("/reorder")
def reorder(body: ReorderIn, db: Session = Depends(get_db)):
    svc.reorder(db, body.ids)
    return {"ok": True}


@router.post("/restore/{deleted_id}", response_model=TaskOut)
def restore(deleted_id: int, db: Session = Depends(get_db)):
    """Undo a delete (copies are kept for a day)."""
    return svc.restore_task(db, deleted_id)


# ---- projects ----

@router.get("/projects", response_model=list[ProjectOut])
def projects(db: Session = Depends(get_db)):
    return svc.projects(db)


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    if not body.name:
        raise HTTPException(422, "Give the project a name")
    p = svc.create_project(db, body.name, body.icon, body.color)
    return next(x for x in svc.projects(db) if x["id"] == p.id)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, body: ProjectIn, db: Session = Depends(get_db)):
    svc.update_project(db, project_id, body.model_dump(exclude_unset=True))
    return next(x for x in svc.projects(db) if x["id"] == project_id)


@router.delete("/projects/{project_id}")
def delete_project(project_id: int, delete_tasks: bool = False, db: Session = Depends(get_db)):
    """Tasks move to Inbox unless delete_tasks=true."""
    return {"tasks": svc.delete_project(db, project_id, delete_tasks)}


# ---- AI helpers (suggestions only) ----

def _opts(request: Request, db: Session, max_tokens: int = 300) -> ModelOptions:
    ai = settings_svc.get_ai(db, request.app.state.config)
    return ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=0.3, max_tokens=max_tokens,
                        context_length=ai.context_length, think=False)


@router.get("/what-next")
def what_next(db: Session = Depends(get_db)):
    return task_ai.what_next(db) or {"task_id": None, "title": None, "reason": "You're all caught up."}


@router.get("/plan-day")
def plan_day(db: Session = Depends(get_db)):
    return task_ai.plan_day(db)


@router.post("/{task_id}/suggest-subtasks")
async def suggest_subtasks(task_id: int, request: Request, db: Session = Depends(get_db)):
    try:
        steps = await task_ai.suggest_subtasks(db, svc.get_task(db, task_id), request.app.state.llm,
                                               _opts(request, db))
    except task_ai.AIUnavailable as e:
        raise HTTPException(503, f"The local AI couldn't suggest steps right now ({e}).")
    return {"steps": steps}


@router.post("/{task_id}/suggest-priority")
async def suggest_priority(task_id: int, request: Request, db: Session = Depends(get_db)):
    return await task_ai.suggest_priority(db, svc.get_task(db, task_id), request.app.state.llm,
                                          _opts(request, db, 120))


# ---- one task ----

@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: int, db: Session = Depends(get_db)):
    return svc.get_task(db, task_id)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(task_id: int, data: TaskUpdate, db: Session = Depends(get_db)):
    return svc.update_task(db, task_id, data)


@router.delete("/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    """Returns restore_id: POST /tasks/restore/{restore_id} undoes it."""
    return {"restore_id": svc.delete_task(db, task_id)}


@router.post("/{task_id}/duplicate", response_model=TaskOut, status_code=201)
def duplicate(task_id: int, db: Session = Depends(get_db)):
    return svc.duplicate_task(db, task_id)


class SubtasksIn(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=50)


@router.post("/{task_id}/subtasks", response_model=TaskOut, status_code=201)
def add_subtasks(task_id: int, body: SubtasksIn, db: Session = Depends(get_db)):
    return svc.add_subtasks(db, task_id, body.titles)


@router.patch("/{task_id}/subtasks/{sub_id}", response_model=TaskOut)
def update_subtask(task_id: int, sub_id: int, body: SubtaskIn, db: Session = Depends(get_db)):
    return svc.update_subtask(db, task_id, sub_id, body.title, body.done, body.position)


@router.delete("/{task_id}/subtasks/{sub_id}", response_model=TaskOut)
def delete_subtask(task_id: int, sub_id: int, db: Session = Depends(get_db)):
    return svc.delete_subtask(db, task_id, sub_id)


@router.post("/{task_id}/{action}", response_model=TaskOut)
def task_action(task_id: int, action: Literal["start", "pause", "complete", "reopen", "reset-timer"],
                db: Session = Depends(get_db)):
    """Start / pause (or resume with start) / complete / reopen a task; reset-timer clears tracked time."""
    fn = {"start": svc.start_task, "pause": svc.pause_task, "complete": svc.complete_task,
          "reopen": svc.reopen_task, "reset-timer": svc.reset_timer}[action]
    return fn(db, task_id)
