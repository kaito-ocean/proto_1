from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import AwareDatetime


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    start_at: AwareDatetime
    end_at: AwareDatetime
    category: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=200)
    course_id: int | None = None
    task_id: int | None = None
    completed: bool = False

    @model_validator(mode="after")
    def _order(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    category: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=200)
    course_id: int | None = None
    task_id: int | None = None
    completed: bool | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    description: str | None
    start_at: datetime
    end_at: datetime
    category: str | None
    location: str | None
    course_id: int | None
    task_id: int | None
    completed: bool
    created_at: datetime
    updated_at: datetime


class ScheduleItem(BaseModel):
    """One block on the calendar: a saved event, or a class meeting generated from a course's weekly schedule."""
    id: str  # "event-12" or "class-3-2026-11-27-0"
    kind: Literal["event", "class", "google", "canvas"]  # canvas: Canvas calendar event (classes, exams…)
    event_id: int | None = None
    course_id: int | None = None
    title: str
    start_at: datetime
    end_at: datetime
    category: str | None = None
    location: str | None = None
    completed: bool = False
    conflicts_with: list[str] = []
    # Google Calendar items
    google_ref: int | None = None
    calendar_id: str | None = None
    calendar_name: str | None = None
    color: str | None = None
    all_day: bool = False
    recurring: bool = False
    transparent: bool = False  # "show as free" in Google: not busy
    writable: bool = False
