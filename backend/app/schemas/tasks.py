from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.db.models import Priority, TaskStatus, utcnow
from app.schemas.common import AwareDatetime


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    due_at: AwareDatetime | None = None
    priority: Priority = Priority.medium
    category: str | None = Field(default=None, max_length=50)
    status: TaskStatus = TaskStatus.not_started
    estimated_minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    course_id: int | None = None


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

    @computed_field
    @property
    def is_overdue(self) -> bool:
        return self.status != TaskStatus.completed and self.due_at is not None and self.due_at < utcnow()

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


TaskSort = Literal["due_at", "-due_at", "priority", "-priority", "created_at", "-created_at", "title"]
StatusFilter = Literal["not_started", "in_progress", "paused", "completed", "overdue", "open"]
