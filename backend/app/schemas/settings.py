import re
from typing import Literal
from zoneinfo import available_timezones

from pydantic import BaseModel, Field, field_validator, model_validator


class AISettings(BaseModel):
    ollama_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5:9b"
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=64, le=16384)
    context_length: int = Field(default=16384, ge=2048, le=131072)  # tools + notes need room
    think: bool = False  # qwen3.5 "thinking" mode: smarter on hard problems, much slower
    # Idle mode: quit Ollama after this many minutes without use; it starts again by itself when needed.
    idle_stop: bool = True
    idle_minutes: int = Field(default=10, ge=1, le=240)

    @field_validator("ollama_url")
    @classmethod
    def _url(cls, v: str) -> str:
        if not re.match(r"^https?://[^\s/]+(:\d+)?/?$", v):
            raise ValueError("Must look like http://127.0.0.1:11434")
        return v.rstrip("/")


def _clean_name(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split())  # trim and collapse spaces; an empty name means "not set"
    if len(v) > 50:
        raise ValueError("Name must be 50 characters or fewer")
    return v or None


class GeneralSettings(BaseModel):
    user_name: str | None = None  # what the assistant calls the user
    timezone: str = "UTC"
    auto_timezone: bool = True  # follow the Mac's time zone (it changes when you travel)
    date_format: Literal["MDY", "DMY", "YMD"] = "MDY"
    week_start: Literal["monday", "sunday"] = "monday"

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        if v not in available_timezones():
            raise ValueError(f"Unknown time zone: {v}")
        return v

    _name = field_validator("user_name")(classmethod(lambda cls, v: _clean_name(v)))


class AISettingsPatch(BaseModel):
    ollama_url: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=100)
    temperature: float | None = None
    max_tokens: int | None = None
    context_length: int | None = None
    think: bool | None = None
    idle_stop: bool | None = None
    idle_minutes: int | None = Field(default=None, ge=1, le=240)


class GeneralSettingsPatch(BaseModel):
    user_name: str | None = None
    timezone: str | None = None
    auto_timezone: bool | None = None
    date_format: Literal["MDY", "DMY", "YMD"] | None = None
    week_start: Literal["monday", "sunday"] | None = None


class Window(BaseModel):
    """A daily time range, local time, 24-hour HH:MM."""
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$", v):
            raise ValueError("Use 24-hour HH:MM, e.g. 09:30")
        return v

    @model_validator(mode="after")
    def _order(self):
        if self.end <= self.start:
            raise ValueError("A time range must end after it starts")
        return self


class BlockedTime(Window):
    days: list[int] = Field(default=[0, 1, 2, 3, 4, 5, 6], description="0 = Monday … 6 = Sunday")
    label: str = Field(default="Blocked", max_length=60)

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("days must be 0 (Monday) … 6 (Sunday)")
        return sorted(set(v))


class SchedulingPreferences(BaseModel):
    """How proto_1 looks for free time. Empty calendar time is NOT automatically available:
    only time inside these windows, on these days, minus blocked times, counts."""
    default_calendar_id: str | None = None
    working_hours: Window = Window(start="08:00", end="22:00")
    study_hours: list[Window] = [Window(start="09:00", end="12:00"), Window(start="14:00", end="18:00")]
    gym_hours: list[Window] = [Window(start="06:30", end="09:00"), Window(start="17:00", end="21:00")]
    blocked: list[BlockedTime] = []
    days_available: list[int] = [0, 1, 2, 3, 4, 5, 6]
    default_duration_min: int = Field(default=60, ge=5, le=720)
    buffer_min: int = Field(default=10, ge=0, le=120)
    min_free_min: int = Field(default=30, ge=5, le=480)
    confirm_before_creating: bool = True

    @field_validator("days_available")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("days must be 0 (Monday) … 6 (Sunday)")
        return sorted(set(v))
