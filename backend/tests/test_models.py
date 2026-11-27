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


def test_add_missing_columns_upgrades_old_database(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from app.db.session import add_missing_columns
    engine = create_engine(f"sqlite:///{tmp_path}/old.db")
    Base.metadata.create_all(engine)
    with engine.begin() as c:  # simulate a database created before data_source_name existed
        c.execute(text('ALTER TABLE notion_mappings DROP COLUMN data_source_name'))
        c.execute(text("INSERT INTO notion_mappings (entity, database_id, property_map, enabled, created_at, updated_at) "
                       "VALUES ('tasks', 'abc', '{}', 1, '2026-01-01', '2026-01-01')"))
    assert add_missing_columns(engine) == ["notion_mappings.data_source_name"]
    assert "data_source_name" in {c["name"] for c in inspect(engine).get_columns("notion_mappings")}
    with engine.connect() as c:
        assert c.execute(text("SELECT database_id FROM notion_mappings")).scalar() == "abc"  # data kept
    assert add_missing_columns(engine) == []  # idempotent
