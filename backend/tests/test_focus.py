"""Focus-time history: real timer stretches by day, recorded habit sessions, and frozen daily snapshots."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.db.models import DailySnapshot, FocusSession, HabitSession, Setting, Task
from app.db.session import SessionLocal
from app.services import focus as focus_svc

UTC = timezone.utc


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC", "week_start": "monday"})
    return client


def _backdate_timer(task_id: int, minutes: int):
    """Pretend the running timer started `minutes` ago (no sleeping in tests)."""
    with SessionLocal() as db:
        t = db.get(Task, task_id)
        t.timer_started_at = datetime.now(UTC) - timedelta(minutes=minutes)
        db.commit()


def _sessions(task_id=None):
    with SessionLocal() as db:
        q = db.query(FocusSession)
        if task_id is not None:
            q = q.filter(FocusSession.task_id == task_id)
        return [(s.task_id, s.task_title, s.seconds) for s in q.order_by(FocusSession.id)]


def _focus_total(c, days=2) -> int:
    return sum(d["task_seconds"] for d in c.get("/api/dashboard/focus", params={"days": days}).json()["days"])


def test_each_timer_stretch_becomes_a_session(c):
    t = c.post("/api/tasks", json={"title": "Write report"}).json()
    c.post(f"/api/tasks/{t['id']}/start")
    _backdate_timer(t["id"], 20)
    c.post(f"/api/tasks/{t['id']}/pause")
    c.post(f"/api/tasks/{t['id']}/start")
    _backdate_timer(t["id"], 10)
    done = c.post(f"/api/tasks/{t['id']}/complete", json={}).json()
    s = _sessions(t["id"])
    assert [x[1] for x in s] == ["Write report", "Write report"]
    assert 1199 <= s[0][2] <= 1201 and 599 <= s[1][2] <= 601
    assert sum(x[2] for x in s) == done["tracked_seconds"]          # same time as the task's own total
    assert 1798 <= _focus_total(c) <= 1802


def test_starting_another_task_closes_the_first_stretch(c):
    a = c.post("/api/tasks", json={"title": "A"}).json()
    b = c.post("/api/tasks", json={"title": "B"}).json()
    c.post(f"/api/tasks/{a['id']}/start")
    _backdate_timer(a["id"], 5)
    c.post(f"/api/tasks/{b['id']}/start")
    assert [x[1] for x in _sessions()] == ["A"]
    focus = c.get("/api/dashboard").json()["focus_today"]
    assert focus["timer_running"] is True and focus["running_title"] == "B"   # running time isn't counted yet


def test_reset_removes_sessions_and_delete_keeps_them(c):
    a = c.post("/api/tasks", json={"title": "Forgot the timer"}).json()
    c.post(f"/api/tasks/{a['id']}/start")
    _backdate_timer(a["id"], 600)
    c.post(f"/api/tasks/{a['id']}/pause")
    c.post(f"/api/tasks/{a['id']}/reset-timer")
    assert _sessions(a["id"]) == []                                  # reset: that time doesn't count

    b = c.post("/api/tasks", json={"title": "Real work"}).json()
    c.post(f"/api/tasks/{b['id']}/start")
    _backdate_timer(b["id"], 15)
    c.delete(f"/api/tasks/{b['id']}")                                 # deleting stops the timer too
    kept = _sessions()
    assert len(kept) == 1 and kept[0][0] is None and kept[0][1] == "Real work" and 899 <= kept[0][2] <= 901


def test_time_is_split_at_midnight(c):
    with SessionLocal() as db:
        today = datetime.now(UTC).date()
        midnight = datetime(today.year, today.month, today.day, tzinfo=UTC)
        db.add(FocusSession(task_id=None, task_title="Late night", started_at=midnight - timedelta(minutes=30),
                            ended_at=midnight + timedelta(minutes=45), seconds=75 * 60))
        db.commit()
        h = focus_svc.days(db, today - timedelta(days=1), today)
    assert [d.task_seconds for d in h.days] == [30 * 60, 45 * 60]


def test_habit_sessions_count_only_when_recorded(c):
    hid = c.post("/api/habits", json={"name": "Reading"}).json()["id"]
    sid = c.post(f"/api/habits/{hid}/sessions").json()["id"]
    with SessionLocal() as db:
        s = db.get(HabitSession, sid)
        s.started_at -= timedelta(minutes=10)
        s.timer_started_at -= timedelta(minutes=10)
        db.commit()
    f = c.get("/api/dashboard").json()["focus_today"]
    assert f["habit_seconds"] == 0 and f["timer_running"] is True and f["running_title"] == "Reading"
    c.post(f"/api/habit-sessions/{sid}/stop")
    assert c.get("/api/dashboard").json()["focus_today"]["habit_seconds"] == 0   # stopped, not yet recorded
    c.put(f"/api/habit-sessions/{sid}", json={"progress": 20})
    f = c.get("/api/dashboard").json()["focus_today"]
    assert 599 <= f["habit_seconds"] <= 602 and f["total_seconds"] == f["habit_seconds"] and not f["timer_running"]


def test_days_before_tracking_are_unknown_not_zero(c):
    days = c.get("/api/dashboard/focus", params={"days": 7}).json()
    assert days["tracking_since"] == datetime.now(UTC).date().isoformat()
    assert [d["tracked"] for d in days["days"]] == [False] * 6 + [True]
    assert c.get("/api/dashboard/focus", params={"days": 0}).status_code == 422
    assert c.get("/api/dashboard/history", params={"days": 400}).status_code == 422


def _set_since(d: date):
    with SessionLocal() as db:
        row = db.get(Setting, focus_svc.TRACKING_KEY)
        if row:
            row.value = d.isoformat()
        else:
            db.add(Setting(key=focus_svc.TRACKING_KEY, value=d.isoformat()))
        db.commit()


def _add_task(title, created, due=None, completed=None, course_id=None):
    with SessionLocal() as db:
        t = Task(title=title, created_at=created, due_at=due, completed_at=completed, course_id=course_id)
        if completed:
            from app.db.models import TaskStatus
            t.status = TaskStatus.completed
        db.add(t)
        db.commit()


def test_daily_snapshots_freeze_finished_days(c):
    today = datetime.now(UTC).date()
    y = today - timedelta(days=1)
    y_start = datetime(y.year, y.month, y.day, tzinfo=UTC)
    _set_since(today - timedelta(days=3))
    _add_task("Due yesterday, still open", y_start - timedelta(days=2), due=y_start)                    # carried over
    _add_task("Due yesterday, done in time", y_start - timedelta(days=2), due=y_start + timedelta(hours=15),
              completed=y_start + timedelta(hours=12))
    _add_task("Done late, today", y_start - timedelta(days=2), due=y_start + timedelta(hours=9),
              completed=y_start + timedelta(days=1, hours=1))                                          # carried over
    _add_task("Made yesterday", y_start + timedelta(hours=8))
    course = c.post("/api/courses", json={"name": "Chemistry"}).json()
    _add_task("Course reading", y_start - timedelta(days=2), due=y_start, course_id=course["id"])     # not counted
    with SessionLocal() as db:
        db.add(FocusSession(task_id=None, task_title="x", started_at=y_start + timedelta(hours=10),
                            ended_at=y_start + timedelta(hours=11), seconds=3600))
        db.commit()
        assert focus_svc.snapshot_missing(db) == 3                  # the 3 finished days since tracking started
        assert focus_svc.snapshot_missing(db) == 0                  # up to date: nothing to do
        assert db.query(DailySnapshot).count() == 3

    snaps = c.get("/api/dashboard/history", params={"days": 7}).json()
    assert [s["day"] for s in snaps] == [(today - timedelta(days=i)).isoformat() for i in (3, 2, 1)]
    s = snaps[-1]
    assert s["tasks_due"] == 3 and s["tasks_carried_over"] == 2 and s["tasks_completed"] == 1
    assert s["tasks_created"] == 1 and s["tasks_open_end"] == 3
    assert s["task_focus_seconds"] == 3600 and s["habit_focus_seconds"] == 0

    # Frozen: changing a task afterwards doesn't rewrite yesterday
    with SessionLocal() as db:
        t = db.query(Task).filter(Task.title == "Due yesterday, still open").one()
        t.completed_at = y_start + timedelta(hours=1)
        db.commit()
    assert c.get("/api/dashboard/history", params={"days": 1}).json()[0]["tasks_carried_over"] == 2
