"""Task business logic. Used by both the REST API and (later) the AI tools."""

from datetime import datetime

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app.db.models import Priority, Task, TaskStatus, utcnow
from app.schemas.tasks import StatusFilter, TaskCreate, TaskSort, TaskUpdate


from app.services.common import NotFound  # noqa: E402  (re-exported for the router)


_PRIORITY_RANK = case(
    {Priority.low.value: 0, Priority.medium.value: 1, Priority.high.value: 2, Priority.urgent.value: 3},
    value=Task.priority,
)


def list_tasks(
    db: Session,
    *,
    status: StatusFilter | None = None,
    priority: Priority | None = None,
    q: str | None = None,
    due_before: datetime | None = None,
    due_after: datetime | None = None,
    course_id: int | None = None,
    sort: TaskSort = "due_at",
    limit: int = 200,
) -> list[Task]:
    stmt = select(Task)
    now = utcnow()
    if status == "overdue":
        stmt = stmt.where(Task.status != TaskStatus.completed, Task.due_at.is_not(None), Task.due_at < now)
    elif status == "open":
        stmt = stmt.where(Task.status != TaskStatus.completed)
    elif status:
        stmt = stmt.where(Task.status == TaskStatus(status))
    if priority:
        stmt = stmt.where(Task.priority == priority)
    if q:
        like = f"%{q}%"  # passed as a bound parameter, not pasted into SQL -> no injection
        stmt = stmt.where(or_(Task.title.ilike(like), Task.description.ilike(like)))
    if due_before:
        stmt = stmt.where(Task.due_at < due_before)
    if due_after:
        stmt = stmt.where(Task.due_at >= due_after)
    if course_id is not None:
        stmt = stmt.where(Task.course_id == course_id)

    desc = sort.startswith("-")
    key = sort.lstrip("-")
    col = {"due_at": Task.due_at, "priority": _PRIORITY_RANK, "created_at": Task.created_at, "title": Task.title}[key]
    if key == "due_at":
        # Tasks without a due date go last either way.
        stmt = stmt.order_by(Task.due_at.is_(None), col.desc() if desc else col.asc())
    else:
        stmt = stmt.order_by(col.desc() if desc else col.asc())
    return list(db.scalars(stmt.order_by(Task.id).limit(limit)))


def get_task(db: Session, task_id: int) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise NotFound(f"Task {task_id} not found")
    return task


def _apply_completion(task: Task) -> None:
    if task.status == TaskStatus.completed and task.completed_at is None:
        task.completed_at = utcnow()
    elif task.status != TaskStatus.completed:
        task.completed_at = None


def create_task(db: Session, data: TaskCreate) -> Task:
    task = Task(**data.model_dump())
    _apply_completion(task)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def update_task(db: Session, task_id: int, data: TaskUpdate) -> Task:
    task = get_task(db, task_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(task, field, value)
    _apply_completion(task)
    db.commit()
    db.refresh(task)
    return task


def delete_task(db: Session, task_id: int) -> None:
    db.delete(get_task(db, task_id))
    db.commit()
