import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models import Priority
from app.schemas.common import AwareDatetime

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class CourseMeeting(BaseModel):
    weekday: int = Field(ge=0, le=6, description="0 = Monday … 6 = Sunday")
    start: str = Field(description="HH:MM, local time")
    end: str
    location: str | None = Field(default=None, max_length=100)

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not _HHMM.match(v):
            raise ValueError("Use 24-hour HH:MM, e.g. 09:30")
        return v

    @model_validator(mode="after")
    def _order(self):
        if self.end <= self.start:
            raise ValueError("Class must end after it starts")
        return self


class CourseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    professor: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    semester: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    schedule: list[CourseMeeting] = []
    archived: bool = False


class CourseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    professor: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    semester: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    schedule: list[CourseMeeting] | None = None
    archived: bool | None = None


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    professor: str | None
    description: str | None
    semester: str | None
    color: str | None
    schedule: list[CourseMeeting] | None
    archived: bool
    created_at: datetime
    canvas_course_id: int | None = None  # set when this course comes from Canvas


AssignmentKind = Literal["assignment", "exam", "quiz", "project"]


class AssignmentCreate(BaseModel):
    course_id: int
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    kind: AssignmentKind = "assignment"
    due_at: AwareDatetime | None = None
    priority: Priority = Priority.medium
    completed: bool = False
    materials: list[str] = Field(default=[], max_length=50)


class AssignmentUpdate(BaseModel):
    course_id: int | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    kind: AssignmentKind | None = None
    due_at: AwareDatetime | None = None
    priority: Priority | None = None
    completed: bool | None = None
    materials: list[str] | None = None


class AssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    course_id: int
    course_name: str | None
    title: str
    description: str | None
    kind: str
    due_at: datetime | None
    priority: Priority
    completed: bool
    materials: list[str] | None
    created_at: datetime
    canvas_assignment_id: int | None = None  # set when this item comes from Canvas


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(default="", max_length=500_000)
    course_id: int | None = None
    lecture: str | None = Field(default=None, max_length=200)
    tags: list[str] = Field(default=[], max_length=30)


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = Field(default=None, max_length=500_000)
    course_id: int | None = None
    lecture: str | None = Field(default=None, max_length=200)
    tags: list[str] | None = None


class NoteSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    course_id: int | None
    course_name: str | None
    lecture: str | None
    tags: list[str] | None
    preview: str
    updated_at: datetime


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    content: str
    course_id: int | None
    course_name: str | None
    lecture: str | None
    tags: list[str] | None
    created_at: datetime
    updated_at: datetime
