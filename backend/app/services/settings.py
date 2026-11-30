"""Non-secret settings stored in the DB, with defaults from startup config."""

import os
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Config
from app.db.models import Setting
from app.schemas.settings import AISettings, GeneralSettings, SchedulingPreferences


def _system_timezone() -> str:
    if os.environ.get("TZ"):
        return os.environ["TZ"]
    try:  # macOS: /etc/localtime -> /var/db/timezone/zoneinfo/America/New_York
        return str(Path("/etc/localtime").resolve()).split("zoneinfo/", 1)[1]
    except (IndexError, OSError):
        return "UTC"


def _load(db: Session, key: str) -> dict:
    row = db.get(Setting, key)
    return row.value if row and isinstance(row.value, dict) else {}


def _save(db: Session, key: str, value: dict) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))
    db.commit()


def get_ai(db: Session, config: Config) -> AISettings:
    defaults = {"ollama_url": config.ollama_url, "model": config.ollama_model}
    return AISettings(**{**defaults, **_load(db, "ai")})


def update_ai(db: Session, config: Config, patch: dict) -> AISettings:
    merged = AISettings(**{**get_ai(db, config).model_dump(), **patch})  # re-validates everything
    _save(db, "ai", merged.model_dump())
    return merged


def get_general(db: Session) -> GeneralSettings:
    """With automatic time zone on (the default), the zone is read from the Mac on every call, so a change
    (travel, or the Mac's own "set time zone automatically") applies at once to reminders, briefings and AI."""
    stored = _load(db, "general")
    if stored.get("auto_timezone", True):
        stored = {**stored, "timezone": _system_timezone()}
    try:
        return GeneralSettings(**{"timezone": _system_timezone(), **stored})
    except ValueError:
        return GeneralSettings(**{**stored, "timezone": "UTC"})


def update_general(db: Session, patch: dict) -> GeneralSettings:
    if "timezone" in patch and "auto_timezone" not in patch:
        patch = {**patch, "auto_timezone": False}  # picking a zone by hand turns automatic off
    merged = GeneralSettings(**{**get_general(db).model_dump(), **patch})
    _save(db, "general", merged.model_dump())
    return get_general(db)


def get_scheduling(db: Session) -> SchedulingPreferences:
    try:
        return SchedulingPreferences(**_load(db, "scheduling"))
    except ValueError:
        return SchedulingPreferences()


def update_scheduling(db: Session, patch: dict) -> SchedulingPreferences:
    merged = SchedulingPreferences(**{**get_scheduling(db).model_dump(), **patch})
    _save(db, "scheduling", merged.model_dump())
    return merged
