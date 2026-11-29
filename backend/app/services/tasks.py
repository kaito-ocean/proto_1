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


def _stop_timer(task: Task) -> None:
    if task.timer_started_at is not None:
        task.tracked_seconds = (task.tracked_seconds or 0) + max(0, int((utcnow() - task.timer_started_at).total_seconds()))
        task.timer_started_at = None


def _apply_completion(task: Task) -> None:
    """Keep the timer consistent with the status, whichever way the status was changed (app, AI, Notion)."""
    if task.status == TaskStatus.completed and task.completed_at is None:
        task.completed_at = utcnow()
    elif task.status != TaskStatus.completed:
        task.completed_at = None
    if task.status == TaskStatus.in_progress:
        if task.timer_started_at is None:
            task.timer_started_at = utcnow()
            task.first_started_at = task.first_started_at or task.timer_started_at
    else:
        _stop_timer(task)


def start_task(db: Session, task_id: int) -> Task:
    """Start (or resume) working on a task. Only one timer runs at a time: others are paused."""
    task = get_task(db, task_id)
    for other in db.scalars(select(Task).where(Task.timer_started_at.is_not(None), Task.id != task_id)):
        other.status = TaskStatus.paused
        _apply_completion(other)
    task.status = TaskStatus.in_progress
    _apply_completion(task)
    db.commit()
    db.refresh(task)
    return task


def pause_task(db: Session, task_id: int) -> Task:
    task = get_task(db, task_id)
    if task.status == TaskStatus.in_progress:
        task.status = TaskStatus.paused
        _apply_completion(task)
        db.commit()
        db.refresh(task)
    return task


def complete_task(db: Session, task_id: int) -> Task:
    task = get_task(db, task_id)
    task.status = TaskStatus.completed
    _apply_completion(task)
    db.commit()
    db.refresh(task)
    return task


def reopen_task(db: Session, task_id: int) -> Task:
    """Un-complete: back to Paused if time was tracked (so it can be resumed), else Not started."""
    task = get_task(db, task_id)
    task.status = TaskStatus.paused if (task.tracked_seconds or 0) > 0 else TaskStatus.not_started
    _apply_completion(task)
    db.commit()
    db.refresh(task)
    return task


def reset_timer(db: Session, task_id: int) -> Task:
    task = get_task(db, task_id)
    task.timer_started_at, task.tracked_seconds, task.first_started_at = None, None, None
    if task.status in (TaskStatus.in_progress, TaskStatus.paused):
        task.status = TaskStatus.not_started
    db.commit()
    db.refresh(task)
    return task


def stats(db: Session) -> dict:
    tasks = list(db.scalars(select(Task)))
    now = utcnow()

    def actual(t: Task) -> int:
        run = int((now - t.timer_started_at).total_seconds()) if t.timer_started_at else 0
        return (t.tracked_seconds or 0) + max(0, run)

    tracked = [t for t in tasks if actual(t) > 0]
    done = [t for t in tracked if t.status == TaskStatus.completed]
    compared = [t for t in done if t.estimated_minutes]
    within = [t for t in compared if actual(t) <= t.estimated_minutes * 60]
    due_done = [t for t in tasks if t.status == TaskStatus.completed and t.due_at and t.completed_at]
    running = next((t.id for t in tasks if t.timer_started_at), None)
    return {
        "tracked_seconds": sum(actual(t) for t in tracked), "tasks_tracked": len(tracked),
        "completed_with_time": len(done),
        "average_seconds": round(sum(actual(t) for t in done) / len(done)) if done else None,
        "estimated_minutes_total": sum(t.estimated_minutes for t in compared),
        "actual_minutes_total": round(sum(actual(t) for t in compared) / 60),
        "within_estimate": len(within), "over_estimate": len(compared) - len(within),
        "completed_on_time": sum(1 for t in due_done if t.completed_at <= t.due_at),
        "completed_late": sum(1 for t in due_done if t.completed_at > t.due_at),
        "running_task_id": running,
    }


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
