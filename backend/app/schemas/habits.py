from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.db.models import HabitFrequency, utcnow
from app.schemas.common import AwareDatetime


class HabitCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=50)
    frequency: HabitFrequency = HabitFrequency.daily
    target_per_period: int = Field(default=1, ge=1, le=7, description="Times per week (weekly habits); 1 for daily")
    target_value: float | None = Field(default=None, gt=0, description="e.g. 120 for 'study 120 minutes'")
    unit: str | None = Field(default=None, max_length=20)
    active: bool = True


class HabitUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=50)
    frequency: HabitFrequency | None = None
    target_per_period: int | None = Field(default=None, ge=1, le=7)
    target_value: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=20)
    active: bool | None = None


class HabitStats(BaseModel):
    streak_unit: Literal["days", "weeks"]
    current_streak: int
    longest_streak: int
    done_today: bool
    today_value: float | None
    period_progress: int  # completions in the current week (weekly habits) or today (0/1, daily)
    completion_rate_week: float  # 0..1
    completion_rate_month: float
    total_completions: int


class SessionStats(BaseModel):
    """Totals from recorded (completed) timer sessions. Today / week / month use the user's time zone and week start."""
    sessions: int
    total_seconds: int
    total_progress: float
    average_seconds: int | None
    today_seconds: int
    today_progress: float
    week_seconds: int
    week_progress: float
    month_seconds: int
    month_progress: float
    last_session_at: datetime | None


class HabitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str | None
    category: str | None
    frequency: HabitFrequency
    target_per_period: int
    target_value: float | None
    unit: str | None
    active: bool
    created_at: datetime
    stats: HabitStats | None = None
    session_stats: SessionStats | None = None


class HabitLogIn(BaseModel):
    value: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)


class HabitLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    day: date
    value: float | None
    note: str | None
    done: bool = True


SessionStatus = Literal["running", "paused", "stopped", "completed"]


class HabitSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    habit_id: int
    habit_name: str | None = None
    status: SessionStatus
    started_at: datetime
    ended_at: datetime | None
    timer_started_at: datetime | None
    tracked_seconds: int
    duration_seconds: int | None
    progress: float | None
    unit: str | None
    note: str | None

    @computed_field
    @property
    def elapsed_seconds(self) -> int:
        """Time on the clock: the saved duration once recorded, otherwise worked time so far (pauses excluded)."""
        if self.duration_seconds is not None:
            return self.duration_seconds
        running = int((utcnow() - self.timer_started_at).total_seconds()) if self.timer_started_at else 0
        return self.tracked_seconds + max(0, running)


class ActiveSession(BaseModel):
    session: HabitSessionOut | None


class SessionRecord(BaseModel):
    """Save a stopped session (or edit a recorded one)."""
    duration_seconds: int | None = Field(default=None, ge=0, le=24 * 3600)
    progress: float | None = Field(default=None, ge=0, le=1_000_000)
    note: str | None = Field(default=None, max_length=5000)
    started_at: AwareDatetime | None = None
    add_to_today: bool = False  # also add the progress to that day's habit log (only for habits with a target)


class SessionDay(BaseModel):
    day: date
    sessions: int
    seconds: int
    progress: float


class DayCompletion(BaseModel):
    day: date
    completed: int
    total: int


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    target_date: date | None = None
    progress: float = Field(default=0, ge=0, le=1)
    completed: bool = False


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    target_date: date | None = None
    progress: float | None = Field(default=None, ge=0, le=1)
    completed: bool | None = None


class GoalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    description: str | None
    target_date: date | None
    progress: float
    completed: bool
    created_at: datetime
