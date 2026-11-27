"""Priority engine: a 0–100 score per open assignment from weighted factors, with the reasons spelled out.

Factors (each 0..1, weights in Settings → Academics):
- deadline:   1 when overdue; otherwise falls linearly from 1 (due now) to 0 (14+ days away)
- weight:     share of the grade — Canvas points relative to your biggest open item, or the grade category weight,
              or the type (exam > project > assignment > quiz) when nothing else is known
- effort:     work left vs. time left (remaining minutes ÷ roughly 2 h per day until the deadline), capped at 1
- difficulty: your 1–5 rating (3 if unset)
- progress:   how much is NOT done yet (steps)
- course:     course importance (Settings; credits count when set), 1 = normal
score = Σ weightᵢ·factorᵢ / Σ weightᵢ × 100. Python computes all of it; the model only explains it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic import breakdown as bd
from app.academic import settings as acad_settings
from app.db.models import Assignment, CanvasAssignment, Course, GradeCategory, utcnow

TYPE_WEIGHT = {"exam": 1.0, "project": 0.8, "assignment": 0.5, "quiz": 0.35}
DAILY_CAPACITY_MIN = 120


@dataclass
class Scored:
    assignment: Assignment
    score: float
    group: str
    factors: dict[str, float]
    remaining_min: int
    reasons: list[str] = field(default_factory=list)


def _category_weight(db: Session, a: Assignment) -> float | None:
    cats = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == a.course_id)))
    title = a.title.lower()
    for c in cats:
        if any(w in title for w in (c.match or [])) or c.name.lower().rstrip("s") in title:
            return c.weight
    return None


def score_all(db: Session, now: datetime | None = None, horizon_days: int | None = None) -> list[Scored]:
    now = now or utcnow()
    s = acad_settings.get(db)
    w = s.weights.model_dump()
    total_w = sum(w.values()) or 1
    rows = list(db.scalars(select(Assignment).join(Course).where(Assignment.completed.is_(False),
                                                                 Course.archived.is_(False))))
    if horizon_days is not None:
        rows = [a for a in rows if a.due_at is None or (a.due_at - now).days <= horizon_days]
    points = {a.id: (db.get(CanvasAssignment, a.canvas_assignment_id).points_possible
                     if a.canvas_assignment_id and db.get(CanvasAssignment, a.canvas_assignment_id) else None)
              for a in rows}
    max_points = max([p for p in points.values() if p] or [0])
    out = []
    for a in rows:
        steps = a.milestones
        if steps:
            total = sum(m.minutes for m in steps) or 1
            remaining = sum(m.minutes for m in steps if not m.done)
            progress_left = remaining / total
        else:
            remaining, _ = bd.estimate(db, a)
            progress_left = 1.0
        if a.due_at is None:
            days_left, f_deadline = None, 0.1
        else:
            days_left = (a.due_at - now).total_seconds() / 86400
            f_deadline = 1.0 if days_left <= 0 else max(0.0, 1 - min(days_left, 14) / 14)
        cat_w = _category_weight(db, a)
        if points[a.id] and max_points:
            f_weight, weight_why = points[a.id] / max_points, f"worth {points[a.id]:g} points"
        elif cat_w is not None:
            f_weight, weight_why = min(1.0, cat_w / 40), f"its category is {cat_w:g}% of the course grade"
        else:
            f_weight, weight_why = TYPE_WEIGHT.get(a.kind, 0.5), f"it's {'an' if a.kind[0] in 'aeiou' else 'a'} {a.kind}"
        capacity = max(60.0, (days_left or 14) * DAILY_CAPACITY_MIN)
        f_effort = min(1.0, remaining / capacity)
        f_diff = ((a.difficulty or 3) - 1) / 4
        imp = s.course_importance.get(str(a.course_id))
        if imp is None and a.course and a.course.credits:
            imp = min(2.0, max(0.5, a.course.credits / 3))
        imp = imp or 1.0
        f_course = (imp - 0.5) / 1.5
        f = {"deadline": f_deadline, "weight": f_weight, "effort": f_effort, "difficulty": f_diff,
             "progress": progress_left, "course": f_course}
        score = round(sum(w[k] * f[k] for k in f) / total_w * 100, 1)
        if days_left is not None and days_left <= 0:
            group = "overdue"
        elif a.kind == "exam":
            group = "exam preparation"
        elif days_left is not None and days_left <= 2:
            group = "urgent"
        elif a.kind == "project" and (days_left is None or days_left > 7):
            group = "long-term project"
        elif score >= 55:
            group = "important"
        else:
            group = "low priority"
        reasons = []
        if days_left is None:
            reasons.append("no due date")
        elif days_left <= 0:
            reasons.append(f"overdue by {abs(days_left):.1f} days")
        else:
            reasons.append(f"due in {days_left:.1f} days")
        reasons.append(weight_why)
        reasons.append(f"about {remaining // 60} h {remaining % 60} min of work left")
        if steps:
            reasons.append(f"{round(100 * (1 - progress_left))}% done")
        if a.difficulty:
            reasons.append(f"difficulty {a.difficulty}/5")
        if imp != 1.0:
            reasons.append(f"course importance ×{imp:g}")
        out.append(Scored(a, score, group, {k: round(v, 2) for k, v in f.items()}, remaining, reasons))
    out.sort(key=lambda x: -x.score)
    return out


def explain(x: Scored, tz) -> dict:
    from app.academic.context import when
    return {"assignment_id": x.assignment.id, "title": x.assignment.title, "course": x.assignment.course_name,
            "due": when(x.assignment.due_at, tz), "score": x.score, "group": x.group,
            "why": "; ".join(x.reasons), "factors": x.factors, "remaining_minutes": x.remaining_min}
