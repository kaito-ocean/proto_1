import re
from typing import Literal
from zoneinfo import available_timezones

from pydantic import BaseModel, Field, field_validator


class AISettings(BaseModel):
    ollama_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5:9b"
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=64, le=16384)
    context_length: int = Field(default=16384, ge=2048, le=131072)  # tools + notes need room
    think: bool = False  # qwen3.5 "thinking" mode: smarter on hard problems, much slower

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


class GeneralSettingsPatch(BaseModel):
    user_name: str | None = None
    timezone: str | None = None
    date_format: Literal["MDY", "DMY", "YMD"] | None = None
    week_start: Literal["monday", "sunday"] | None = None
