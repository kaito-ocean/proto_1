"""Keeps academic information off the Dashboard (and only the Dashboard).

The Academics tab, Canvas sync and the academic tables are untouched; this only decides what the Dashboard's data
service passes on. Rules:
- Classes, Canvas calendar events and events linked to a course, or with the "study" / "class" category, are
  academic. They still take up time, so they stay in the schedule as an anonymous "Busy" block (no title, course,
  location or calendar name) and free time stays correct.
- Tasks linked to a course are left out completely.
"""

from app.db.models import Task
from app.schemas.schedule import ScheduleItem

ACADEMIC_EVENT_CATEGORIES = {"study", "class"}
BUSY_TITLE = "Busy"
BUSY_CATEGORY = "busy"


def is_academic_item(it: ScheduleItem) -> bool:
    return (it.kind in ("class", "canvas") or it.course_id is not None
            or (it.category or "").strip().lower() in ACADEMIC_EVENT_CATEGORIES)


def is_academic_task(t: Task) -> bool:
    return t.course_id is not None


def anonymize(items: list[ScheduleItem]) -> list[ScheduleItem]:
    """Academic items become plain "Busy" blocks; everything else is unchanged. Conflict ids are kept consistent."""
    renamed: dict[str, str] = {}
    out: list[ScheduleItem] = []
    for n, it in enumerate(items):
        if not is_academic_item(it):
            out.append(it)
            continue
        new_id = f"busy-{n}"
        renamed[it.id] = new_id
        out.append(ScheduleItem(id=new_id, kind="event", title=BUSY_TITLE, start_at=it.start_at, end_at=it.end_at,
                                category=BUSY_CATEGORY, all_day=it.all_day, transparent=it.transparent,
                                completed=it.completed, conflicts_with=it.conflicts_with))
    for it in out:
        if it.conflicts_with:
            it.conflicts_with = [renamed.get(c, c) for c in it.conflicts_with]
    return out


def non_academic_tasks(tasks: list[Task]) -> list[Task]:
    return [t for t in tasks if not is_academic_task(t)]
