"""Task business logic. Used by both the REST API and (later) the AI tools."""

import calendar
from datetime import datetime, timedelta

from sqlalchemy import String, and_, case, cast, delete, func, or_, select
from sqlalchemy.orm import Session, object_session

from app.db.models import DeletedTask, FocusSession, Priority, Task, TaskProject, TaskStatus, TaskSubtask, utcnow
from app.schemas.tasks import StatusFilter, TaskCreate, TaskSort, TaskUpdate, TaskView


from app.services.common import NotFound  # noqa: E402  (re-exported for the router)


_PRIORITY_RANK = case(
    {Priority.low.value: 0, Priority.medium.value: 1, Priority.high.value: 2, Priority.urgent.value: 3},
    value=Task.priority,
)


def overdue(t: Task, now: datetime | None = None) -> bool:
    now = now or utcnow()
    if t.status == TaskStatus.completed or t.due_at is None:
        return False
    return t.due_at + timedelta(days=1) <= now if t.due_has_time is False else t.due_at < now


def is_overdue(now, start_today):
    """SQL: open and past due. A date-only task (no time) is overdue only once its day has passed."""
    has_time = or_(Task.due_has_time.is_(None), Task.due_has_time.is_(True))
    return and_(Task.status != TaskStatus.completed, Task.due_at.is_not(None),
                or_(and_(has_time, Task.due_at < now), and_(~has_time, Task.due_at < start_today)))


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
    view: TaskView | None = None,
    project_id: int | None = None,
    tag: str | None = None,
    tz=None,
) -> list[Task]:
    stmt = select(Task)
    now = utcnow()
    from app.services.common import day_bounds, local_today, user_tz
    tz = tz or user_tz(db)
    start_today, end_today = day_bounds(local_today(tz), tz)
    if view:
        if view == "completed":
            stmt = stmt.where(Task.status == TaskStatus.completed)
        else:
            stmt = stmt.where(Task.status != TaskStatus.completed)
        if view == "inbox":
            stmt = stmt.where(Task.project_id.is_(None))
        elif view == "today":
            stmt = stmt.where(Task.due_at.is_not(None), Task.due_at < end_today)  # today + overdue
        elif view == "upcoming":
            stmt = stmt.where(Task.due_at >= end_today)
    if project_id is not None:
        stmt = stmt.where(Task.project_id == project_id)
    if tag:
        stmt = stmt.where(cast(Task.tags, String).ilike(f'%"{tag}"%'))
    if status == "overdue":
        stmt = stmt.where(is_overdue(now, start_today))
    elif status == "open":
        stmt = stmt.where(Task.status != TaskStatus.completed)
    elif status:
        stmt = stmt.where(Task.status == TaskStatus(status))
    if priority:
        stmt = stmt.where(Task.priority == priority)
    if q:
        like = f"%{q}%"  # passed as a bound parameter, not pasted into SQL -> no injection
        projects = select(TaskProject.id).where(TaskProject.name.ilike(like))
        stmt = stmt.where(or_(Task.title.ilike(like), Task.description.ilike(like), Task.category.ilike(like),
                              cast(Task.tags, String).ilike(like), Task.project_id.in_(projects)))
    if due_before:
        stmt = stmt.where(Task.due_at < due_before)
    if due_after:
        stmt = stmt.where(Task.due_at >= due_after)
    if course_id is not None:
        stmt = stmt.where(Task.course_id == course_id)

    if view == "completed" and sort == "due_at":
        return list(db.scalars(stmt.order_by(Task.completed_at.desc(), Task.id.desc()).limit(limit)))
    if sort == "smart":  # overdue first, then most important, then soonest; undated last; then manual order
        overdue = case((is_overdue(now, start_today), 0), else_=1)
        stmt = stmt.order_by(overdue, _PRIORITY_RANK.desc(), Task.due_at.is_(None), Task.due_at, Task.position,
                             Task.created_at)
        return list(db.scalars(stmt.order_by(Task.id).limit(limit)))
    if sort == "position":
        stmt = stmt.order_by(Task.position.is_(None), Task.position, Task.created_at)
        return list(db.scalars(stmt.order_by(Task.id).limit(limit)))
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
    """Every way a running timer stops comes through here: bank the stretch, and record it as a focus session
    (when it happened), so daily focus history is exact."""
    if task.timer_started_at is not None:
        now = utcnow()
        seconds = max(0, int((now - task.timer_started_at).total_seconds()))
        task.tracked_seconds = (task.tracked_seconds or 0) + seconds
        db = object_session(task)
        if db is not None and seconds > 0:
            db.add(FocusSession(task_id=task.id, task_title=task.title[:300], started_at=task.timer_started_at,
                                ended_at=now, seconds=seconds))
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
    was_done = task.completed_at is not None
    task.status = TaskStatus.completed
    _apply_completion(task)
    if not was_done:
        _spawn_repeat(db, task)
    db.commit()
    db.refresh(task)
    return task


def next_due(due: datetime, repeat: str, every: int = 1) -> datetime:
    every = max(1, every or 1)
    if repeat == "daily":
        return due + timedelta(days=every)
    if repeat == "weekdays":
        d = due + timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        return d
    if repeat == "weekly":
        return due + timedelta(weeks=every)
    if repeat == "monthly":
        m = due.month - 1 + every
        y, m = due.year + m // 12, m % 12 + 1
        return due.replace(year=y, month=m, day=min(due.day, calendar.monthrange(y, m)[1]))
    if repeat == "yearly":
        y = due.year + every
        return due.replace(year=y, day=min(due.day, calendar.monthrange(y, due.month)[1]))
    return due


def _spawn_repeat(db: Session, task: Task) -> Task | None:
    """Completing a repeating task creates the next one (same details, fresh subtasks, next due date)."""
    if not task.repeat:
        return None
    base = task.due_at or utcnow()
    nxt = next_due(base, task.repeat, task.repeat_every or 1)
    while nxt < utcnow() - timedelta(days=1):  # don't create a backlog of missed repeats
        nxt = next_due(nxt, task.repeat, task.repeat_every or 1)
    new = Task(title=task.title, description=task.description, due_at=nxt, priority=task.priority,
               category=task.category, estimated_minutes=task.estimated_minutes, course_id=task.course_id,
               project_id=task.project_id, tags=task.tags, due_has_time=task.due_has_time, position=task.position,
               repeat=task.repeat, repeat_every=task.repeat_every, remind_minutes=task.remind_minutes)
    new.subtasks = [TaskSubtask(title=s.title, position=s.position) for s in task.subtasks]
    db.add(new)
    task.repeat = None  # the finished copy no longer repeats; the new one carries the rule
    return new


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
    db.execute(delete(FocusSession).where(FocusSession.task_id == task.id))  # reset: that time doesn't count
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


def project_for_category(db: Session, category: str | None) -> int | None:
    if not category or not category.strip():
        return None
    p = db.scalar(select(TaskProject).where(func.lower(TaskProject.name) == category.strip().lower()))
    return p.id if p else None


def create_task(db: Session, data: TaskCreate) -> Task:
    fields = data.model_dump(exclude={"subtasks"})
    if fields.get("project_id") is None and fields.get("category"):
        fields["project_id"] = project_for_category(db, fields["category"])
    if fields.get("project_id") is not None and not db.get(TaskProject, fields["project_id"]):
        raise NotFound(f"Project {fields['project_id']} not found")
    task = Task(**fields)
    task.subtasks = [TaskSubtask(title=t.strip()[:300], position=i) for i, t in enumerate(data.subtasks or [])
                     if t.strip()]
    _apply_completion(task)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def update_task(db: Session, task_id: int, data: TaskUpdate) -> Task:
    task = get_task(db, task_id)
    was_done = task.completed_at is not None
    patch = data.model_dump(exclude_unset=True)
    if patch.get("project_id") is not None and not db.get(TaskProject, patch["project_id"]):
        raise NotFound(f"Project {patch['project_id']} not found")
    if "category" in patch and "project_id" not in patch and patch["category"]:
        pid = project_for_category(db, patch["category"])
        if pid:
            patch["project_id"] = pid
    for field, value in patch.items():
        setattr(task, field, value)
    _apply_completion(task)
    if not was_done and task.completed_at is not None:
        _spawn_repeat(db, task)
    db.commit()
    db.refresh(task)
    return task


SNAPSHOT_FIELDS = ("title", "description", "due_at", "priority", "category", "status", "estimated_minutes",
                   "course_id", "completed_at", "tracked_seconds", "first_started_at", "project_id", "tags",
                   "due_has_time", "position", "repeat", "repeat_every", "remind_minutes", "created_at")


def delete_task(db: Session, task_id: int) -> int:
    """Delete, keeping a copy for a day so Undo can restore it. Returns the copy's id."""
    task = get_task(db, task_id)
    _stop_timer(task)
    snap = {f: (v.isoformat() if isinstance(v, datetime) else (v.value if hasattr(v, "value") else v))
            for f in SNAPSHOT_FIELDS for v in [getattr(task, f)]}
    snap["subtasks"] = [{"title": s.title, "done": s.done, "position": s.position} for s in task.subtasks]
    copy = DeletedTask(snapshot=snap)
    db.add(copy)
    db.delete(task)
    db.commit()
    return copy.id


def restore_task(db: Session, deleted_id: int) -> Task:
    copy = db.get(DeletedTask, deleted_id)
    if copy is None:
        raise NotFound("That task can no longer be restored")
    snap = dict(copy.snapshot)
    subs = snap.pop("subtasks", [])
    for f in ("due_at", "completed_at", "first_started_at", "created_at"):
        if snap.get(f):
            snap[f] = datetime.fromisoformat(snap[f])
    if snap.get("project_id") and not db.get(TaskProject, snap["project_id"]):
        snap["project_id"] = None
    task = Task(**snap)
    task.subtasks = [TaskSubtask(**x) for x in subs]
    db.add(task)
    db.delete(copy)
    db.commit()
    db.refresh(task)
    return task


def prune_deleted(db: Session) -> int:
    old = list(db.scalars(select(DeletedTask).where(DeletedTask.deleted_at < utcnow() - timedelta(days=1))))
    for o in old:
        db.delete(o)
    db.commit()
    return len(old)


def duplicate_task(db: Session, task_id: int) -> Task:
    t = get_task(db, task_id)
    new = Task(**{f: getattr(t, f) for f in SNAPSHOT_FIELDS if f not in ("status", "completed_at", "tracked_seconds",
                                                                         "first_started_at", "created_at")})
    new.title = f"{t.title} (copy)"[:300]
    new.subtasks = [TaskSubtask(title=s.title, position=s.position) for s in t.subtasks]
    db.add(new)
    db.commit()
    db.refresh(new)
    return new


def reorder(db: Session, ids: list[int]) -> None:
    for i, tid in enumerate(ids):
        t = db.get(Task, tid)
        if t:
            t.position = float(i)
    db.commit()


# ---- subtasks (finishing the last one completes the task; reopening one reopens it) ----

def _sync_parent(db: Session, task: Task) -> None:
    subs = task.subtasks
    if not subs:
        return
    all_done = all(s.done for s in subs)
    if all_done and task.status != TaskStatus.completed:
        task.status = TaskStatus.completed
        _apply_completion(task)
        _spawn_repeat(db, task)
    elif not all_done and task.status == TaskStatus.completed:
        task.status = TaskStatus.paused if (task.tracked_seconds or 0) > 0 else TaskStatus.not_started
        _apply_completion(task)


def add_subtasks(db: Session, task_id: int, titles: list[str]) -> Task:
    task = get_task(db, task_id)
    start = max((s.position for s in task.subtasks), default=-1) + 1
    for i, t in enumerate(x.strip() for x in titles):
        if t:
            task.subtasks.append(TaskSubtask(title=t[:300], position=start + i))
    if task.status == TaskStatus.completed:
        _sync_parent(db, task)
    db.commit()
    db.refresh(task)
    return task


def update_subtask(db: Session, task_id: int, sub_id: int, title: str | None, done: bool | None,
                   position: float | None) -> Task:
    task = get_task(db, task_id)
    sub = next((s for s in task.subtasks if s.id == sub_id), None)
    if sub is None:
        raise NotFound("Subtask not found")
    if title:
        sub.title = title.strip()[:300]
    if position is not None:
        sub.position = position
    if done is not None and done != sub.done:
        sub.done = done
        _sync_parent(db, task)
    db.commit()
    db.refresh(task)
    return task


def delete_subtask(db: Session, task_id: int, sub_id: int) -> Task:
    task = get_task(db, task_id)
    sub = next((s for s in task.subtasks if s.id == sub_id), None)
    if sub is None:
        raise NotFound("Subtask not found")
    task.subtasks.remove(sub)
    db.commit()
    db.refresh(task)
    return task


# ---- projects ----

PALETTE = ["blue", "teal", "green", "amber", "orange", "purple", "pink", "indigo", "lime"]


def projects(db: Session) -> list[dict]:
    rows = list(db.scalars(select(TaskProject).order_by(TaskProject.position.is_(None), TaskProject.position,
                                                        TaskProject.name)))
    counts = dict(db.execute(select(Task.project_id, func.count()).where(Task.status != TaskStatus.completed)
                             .group_by(Task.project_id)).all())
    done = dict(db.execute(select(Task.project_id, func.count()).where(Task.status == TaskStatus.completed)
                           .group_by(Task.project_id)).all())
    return [{"id": p.id, "name": p.name, "icon": p.icon, "color": p.color, "position": p.position,
             "open_count": counts.get(p.id, 0), "done_count": done.get(p.id, 0)} for p in rows]


def create_project(db: Session, name: str, icon: str | None = None, color: str | None = None) -> TaskProject:
    from app.services.common import Invalid
    name = " ".join(name.split())[:80]
    if db.scalar(select(TaskProject).where(func.lower(TaskProject.name) == name.lower())):
        raise Invalid(f"There's already a project called “{name}”")
    n = db.scalar(select(func.count(TaskProject.id))) or 0
    p = TaskProject(name=name, icon=icon or "list.bullet", color=color or PALETTE[n % len(PALETTE)], position=float(n))
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def update_project(db: Session, pid: int, patch: dict) -> TaskProject:
    from app.services.common import Invalid
    p = db.get(TaskProject, pid)
    if p is None:
        raise NotFound("Project not found")
    if patch.get("name"):
        name = " ".join(patch["name"].split())[:80]
        clash = db.scalar(select(TaskProject).where(func.lower(TaskProject.name) == name.lower(), TaskProject.id != pid))
        if clash:
            raise Invalid(f"There's already a project called “{name}”")
        p.name = name
    for k in ("icon", "color", "position"):
        if k in patch and patch[k] is not None:
            setattr(p, k, patch[k])
    db.commit()
    db.refresh(p)
    return p


def delete_project(db: Session, pid: int, delete_tasks: bool = False) -> int:
    """Delete a project. Its tasks move to Inbox, unless delete_tasks (then they're deleted, with Undo copies)."""
    p = db.get(TaskProject, pid)
    if p is None:
        raise NotFound("Project not found")
    tasks = list(db.scalars(select(Task).where(Task.project_id == pid)))
    for t in tasks:
        if delete_tasks:
            delete_task(db, t.id)
        else:
            t.project_id = None
    db.delete(p)
    db.commit()
    return len(tasks)


def migrate_categories(db: Session) -> int:
    """Once: free-text categories become projects ("home" → Home) and their tasks move into them."""
    from app.db.models import Setting
    flag = db.get(Setting, "tasks_projects_migrated")
    if flag:
        return 0
    moved = 0
    for t in db.scalars(select(Task).where(Task.project_id.is_(None), Task.category.is_not(None))):
        name = t.category.strip()
        if not name:
            continue
        pid = project_for_category(db, name)
        if pid is None:
            pid = create_project(db, name[:1].upper() + name[1:]).id
        t.project_id = pid
        moved += 1
    db.add(Setting(key="tasks_projects_migrated", value={"done": True}))
    db.commit()
    return moved


# ---- Today overview ----

def overview(db: Session, now: datetime | None = None) -> dict:
    from app.services.common import day_bounds, local_today, user_tz
    from app.services import settings as settings_svc
    tz = user_tz(db)
    now = now or utcnow()
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    open_tasks = list(db.scalars(select(Task).where(Task.status != TaskStatus.completed)))
    today_tasks = [t for t in open_tasks if t.due_at and t.due_at < end]
    overdue = [t for t in open_tasks if t.due_at and (t.due_at < start or (t.due_has_time is not False and t.due_at < now))]
    upcoming_today = sorted((t for t in today_tasks if t.due_at >= now and t.due_has_time is not False),
                            key=lambda t: t.due_at)
    done_today = db.scalar(select(func.count(Task.id)).where(Task.completed_at >= start, Task.completed_at < end)) or 0
    week_start = start - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=7)
    week_done = db.scalar(select(func.count(Task.id)).where(Task.completed_at >= week_start,
                                                            Task.completed_at < week_end)) or 0
    week_open = sum(1 for t in open_tasks if t.due_at and t.due_at < week_end)
    hour = now.astimezone(tz).hour
    name = settings_svc.get_general(db).user_name
    greeting = ("Good morning" if 5 <= hour < 12 else "Good afternoon" if 12 <= hour < 17 else "Good evening") + \
               (f", {name}" if name else "")
    return {
        "date": today.isoformat(), "greeting": greeting, "remaining_today": len(today_tasks),
        "high_priority_today": sum(1 for t in today_tasks if t.priority in (Priority.high, Priority.urgent)),
        "overdue": len(overdue), "done_today": done_today,
        "next_deadline": upcoming_today[0].due_at if upcoming_today else None,
        "next_deadline_title": upcoming_today[0].title if upcoming_today else None,
        "week_done": week_done, "week_total": week_done + week_open,
        "counts": {
            "inbox": sum(1 for t in open_tasks if t.project_id is None),
            "today": len(today_tasks),
            "upcoming": sum(1 for t in open_tasks if t.due_at and t.due_at >= end),
            "all": len(open_tasks),
            "completed": db.scalar(select(func.count(Task.id)).where(Task.status == TaskStatus.completed)) or 0,
        },
    }
