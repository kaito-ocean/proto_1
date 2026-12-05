"""Productivity analytics: real numbers only, unknown days stay unknown, nothing academic."""

from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import FocusSession, Setting, Task, TaskStatus
from app.db.session import SessionLocal
from app.services import focus as focus_svc

UTC = timezone.utc


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC", "week_start": "monday"})
    return client


def _since(days_ago: int):
    d = (datetime.now(UTC).date() - timedelta(days=days_ago)).isoformat()
    with SessionLocal() as db:
        row = db.get(Setting, focus_svc.TRACKING_KEY)
        if row:
            row.value = d
        else:
            db.add(Setting(key=focus_svc.TRACKING_KEY, value=d))
        db.commit()


def _midnight(days_ago: int) -> datetime:
    d = datetime.now(UTC).date() - timedelta(days=days_ago)
    return datetime(d.year, d.month, d.day, tzinfo=UTC)


def test_ranges_are_checked(c):
    assert c.get("/api/dashboard/productivity", params={"days": 14}).status_code == 422
    for n in (7, 30, 90):
        r = c.get("/api/dashboard/productivity", params={"days": n}).json()
        assert len(r["focus"]) == n and len(r["tasks"]) == n and len(r["workload"]) == 7


def test_focus_before_tracking_is_unknown_and_no_comparison(c):
    _since(2)
    with SessionLocal() as db:
        db.add(FocusSession(task_id=None, task_title="x", started_at=_midnight(1) + timedelta(hours=9),
                            ended_at=_midnight(1) + timedelta(hours=10), seconds=3600))
        db.commit()
    r = c.get("/api/dashboard/productivity", params={"days": 7}).json()
    assert [d["tracked"] for d in r["focus"]] == [False] * 4 + [True] * 3
    assert r["focus_total_seconds"] == 3600 and r["focus_tracked_days"] == 3
    assert r["focus_previous_seconds"] is None                        # last period isn't known: no comparison


def test_tasks_done_carried_over_and_no_course_tasks(c):
    _since(3)
    y = _midnight(1)
    course = c.post("/api/courses", json={"name": "Chemistry"}).json()
    with SessionLocal() as db:
        db.add_all([
            Task(title="Done on time", created_at=y - timedelta(days=2), due_at=y + timedelta(hours=12),
                 completed_at=y + timedelta(hours=10), status=TaskStatus.completed),
            Task(title="Missed", created_at=y - timedelta(days=2), due_at=y + timedelta(hours=12)),
            Task(title="Done last week", created_at=y - timedelta(days=20), completed_at=y - timedelta(days=8),
                 status=TaskStatus.completed),
            Task(title="Course reading", created_at=y - timedelta(days=2), due_at=y + timedelta(hours=12),
                 completed_at=y + timedelta(hours=10), status=TaskStatus.completed, course_id=course["id"]),
        ])
        db.commit()
    r = c.get("/api/dashboard/productivity", params={"days": 7}).json()
    yd = r["tasks"][-2]
    assert yd["completed"] == 1 and yd["due"] == 2 and yd["carried_over"] == 1
    assert r["tasks"][0]["due"] is None                               # before tracking: unknown
    assert r["tasks_completed"] == 1 and r["tasks_completed_previous"] == 1
    assert r["on_time_rate"] == 0.5 and r["snapshot_days"] == 3


def test_workload_counts_tasks_due_and_anonymous_classes(c):
    tomorrow = _midnight(-1)
    c.post("/api/tasks", json={"title": "Pay rent", "due_at": (tomorrow + timedelta(hours=12)).isoformat()})
    r = c.get("/api/dashboard/productivity", params={"days": 7}).json()
    assert r["workload"][1]["tasks_due"] == 1
    assert "Chemistry" not in str(r) and not any(s["kind"] == "class" for s in r["time"]["slices"])
    assert r["time"]["period"] == "range" and r["time"]["total_minutes"] == 7 * 24 * 60


def test_events_titled_with_course_codes_are_busy(c):
    """Your own calendar events named like a course ("FIN2800", "COMP 1111 (Lab)") never show their title."""
    from app.db.models import CanvasCourse
    c.post("/api/courses", json={"name": "Foundations of Early Am Lit"})
    with SessionLocal() as db:
        db.add(CanvasCourse(id=77, name="FIN 2800-04 Financial Decision Making", course_code="FIN-2800-04 Autumn"))
        db.commit()
    y = _midnight(1)
    for i, title in enumerate(["FIN2800", "COMP 1111 (Lab)", "Foundations of Early Am Lit reading", "ENGL2700 FINAL EXAM",
                               "Striking", "Room 2020 party"]):
        c.post("/api/events", json={"title": title, "start_at": (y + timedelta(hours=8 + i)).isoformat(),
                                    "end_at": (y + timedelta(hours=8 + i, minutes=50)).isoformat()})
    r = c.get("/api/dashboard/productivity", params={"days": 7}).json()
    labels = {s["label"] for s in r["time"]["slices"]}
    assert not labels & {"FIN2800", "Foundations of Early Am Lit reading", "ENGL2700 FINAL EXAM"}
    assert {"Busy", "Striking", "Room 2020 party"} <= labels
    # COMP1111 isn't one of the courses, so only a generic school word could catch it; "Lab" alone doesn't.
    t = c.post("/api/tasks", json={"title": "FIN2800 problem set"}).json()
    d = c.get("/api/dashboard").json()
    assert all(p["task"]["id"] != t["id"] for p in d["priorities"]) and d["task_counts"]["open"] == 0
