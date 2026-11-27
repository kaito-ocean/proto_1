"""Academic settings (Settings → Academics). Stored in the `settings` table under "academic"."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.db.models import Setting

KEY = "academic"

DEFAULT_SCALE = [  # letter, minimum percent, grade points (US 4.0 scale; change to your university's)
    {"letter": "A", "min": 93, "points": 4.0}, {"letter": "A-", "min": 90, "points": 3.7},
    {"letter": "B+", "min": 87, "points": 3.3}, {"letter": "B", "min": 83, "points": 3.0},
    {"letter": "B-", "min": 80, "points": 2.7}, {"letter": "C+", "min": 77, "points": 2.3},
    {"letter": "C", "min": 73, "points": 2.0}, {"letter": "C-", "min": 70, "points": 1.7},
    {"letter": "D+", "min": 67, "points": 1.3}, {"letter": "D", "min": 63, "points": 1.0},
    {"letter": "D-", "min": 60, "points": 0.7}, {"letter": "F", "min": 0, "points": 0.0},
]


class PriorityWeights(BaseModel):
    """How much each factor counts in the priority score (0–100 each; they're normalised)."""
    deadline: float = Field(default=35, ge=0, le=100)
    weight: float = Field(default=20, ge=0, le=100)      # share of the course grade / points
    effort: float = Field(default=15, ge=0, le=100)      # remaining work vs. time left
    difficulty: float = Field(default=10, ge=0, le=100)
    progress: float = Field(default=10, ge=0, le=100)    # less done = more urgent
    course: float = Field(default=10, ge=0, le=100)      # course importance (credits / your setting)


class AcademicSettings(BaseModel):
    weights: PriorityWeights = PriorityWeights()
    session_minutes: int = Field(default=50, ge=15, le=240, description="Length of one study session")
    break_minutes: int = Field(default=10, ge=0, le=60)
    min_session_minutes: int = Field(default=25, ge=10, le=120)
    max_study_hours_per_day: float = Field(default=5, ge=0.5, le=14)
    plan_days: int = Field(default=7, ge=1, le=21)
    grading_scale: list[dict] = Field(default_factory=lambda: [dict(x) for x in DEFAULT_SCALE])
    reminder_days: list[int] = Field(default_factory=lambda: [7, 3, 1, 0], description="Days before deadlines/exams")
    remind_assignments: bool = True
    remind_exams: bool = True
    remind_milestones: bool = True
    remind_sessions: bool = True
    remind_flashcards: bool = True
    weekly_report: bool = True        # Sunday, with the evening review
    monthly_report: bool = True       # on the 1st, with the evening review
    embed_model: str = "nomic-embed-text"
    whisper_model: str = "small"
    whisper_device: str = Field(default="cpu", pattern="^(cpu|auto|mps)$")
    course_importance: dict[str, float] = Field(default_factory=dict)  # course id → 0.5 … 2 (default 1)

    @field_validator("reminder_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 60 for d in v):
            raise ValueError("Reminder days must be between 0 and 60")
        return sorted(set(v), reverse=True)

    @field_validator("grading_scale")
    @classmethod
    def _scale(cls, v: list[dict]) -> list[dict]:
        rows = sorted(({"letter": str(r["letter"]), "min": float(r["min"]), "points": float(r["points"])} for r in v),
                      key=lambda r: -r["min"])
        if not rows or rows[-1]["min"] > 0:
            raise ValueError("The grading scale needs a lowest grade starting at 0%")
        return rows


def get(db: Session) -> AcademicSettings:
    row = db.get(Setting, KEY)
    try:
        return AcademicSettings(**(row.value if row and isinstance(row.value, dict) else {}))
    except ValueError:
        return AcademicSettings()


def save(db: Session, patch: dict) -> AcademicSettings:
    current = get(db).model_dump()
    if "weights" in patch:
        patch = {**patch, "weights": {**current["weights"], **patch["weights"]}}
    merged = AcademicSettings(**{**current, **patch})
    row = db.get(Setting, KEY)
    if row:
        row.value = merged.model_dump()
    else:
        db.add(Setting(key=KEY, value=merged.model_dump()))
    db.commit()
    return merged
