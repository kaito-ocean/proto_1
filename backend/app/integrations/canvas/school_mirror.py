"""Copy Canvas courses and assignments into proto_1's School page (the `courses` / `assignments` tables).

Runs after every Canvas sync while Settings → Canvas "Copy into School" is on (default on). Then the School page,
dashboard, reminders, week planner and the assistant's school tools all see your Canvas work.

Rules
- Linking, not duplicating: a School course with the same name or course code is linked to its Canvas course; an
  assignment with the same title in that course is linked too. Otherwise a new row is created.
- Your edits win until Canvas changes: each row keeps `canvas_snapshot`, the values Canvas last wrote. A field is
  overwritten only if you haven't changed it since, or if Canvas has a new value (e.g. a moved deadline).
- Completion: work Canvas reports as submitted, graded or excused is ticked off. Nothing is ever un-ticked.
- Gone from Canvas: an assignment removed in Canvas is deleted from School only if you never edited or completed
  it; a course no longer active in Canvas is archived (never deleted).
- Priority and class times stay yours (Canvas doesn't have them).
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, CanvasAssignment, CanvasCourse, Course, Priority
from app.integrations.canvas.academic import submission_status

log = logging.getLogger(__name__)

DONE = {"submitted", "graded", "excused"}
OLD_DAYS = 14  # work due longer ago than this isn't copied in (it would only clutter the School page)
# When an existing School item is first linked, Canvas's value replaces yours for these (a due date typed in by
# hand is more likely to be outdated than the teacher's). Afterwards the normal "your edits win" rule applies.
CANVAS_WINS_ON_LINK = {"due_at", "course_id"}
KINDS = {"assignment", "exam", "quiz", "project"}


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


def _apply(row, snapshot: dict | None, values: dict) -> bool:
    """Write Canvas values field by field, keeping local edits unless Canvas changed that field."""
    first_link = snapshot is None
    snapshot = dict(snapshot or {})
    changed = False
    for field, new in values.items():
        current = getattr(row, field)
        if first_link and field not in CANVAS_WINS_ON_LINK and current not in (None, "", []) \
                and _iso(current) != _iso(new):
            snapshot[field] = _iso(new)  # linking an existing School item: keep what you wrote; only fill blanks
            continue
        old_canvas = snapshot.get(field, _iso(current))
        edited_locally = _iso(current) != old_canvas
        canvas_changed = _iso(new) != old_canvas
        if (not edited_locally or canvas_changed) and _iso(current) != _iso(new):
            setattr(row, field, new)
            changed = True
        snapshot[field] = _iso(new)
    row.canvas_snapshot = snapshot
    return changed


DELETED_KEY = "canvas_school_deleted"  # Canvas items you deleted from School: never copied back


def remember_deleted(db: Session, kind: str, canvas_id: int | None) -> None:
    """Called when a School course/assignment that came from Canvas is deleted (screen or assistant)."""
    if not canvas_id:
        return
    from app.db.models import Setting
    row = db.get(Setting, DELETED_KEY)
    value = dict(row.value) if row and isinstance(row.value, dict) else {}
    ids = set(value.get(kind, []))
    ids.add(int(canvas_id))
    value[kind] = sorted(ids)
    if row:
        row.value = value
    else:
        db.add(Setting(key=DELETED_KEY, value=value))
        db.flush()  # so the next call in this transaction finds the row instead of adding a duplicate key


def _deleted(db: Session) -> tuple[set[int], set[int]]:
    from app.db.models import Setting
    row = db.get(Setting, DELETED_KEY)
    v = row.value if row and isinstance(row.value, dict) else {}
    return set(v.get("course", [])), set(v.get("assignment", []))


def _norm(s: str | None) -> str:
    return " ".join((s or "").lower().split())


def mirror(db: Session, now=None) -> dict:
    stats = {"courses_created": 0, "courses_linked": 0, "courses_archived": 0, "assignments_created": 0,
             "assignments_updated": 0, "assignments_completed": 0, "assignments_removed": 0}
    from datetime import timedelta
    from app.db.models import utcnow
    now = now or utcnow()
    too_old = now - timedelta(days=OLD_DAYS)
    gone_courses, gone_assignments = _deleted(db)
    locals_ = list(db.scalars(select(Course)))
    by_canvas = {c.canvas_course_id: c for c in locals_ if c.canvas_course_id}

    for cc in db.scalars(select(CanvasCourse)):
        course = by_canvas.get(cc.id)
        if course is None and cc.id in gone_courses:
            continue  # you deleted it from School
        if course is None and not cc.active:
            continue  # don't create courses that are already finished
        if course is None:
            names = {_norm(cc.name), _norm(cc.course_code)} - {""}
            course = next((c for c in locals_ if not c.canvas_course_id and _norm(c.name) in names), None)
            if course is not None:
                stats["courses_linked"] += 1
            else:
                course = Course(name=cc.name[:200])
                db.add(course)
                locals_.append(course)
                stats["courses_created"] += 1
            course.canvas_course_id = cc.id
            by_canvas[cc.id] = course
        teachers = ", ".join(t["name"] for t in cc.teachers or []) or None
        values = {"name": cc.name[:200], "professor": (teachers or course.professor or None),
                  "semester": (cc.term or course.semester), "archived": not cc.active}
        if cc.description:
            values["description"] = cc.description[:10_000]
        was_archived = course.archived
        _apply(course, course.canvas_snapshot, values)
        if course.archived and not was_archived:
            stats["courses_archived"] += 1
    db.flush()

    linked = {a.canvas_assignment_id: a for a in db.scalars(select(Assignment)
                                                              .where(Assignment.canvas_assignment_id.is_not(None)))}
    for ca in db.scalars(select(CanvasAssignment)):
        course = by_canvas.get(ca.course_id)
        row = linked.get(ca.id)
        gone = ca.removed or not ca.published
        if gone:
            if row is not None and not row.completed and _untouched(row):
                db.delete(row)
                stats["assignments_removed"] += 1
            continue
        if course is None or (row is None and ca.id in gone_assignments):
            continue  # no School course, or you deleted this item from School
        if row is None:
            row = next((a for a in course.assignments if not a.canvas_assignment_id
                        and _norm(a.title) == _norm(ca.name)), None)
            if row is None and ca.due_at is not None and ca.due_at < too_old:
                stats.setdefault("old_skipped", 0)
                stats["old_skipped"] += 1
                continue
            if row is None:
                kind = ca.kind if ca.kind in KINDS else "assignment"
                row = Assignment(course=course, title=ca.name[:300], kind=kind,
                                 priority=Priority.high if kind == "exam" else Priority.medium, completed=False)
                db.add(row)
                stats["assignments_created"] += 1
            row.canvas_assignment_id = ca.id
        materials = [ca.html_url] if ca.html_url else []
        values = {"title": ca.name[:300], "kind": ca.kind if ca.kind in KINDS else "assignment", "due_at": ca.due_at,
                  "description": (ca.description_text or None) and ca.description_text[:10_000],
                  "materials": materials or None, "course_id": course.id}
        if _apply(row, row.canvas_snapshot, values):
            stats["assignments_updated"] += 1
        status = submission_status(ca, now)
        past_offline = status == "not_submitted_online" and ca.due_at is not None and ca.due_at < now
        if not row.completed and (status in DONE or past_offline):
            row.completed = True  # past on-paper / in-class work can't be tracked in Canvas: treated as done
            stats["assignments_completed"] += 1
    db.commit()
    return stats


def _untouched(row: Assignment) -> bool:
    snap = row.canvas_snapshot or {}
    return all(_iso(getattr(row, f)) == v for f, v in snap.items() if hasattr(row, f))
