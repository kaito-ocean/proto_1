from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import HabitFrequency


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


class HabitLogIn(BaseModel):
    value: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)


class HabitLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    day: date
    value: float | None
    note: str | None
    done: bool = True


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
