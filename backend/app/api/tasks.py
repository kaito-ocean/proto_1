from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.db.models import Priority
from app.db.session import get_db
from app.schemas.tasks import StatusFilter, TaskCreate, TaskOut, TaskSort, TaskUpdate
from app.services import tasks as svc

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
    db: Session = Depends(get_db),
):
    return svc.list_tasks(db, status=status, priority=priority, q=q, due_before=due_before,
                          due_after=due_after, course_id=course_id, sort=sort, limit=limit)


@router.post("", response_model=TaskOut, status_code=201)
def create_task(data: TaskCreate, db: Session = Depends(get_db)):
    return svc.create_task(db, data)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: int, db: Session = Depends(get_db)):
    try:
        return svc.get_task(db, task_id)
    except svc.NotFound as e:
        raise HTTPException(404, str(e))


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(task_id: int, data: TaskUpdate, db: Session = Depends(get_db)):
    try:
        return svc.update_task(db, task_id, data)
    except svc.NotFound as e:
        raise HTTPException(404, str(e))


@router.delete("/{task_id}", status_code=204)
def delete_task(task_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_task(db, task_id)
    except svc.NotFound as e:
        raise HTTPException(404, str(e))
    return Response(status_code=204)
