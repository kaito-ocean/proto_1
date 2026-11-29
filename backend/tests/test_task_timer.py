"""Task time tracking: start, pause, resume, complete; elapsed time from saved timestamps (survives restarts)."""

from datetime import timedelta

from app.db.models import Task
from app.db.session import SessionLocal


def _shift(task_id, seconds):
    """Pretend the running stretch began `seconds` earlier (as if time passed, or the app restarted)."""
    with SessionLocal() as db:
        t = db.get(Task, task_id)
        t.timer_started_at = t.timer_started_at - timedelta(seconds=seconds)
        db.commit()


def test_start_pause_resume_complete(client):
    t = client.post("/api/tasks", json={"title": "Finance homework", "estimated_minutes": 60}).json()
    assert t["status"] == "not_started" and t["actual_seconds"] == 0
    s = client.post(f"/api/tasks/{t['id']}/start").json()
    assert s["status"] == "in_progress" and s["timer_started_at"] and s["first_started_at"]
    _shift(t["id"], 1800)
    p = client.post(f"/api/tasks/{t['id']}/pause").json()
    assert p["status"] == "paused" and p["timer_started_at"] is None and 1800 <= p["tracked_seconds"] < 1810
    client.post(f"/api/tasks/{t['id']}/start")
    _shift(t["id"], 2700)  # the app was closed for 45 minutes while it ran: still counted
    live = client.get(f"/api/tasks/{t['id']}").json()
    assert live["status"] == "in_progress" and 4500 <= live["actual_seconds"] < 4510
    done = client.post(f"/api/tasks/{t['id']}/complete").json()
    assert done["status"] == "completed" and done["completed_at"] and done["timer_started_at"] is None
    assert 4500 <= done["tracked_seconds"] < 4510  # kept as history
    st = client.get("/api/tasks/stats").json()
    assert st["completed_with_time"] == 1 and st["over_estimate"] == 1 and st["estimated_minutes_total"] == 60
    assert 75 <= st["actual_minutes_total"] <= 76 and st["running_task_id"] is None
    r = client.post(f"/api/tasks/{t['id']}/reopen").json()
    assert r["status"] == "paused" and r["tracked_seconds"] >= 4500  # resumable, time kept


def test_one_timer_at_a_time_and_status_patch_keeps_timer_consistent(client):
    a = client.post("/api/tasks", json={"title": "A"}).json()
    b = client.post("/api/tasks", json={"title": "B"}).json()
    client.post(f"/api/tasks/{a['id']}/start")
    client.post(f"/api/tasks/{b['id']}/start")
    assert client.get(f"/api/tasks/{a['id']}").json()["status"] == "paused"
    assert client.get("/api/tasks/stats").json()["running_task_id"] == b["id"]
    # Completing through the ordinary edit (e.g. the assistant) stops the timer too.
    _shift(b["id"], 60)
    c = client.patch(f"/api/tasks/{b['id']}", json={"status": "completed"}).json()
    assert c["timer_started_at"] is None and c["tracked_seconds"] >= 60
    assert [x["title"] for x in client.get("/api/tasks?status=paused").json()] == ["A"]
    z = client.post(f"/api/tasks/{a['id']}/reset-timer").json()
    assert z["status"] == "not_started" and z["actual_seconds"] == 0
    assert client.post("/api/tasks/9999/start").status_code == 404
