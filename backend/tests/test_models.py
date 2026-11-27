from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Assignment, Base, Course, Habit, HabitLog, Task, TaskStatus


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_create_all_tables(db):
    names = set(Base.metadata.tables)
    assert {"tasks", "events", "courses", "assignments", "notes", "habits", "habit_logs",
            "conversations", "messages", "pending_actions", "memories", "sync_records"} <= names


def test_course_cascade_and_task_defaults(db):
    c = Course(name="Accounting 101")
    c.assignments.append(Assignment(title="Ch. 3 problems", due_at=datetime.now(timezone.utc) + timedelta(days=2)))
    t = Task(title="Study finance")
    db.add_all([c, t]); db.commit()
    assert t.status == TaskStatus.not_started
    db.delete(c); db.commit()
    assert db.query(Assignment).count() == 0


def test_habit_log_one_per_day(db):
    h = Habit(name="Exercise"); db.add(h); db.commit()
    db.add(HabitLog(habit_id=h.id, day=date.today())); db.commit()
    db.add(HabitLog(habit_id=h.id, day=date.today()))
    with pytest.raises(IntegrityError):
        db.commit()
