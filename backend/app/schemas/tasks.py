from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.db.models import Priority, TaskStatus, utcnow
from app.schemas.common import AwareDatetime


Repeat = Literal["daily", "weekdays", "weekly", "monthly", "yearly"]


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    due_at: AwareDatetime | None = None
    priority: Priority = Priority.medium
    category: str | None = Field(default=None, max_length=50)
    status: TaskStatus = TaskStatus.not_started
    estimated_minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    course_id: int | None = None
    project_id: int | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    due_has_time: bool | None = None
    repeat: Repeat | None = None
    repeat_every: int | None = Field(default=None, ge=1, le=365)
    remind_minutes: int | None = Field(default=None, ge=0, le=60 * 24 * 14)
    subtasks: list[str] | None = Field(default=None, max_length=50)


class TaskUpdate(BaseModel):
    """All fields optional: only the fields you send are changed."""
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    due_at: AwareDatetime | None = None
    priority: Priority | None = None
    category: str | None = Field(default=None, max_length=50)
    status: TaskStatus | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    course_id: int | None = None
    project_id: int | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    due_has_time: bool | None = None
    repeat: Repeat | None = None
    repeat_every: int | None = Field(default=None, ge=1, le=365)
    remind_minutes: int | None = Field(default=None, ge=0, le=60 * 24 * 14)


class ProjectRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    icon: str | None
    color: str | None


class SubtaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    done: bool
    position: float


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    description: str | None
    due_at: datetime | None
    priority: Priority
    category: str | None
    status: TaskStatus
    estimated_minutes: int | None
    course_id: int | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    timer_started_at: datetime | None = None
    tracked_seconds: int | None = None
    first_started_at: datetime | None = None
    project_id: int | None = None
    project: ProjectRef | None = None
    tags: list[str] | None = None
    due_has_time: bool | None = None
    position: float | None = None
    repeat: str | None = None
    repeat_every: int | None = None
    remind_minutes: int | None = None
    subtasks: list[SubtaskOut] = []

    @computed_field
    @property
    def is_overdue(self) -> bool:
        if self.status == TaskStatus.completed or self.due_at is None:
            return False
        if self.due_has_time is False:  # due on a day (stored as local midnight): overdue once that day is over
            return self.due_at + timedelta(days=1) <= utcnow()
        return self.due_at < utcnow()

    @computed_field
    @property
    def actual_seconds(self) -> int:
        """Time worked so far, including the stretch that's running now."""
        running = int((utcnow() - self.timer_started_at).total_seconds()) if self.timer_started_at else 0
        return (self.tracked_seconds or 0) + max(0, running)


class TaskStats(BaseModel):
    tracked_seconds: int
    tasks_tracked: int
    completed_with_time: int
    average_seconds: int | None
    estimated_minutes_total: int
    actual_minutes_total: int
    within_estimate: int
    over_estimate: int
    completed_on_time: int
    completed_late: int
    running_task_id: int | None


class ProjectIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    icon: str | None = Field(default=None, max_length=60)
    color: str | None = Field(default=None, max_length=20)
    position: float | None = None


class ProjectOut(BaseModel):
    id: int
    name: str
    icon: str | None
    color: str | None
    position: float | None
    open_count: int
    done_count: int


class SubtaskIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    done: bool | None = None
    position: float | None = None


class TaskOverview(BaseModel):
    date: str
    greeting: str
    remaining_today: int
    high_priority_today: int
    overdue: int
    done_today: int
    next_deadline: datetime | None
    next_deadline_title: str | None
    week_done: int
    week_total: int
    counts: dict[str, int]          # inbox, today, upcoming, all, completed


TaskView = Literal["inbox", "today", "upcoming", "all", "completed"]
TaskSort = Literal["due_at", "-due_at", "priority", "-priority", "created_at", "-created_at", "title", "position",
                   "smart"]
StatusFilter = Literal["not_started", "in_progress", "paused", "completed", "overdue", "open"]
