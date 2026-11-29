from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.db.models import HabitFrequency
from app.services.habits import compute_stats

UTC = timezone.utc


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC", "week_start": "monday"})
    return client


def today():
    return datetime.now(UTC).date()


def at(day: date, hh: int, mm: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=UTC).isoformat()


# ---------- schedule ----------

def test_events_crud_and_validation(c):
    d = today()
    ev = c.post("/api/events", json={"title": "Gym", "start_at": at(d, 18), "end_at": at(d, 19), "category": "workout"})
    assert ev.status_code == 201
    eid = ev.json()["id"]
    assert c.post("/api/events", json={"title": "Bad", "start_at": at(d, 10), "end_at": at(d, 9)}).status_code == 422
    assert c.post("/api/events", json={"title": "x", "start_at": at(d, 9), "end_at": at(d, 10),
                                       "course_id": 999}).status_code == 422
    assert c.patch(f"/api/events/{eid}", json={"end_at": at(d, 17)}).status_code == 422  # would end before start
    assert c.patch(f"/api/events/{eid}", json={"completed": True}).json()["completed"] is True
    assert c.delete(f"/api/events/{eid}").status_code == 204
    assert c.get(f"/api/events/{eid}").status_code == 404


def test_schedule_merges_classes_and_flags_conflicts(c):
    d = today()
    course = c.post("/api/courses", json={"name": "Accounting", "schedule": [
        {"weekday": d.weekday(), "start": "09:00", "end": "10:15", "location": "B12"}]}).json()
    c.post("/api/events", json={"title": "Dentist", "start_at": at(d, 10), "end_at": at(d, 11)})
    c.post("/api/events", json={"title": "Lunch", "start_at": at(d, 12), "end_at": at(d, 13)})
    items = c.get("/api/schedule", params={"start": d.isoformat()}).json()
    by_title = {i["title"]: i for i in items}
    assert by_title["Accounting"]["kind"] == "class" and by_title["Accounting"]["location"] == "B12"
    assert by_title["Dentist"]["conflicts_with"] == [by_title["Accounting"]["id"]]
    assert by_title["Lunch"]["conflicts_with"] == []
    # a week view contains the class once per week
    week = c.get("/api/schedule", params={"start": d.isoformat(), "end": (d + timedelta(days=6)).isoformat()}).json()
    assert sum(1 for i in week if i["course_id"] == course["id"]) == 1
    assert c.get("/api/schedule", params={"start": d.isoformat(), "end": (d - timedelta(days=1)).isoformat()}).status_code == 422


def test_course_meeting_validation(c):
    bad = [{"weekday": 7, "start": "09:00", "end": "10:00"}, {"weekday": 1, "start": "9am", "end": "10:00"},
           {"weekday": 1, "start": "11:00", "end": "10:00"}]
    for m in bad:
        assert c.post("/api/courses", json={"name": "X", "schedule": [m]}).status_code == 422


# ---------- school ----------

def test_assignments_and_course_delete(c):
    course = c.post("/api/courses", json={"name": "Finance", "professor": "Dr. Lee"}).json()
    soon = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    a = c.post("/api/assignments", json={"course_id": course["id"], "title": "Problem set 4", "due_at": soon}).json()
    c.post("/api/assignments", json={"course_id": course["id"], "title": "Midterm", "kind": "exam"})
    assert a["course_name"] == "Finance"
    assert c.post("/api/assignments", json={"course_id": 999, "title": "x"}).status_code == 422
    assert [x["title"] for x in c.get("/api/assignments", params={"kind": "exam"}).json()] == ["Midterm"]
    c.patch(f"/api/assignments/{a['id']}", json={"completed": True})
    assert [x["title"] for x in c.get("/api/assignments", params={"completed": False}).json()] == ["Midterm"]

    note = c.post("/api/notes", json={"title": "Lecture 1", "content": "NPV basics", "course_id": course["id"]}).json()
    assert c.delete(f"/api/courses/{course['id']}").status_code == 204
    assert c.get("/api/assignments").json() == []  # assignments go with the course
    assert c.get(f"/api/notes/{note['id']}").json()["course_id"] is None  # notes are kept, just unlinked


def test_notes_search_and_preview(c):
    filler = "intro " * 40
    c.post("/api/notes", json={"title": "Week 3", "content": f"{filler} The **depreciation** schedule matters."})
    c.post("/api/notes", json={"title": "Other", "content": "nothing relevant"})
    res = c.get("/api/notes", params={"q": "depreciation"}).json()
    assert [n["title"] for n in res] == ["Week 3"]
    assert "depreciation" in res[0]["preview"] and res[0]["preview"].startswith("…")
    nid = res[0]["id"]
    assert c.patch(f"/api/notes/{nid}", json={"content": "# New"}).json()["content"] == "# New"
    assert "content" not in c.get("/api/notes").json()[0]  # list is light; full text via GET /notes/{id}


# ---------- habits ----------

def _habit(freq="daily", target_per_period=1, target_value=None, created_days_ago=60):
    return SimpleNamespace(frequency=HabitFrequency(freq), target_per_period=target_per_period,
                           target_value=target_value,
                           created_at=datetime.now(UTC) - timedelta(days=created_days_ago))


def _logs(days, value=None):
    return [SimpleNamespace(day=d, value=value) for d in days]


def test_daily_streaks():
    t = date(2026, 11, 26)
    days = [t - timedelta(days=i) for i in (1, 2, 3)] + [t - timedelta(days=i) for i in range(10, 15)]
    s = compute_stats(_habit(), _logs(days), t)
    assert s.current_streak == 3  # today not done yet, streak from yesterday still counts
    assert s.longest_streak == 5 and not s.done_today
    s2 = compute_stats(_habit(), _logs(days + [t]), t)
    assert s2.current_streak == 4 and s2.done_today
    s3 = compute_stats(_habit(), _logs([t - timedelta(days=2)]), t)
    assert s3.current_streak == 0  # missed yesterday


def test_target_value_and_weekly():
    t = date(2026, 11, 26)  # Thursday
    h = _habit(target_value=120)
    assert compute_stats(h, _logs([t], value=60), t).done_today is False
    assert compute_stats(h, _logs([t], value=130), t).done_today is True
    # weekly: 3x per week; this week (Mon 23 - Thu 26) has 3, previous week has 3, one before has 1
    w = _habit("weekly", target_per_period=3)
    days = [date(2026, 11, d) for d in (23, 24, 26)] + [date(2026, 11, d) for d in (16, 18, 20)] + [date(2026, 11, 10)]
    s = compute_stats(w, _logs(days), t)
    assert s.streak_unit == "weeks" and s.current_streak == 2 and s.period_progress == 3


def test_habit_logging_api(c):
    h = c.post("/api/habits", json={"name": "Exercise", "category": "health"}).json()
    d = today().isoformat()
    assert c.put(f"/api/habits/{h['id']}/logs/{d}", json={}).status_code == 200
    assert c.put(f"/api/habits/{h['id']}/logs/{d}", json={"note": "gym"}).status_code == 200  # upsert, no duplicate
    assert len(c.get(f"/api/habits/{h['id']}/logs").json()) == 1
    stats = c.get("/api/habits").json()[0]["stats"]
    assert stats["done_today"] and stats["current_streak"] == 1
    future = (today() + timedelta(days=1)).isoformat()
    assert c.put(f"/api/habits/{h['id']}/logs/{future}", json={}).status_code == 422
    comp = c.get("/api/habits/completion", params={"days": 7}).json()
    assert comp[-1] == {"day": d, "completed": 1, "total": 1}
    assert c.delete(f"/api/habits/{h['id']}/logs/{d}").status_code == 204
    assert c.get("/api/habits").json()[0]["stats"]["done_today"] is False
    c.patch(f"/api/habits/{h['id']}", json={"active": False})
    assert c.get("/api/habits").json() == [] and len(c.get("/api/habits?include_inactive=true").json()) == 1


# ---------- goals & dashboard ----------

def test_goals(c):
    g = c.post("/api/goals", json={"title": "Finish CFA L1", "progress": 0.3}).json()
    assert c.post("/api/goals", json={"title": "x", "progress": 2}).status_code == 422
    assert c.patch(f"/api/goals/{g['id']}", json={"completed": True}).json()["progress"] == 1.0


def test_today_summary(c):
    d = today()
    c.post("/api/tasks", json={"title": "Urgent thing", "priority": "urgent"})
    c.post("/api/tasks", json={"title": "Low later", "priority": "low"})
    course = c.post("/api/courses", json={"name": "Stats"}).json()
    c.post("/api/assignments", json={"course_id": course["id"], "title": "HW",
                                     "due_at": (datetime.now(UTC) + timedelta(days=2)).isoformat()})
    c.post("/api/habits", json={"name": "Read"})
    s = c.get("/api/dashboard/today").json()
    assert s["date"] == d.isoformat() and s["timezone"] == "UTC"
    assert [t["title"] for t in s["attention"]] == ["Urgent thing"]
    assert s["task_counts"]["open"] == 2
    assert [a["title"] for a in s["assignments"]] == ["HW"]
    assert s["habits"][0]["name"] == "Read" and s["habits"][0]["stats"]["done_today"] is False


def test_goal_complete_and_reopen_progress(c):
    g = c.post("/api/goals", json={"title": "Run 10k", "completed": True}).json()
    assert g["progress"] == 1.0
    r = c.patch(f"/api/goals/{g['id']}", json={"completed": False}).json()
    assert r["completed"] is False and r["progress"] == 0.9
    r = c.patch(f"/api/goals/{g['id']}", json={"progress": 0.4}).json()
    assert r["progress"] == 0.4
