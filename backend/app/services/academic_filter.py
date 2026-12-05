"""Keeps academic information off the Dashboard (and only the Dashboard).

The Academics tab, Canvas sync and the academic tables are untouched; this only decides what the Dashboard's data
service passes on. Rules:
- Classes, Canvas calendar events and events linked to a course, or with the "study" / "class" category, are
  academic. They still take up time, so they stay in the schedule as an anonymous "Busy" block (no title, course,
  location or calendar name) and free time stays correct.
- Calendar events from anywhere (e.g. your own Google Calendar) whose title has one of your course codes
  ("FIN2800", "COMP 1111 (Lab)") or a course's full name, or a clearly academic word (exam, lecture, homework…),
  are academic too, the same way.
- Tasks linked to a course, or whose title has a course code or name, are left out completely.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CanvasCourse, Course, Task
from app.schemas.schedule import ScheduleItem

ACADEMIC_EVENT_CATEGORIES = {"study", "class"}
BUSY_TITLE = "Busy"
BUSY_CATEGORY = "busy"


CODE = re.compile(r"\b([A-Za-z]{2,5})[\s\-_]?(\d{3,4})(?!\d)")
EVENT_WORDS = re.compile(r"\b(exams?|midterms?|final exam|lectures?|homework|syllabus|assignments?|quiz(zes)?|"
                         r"office hours|seminar|tutorial|recitation|lab section)\b", re.I)


class Courses:
    """Your course codes ("FIN2800") and names, from the Academics tab and Canvas, to recognise them in titles."""

    def __init__(self, codes: set[str] = frozenset(), names: set[str] = frozenset()):
        self.codes, self.names = set(codes), set(names)

    @classmethod
    def load(cls, db: Session | None) -> "Courses":
        if db is None:
            return cls()
        texts = [n for n in db.scalars(select(Course.name)) if n]
        for name, code in db.execute(select(CanvasCourse.name, CanvasCourse.course_code)):
            texts += [t for t in (name, code) if t]
        codes = set().union(*(codes_in(t) for t in texts))
        return cls(codes=codes,
                   names={" ".join(t.lower().split()) for t in texts if len(t.strip()) >= 6})

    def in_text(self, text: str | None) -> bool:
        if not text:
            return False
        if codes_in(text) & self.codes:
            return True
        low = " ".join(text.lower().split())
        return any(n in low for n in self.names)


NOT_CODES = {"FALL", "TERM", "YEAR", "CRN", "ROOM", "AY", "SEM", "W", "SU", "SP", "FA", "WI"}  # "Fall 2026", "CRN 2594"


def codes_in(text: str) -> set[str]:
    return {a.upper() + b for a, b in CODE.findall(text or "") if a.upper() not in NOT_CODES}


def is_academic_item(it: ScheduleItem, courses: Courses | None = None) -> bool:
    if it.kind in ("class", "canvas") or it.course_id is not None \
            or (it.category or "").strip().lower() in ACADEMIC_EVENT_CATEGORIES:
        return True
    return bool(EVENT_WORDS.search(it.title or "")) or (courses is not None and courses.in_text(it.title))


def is_academic_task(t: Task, courses: Courses | None = None) -> bool:
    return t.course_id is not None or (courses is not None and courses.in_text(t.title))


def anonymize(items: list[ScheduleItem], db: Session | None = None) -> list[ScheduleItem]:
    """Academic items become plain "Busy" blocks; everything else is unchanged. Conflict ids are kept consistent.
    Pass `db` so titles with your course codes or names are recognised too."""
    courses = Courses.load(db)
    renamed: dict[str, str] = {}
    out: list[ScheduleItem] = []
    for n, it in enumerate(items):
        if not is_academic_item(it, courses):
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


def non_academic_tasks(tasks: list[Task], db: Session | None = None) -> list[Task]:
    """Pass `db` so tasks whose title has a course code or name are left out too."""
    if db is None and tasks:
        from sqlalchemy.orm import object_session
        db = object_session(tasks[0])
    courses = Courses.load(db)
    return [t for t in tasks if not is_academic_task(t, courses)]
