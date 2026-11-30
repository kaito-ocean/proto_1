"""Habit focus timer: sessions, recording, the progress log and its statistics."""

from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import HabitSession
from app.db.session import SessionLocal


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC", "week_start": "monday"})
    return client


def _habit(c, name="Pushups", target=1000, unit="reps"):
    return c.post("/api/habits", json={"name": name, "target_value": target, "unit": unit}).json()["id"]


def _shift(session_id: int, seconds: int):
    """Pretend the running stretch started `seconds` earlier (no sleeping in tests)."""
    with SessionLocal() as db:
        s = db.get(HabitSession, session_id)
        s.started_at -= timedelta(seconds=seconds)
        if s.timer_started_at:
            s.timer_started_at -= timedelta(seconds=seconds)
        db.commit()


def test_start_pause_resume_stop_record(c):
    hid = _habit(c)
    assert c.get("/api/habit-sessions/active").json() == {"session": None}
    s = c.post(f"/api/habits/{hid}/sessions").json()
    assert s["status"] == "running" and s["unit"] == "reps" and s["habit_name"] == "Pushups"
    sid = s["id"]
    assert c.post(f"/api/habits/{hid}/sessions").json()["id"] == sid        # Start twice: same session
    _shift(sid, 600)
    p = c.post(f"/api/habit-sessions/{sid}/pause").json()
    assert p["status"] == "paused" and 600 <= p["elapsed_seconds"] <= 602
    assert c.post(f"/api/habit-sessions/{sid}/pause").status_code == 422    # can't pause twice
    _shift(sid, 300)                                                        # paused time doesn't count
    assert c.get("/api/habit-sessions/active").json()["session"]["elapsed_seconds"] <= 602
    r = c.post(f"/api/habit-sessions/{sid}/resume").json()
    assert r["status"] == "running"
    _shift(sid, 120)
    st = c.post(f"/api/habit-sessions/{sid}/stop").json()
    assert st["status"] == "stopped" and 720 <= st["elapsed_seconds"] <= 724 and st["ended_at"]
    # Still open after stopping (e.g. the app quits before recording): it comes back as the active session
    assert c.get("/api/habit-sessions/active").json()["session"]["status"] == "stopped"
    assert c.put(f"/api/habit-sessions/{sid}", json={"progress": 50, "note": " Focused on form "}).status_code == 200
    rec = c.get(f"/api/habits/{hid}/sessions").json()
    assert len(rec) == 1 and rec[0]["progress"] == 50 and rec[0]["note"] == "Focused on form"
    assert rec[0]["status"] == "completed" and 720 <= rec[0]["duration_seconds"] <= 724
    assert c.get("/api/habit-sessions/active").json() == {"session": None}
    # Recording never checks the habit off by itself
    h = c.get(f"/api/habits/{hid}").json()
    assert h["stats"]["done_today"] is False and h["stats"]["today_value"] is None
    ss = h["session_stats"]
    assert ss["sessions"] == 1 and ss["total_progress"] == 50 and ss["today_progress"] == 50
    assert ss["week_progress"] == 50 and ss["month_progress"] == 50 and ss["average_seconds"] == ss["total_seconds"]


def test_only_one_open_session_and_restart_recovery(c):
    a, b = _habit(c), _habit(c, "Read", 20, "pages")
    sid = c.post(f"/api/habits/{a}/sessions").json()["id"]
    r = c.post(f"/api/habits/{b}/sessions")
    assert r.status_code == 409 and "Pushups" in r.json()["detail"]
    _shift(sid, 3600)  # an hour passes with the app closed: the clock is still right
    assert 3600 <= c.get("/api/habit-sessions/active").json()["session"]["elapsed_seconds"] <= 3602
    c.post(f"/api/habit-sessions/{sid}/pause")
    assert c.post(f"/api/habits/{a}/sessions").json()["status"] == "running"  # Start on a paused one resumes it
    c.post(f"/api/habit-sessions/{sid}/stop")
    assert c.post(f"/api/habits/{b}/sessions").status_code == 409             # stopped but not recorded yet
    assert c.put(f"/api/habit-sessions/{sid}", json={}).status_code == 200
    assert c.post(f"/api/habits/{b}/sessions").status_code == 201


def test_discard_and_cannot_record_running(c):
    hid = _habit(c)
    sid = c.post(f"/api/habits/{hid}/sessions").json()["id"]
    assert c.put(f"/api/habit-sessions/{sid}", json={"progress": 5}).status_code == 422
    c.post(f"/api/habit-sessions/{sid}/stop")
    assert c.delete(f"/api/habit-sessions/{sid}").status_code == 204       # stopped by accident: discard
    assert c.get("/api/habit-sessions/active").json() == {"session": None}
    assert c.get(f"/api/habits/{hid}/sessions").json() == []
    assert c.get(f"/api/habits/{hid}").json()["session_stats"]["sessions"] == 0
    assert c.delete(f"/api/habit-sessions/{sid}").status_code == 404


def test_edit_delete_add_to_today_and_daily(c):
    hid = _habit(c)
    ids = []
    for n in (30, 50):
        sid = c.post(f"/api/habits/{hid}/sessions").json()["id"]
        _shift(sid, 60)
        c.post(f"/api/habit-sessions/{sid}/stop")
        assert c.put(f"/api/habit-sessions/{sid}", json={"progress": n, "add_to_today": True}).status_code == 200
        ids.append(sid)
    h = c.get(f"/api/habits/{hid}").json()
    assert h["stats"]["today_value"] == 80 and h["stats"]["done_today"] is False   # 80 of 1000: not done
    log = c.get(f"/api/habits/{hid}/sessions").json()
    assert [s["id"] for s in log] == ids[::-1]                                       # newest first
    # Edit: change progress, duration, notes and move it to yesterday
    yday = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0)
    e = c.put(f"/api/habit-sessions/{ids[0]}", json={"progress": 40, "duration_seconds": 900, "note": "x",
                                                     "started_at": yday.isoformat()}).json()
    assert e["progress"] == 40 and e["duration_seconds"] == 900 and e["status"] == "completed"
    assert c.put(f"/api/habit-sessions/{ids[0]}",
                 json={"started_at": (yday + timedelta(days=3)).isoformat()}).status_code == 422
    daily = c.get(f"/api/habits/{hid}/sessions/daily", params={"days": 2}).json()
    assert [d["progress"] for d in daily] == [40, 50] and daily[0]["seconds"] == 900
    ss = c.get(f"/api/habits/{hid}").json()["session_stats"]
    assert ss["sessions"] == 2 and ss["total_progress"] == 90 and ss["today_progress"] == 50
    assert c.delete(f"/api/habit-sessions/{ids[1]}").status_code == 204
    assert c.get(f"/api/habits/{hid}").json()["session_stats"]["total_progress"] == 40
    assert c.get(f"/api/habits/{hid}/sessions", params={"before_id": ids[0] + 1}).json()[0]["id"] == ids[0]
    # Deleting the habit removes its sessions
    c.delete(f"/api/habits/{hid}")
    assert c.get(f"/api/habits/{hid}/sessions").status_code == 404


def test_simple_habit_not_checked_off_by_add_to_today(c):
    hid = c.post("/api/habits", json={"name": "Meditate"}).json()["id"]  # no target: a plain check-off
    sid = c.post(f"/api/habits/{hid}/sessions").json()["id"]
    c.post(f"/api/habit-sessions/{sid}/stop")
    c.put(f"/api/habit-sessions/{sid}", json={"progress": 1, "add_to_today": True})
    assert c.get(f"/api/habits/{hid}").json()["stats"]["done_today"] is False
