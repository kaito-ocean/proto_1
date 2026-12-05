"""Dashboard data service: one response, real numbers, and never any academic information."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app.schemas.schedule import ScheduleItem
from app.services import academic_filter

UTC = timezone.utc
ACADEMIC_WORDS = ["Organic Chemistry", "Lab report 3", "Room 204", "Exam review", "Read chapter 5", "Office hours"]


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC", "week_start": "monday"})
    return client


def at(hh: int, mm: int = 0, days: int = 0) -> str:
    d = datetime.now(UTC).date() + timedelta(days=days)
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=UTC).isoformat()


def add_academic(c) -> dict:
    """A course meeting today 09:00–10:15, an assignment, a study event, a course-linked event and a course task."""
    wd = datetime.now(UTC).date().weekday()
    course = c.post("/api/courses", json={"name": "Organic Chemistry", "schedule": [
        {"weekday": wd, "start": "09:00", "end": "10:15", "location": "Room 204"}]}).json()
    c.post("/api/assignments", json={"course_id": course["id"], "title": "Lab report 3",
                                     "due_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()})
    c.post("/api/events", json={"title": "Exam review", "start_at": at(13), "end_at": at(14), "category": "study"})
    c.post("/api/events", json={"title": "Office hours", "start_at": at(15), "end_at": at(16),
                                "course_id": course["id"]})
    c.post("/api/tasks", json={"title": "Read chapter 5", "priority": "urgent", "course_id": course["id"]})
    return course


def test_dashboard_has_no_academic_information(c):
    add_academic(c)
    c.post("/api/tasks", json={"title": "Pay rent", "priority": "urgent"})
    c.post("/api/events", json={"title": "Gym", "start_at": at(18), "end_at": at(19), "category": "workout"})

    r = c.get("/api/dashboard")
    assert r.status_code == 200
    text = json.dumps(r.json())
    for word in ACADEMIC_WORDS:
        assert word not in text, word
    for key in ("assignments", "course_id", "course_name", "assignments_completed"):
        assert f'"{key}": ' not in text or f'"{key}": null' in text, key

    d = r.json()
    titles = [i["title"] for i in d["schedule"]]
    assert "Gym" in titles and titles.count("Busy") == 3  # class, study event, course event: time kept, details gone
    busy = [i for i in d["schedule"] if i["title"] == "Busy"]
    assert all(i["location"] is None and i["course_id"] is None and i["kind"] == "event" for i in busy)
    assert [p["task"]["title"] for p in d["priorities"]] == ["Pay rent"] and d["priorities"][0]["reason"] == "Urgent"
    assert d["next_action"]["title"] == "Pay rent"
    assert d["task_counts"]["open"] == 1
    labels = {sl["label"] for sl in d["time_today"]["slices"]}
    assert "Busy" in labels and "Classes" not in labels and "Gym" in labels


def test_free_time_still_counts_class_time_as_busy(c):
    add_academic(c)
    d = c.get("/api/dashboard").json()
    nine, quarter_past_ten = at(9), at(10, 15)
    for s in d["free_slots"]:
        # no free slot overlaps the (hidden) class
        assert not (s["start_at"] < quarter_past_ten and s["end_at"] > nine)


def test_dashboard_time_breakdown_hides_classes(c):
    add_academic(c)
    t = c.get("/api/dashboard/time", params={"period": "today"}).json()
    labels = {s["label"]: s for s in t["slices"]}
    assert "Classes" not in labels and "Exam review" not in labels and "Office hours" not in labels
    assert labels["Busy"]["kind"] == "busy" and labels["Busy"]["minutes"] == 75 + 60 + 60
    assert c.get("/api/dashboard/time", params={"period": "year"}).status_code == 422
    # the general analytics (used by the AI tools and elsewhere) are unchanged
    general = {s["label"] for s in c.get("/api/analytics/time", params={"period": "today"}).json()["slices"]}
    assert "Classes" in general


def test_old_summary_unchanged_for_ai_tools(c):
    add_academic(c)
    s = c.get("/api/dashboard/today").json()
    assert [a["title"] for a in s["assignments"]] == ["Lab report 3"]


def test_counts_overdue_and_done_today(c):
    from app.db.session import SessionLocal
    from app.services.common import local_today, user_tz
    with SessionLocal() as db:
        tz = user_tz(db)
    midnight = datetime.combine(local_today(tz), datetime.min.time(), tzinfo=tz)
    c.post("/api/tasks", json={"title": "Anytime today", "due_at": midnight.isoformat(), "due_has_time": False})
    c.post("/api/tasks", json={"title": "Was due an hour ago",
                               "due_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat()})
    done = c.post("/api/tasks", json={"title": "Finished"}).json()
    c.post(f"/api/tasks/{done['id']}/complete", json={})
    counts = c.get("/api/dashboard").json()["task_counts"]
    assert counts["overdue"] == 1          # the date-only task isn't overdue until its day ends
    assert counts["completed_today"] == 1 and counts["completed_this_week"] == 1
    assert counts["open"] == 2


def test_week_section_is_real_and_complete(c):
    d = c.get("/api/dashboard").json()
    w = d["week"]
    assert len(w["days"]) == 7 and w["tasks_completed"] == 0 and w["previous_week_tasks_completed"] == 0
    assert d["habits"] == [] and d["priorities"] == []


def test_anonymize_covers_canvas_and_keeps_conflicts_consistent():
    now = datetime.now(UTC)
    items = [
        ScheduleItem(id="canvas-1", kind="canvas", title="Midterm", start_at=now, end_at=now + timedelta(hours=1),
                     calendar_name="Canvas · Chem", location="Hall A", conflicts_with=["google-2"]),
        ScheduleItem(id="google-2", kind="google", title="Dinner", start_at=now, end_at=now + timedelta(hours=1),
                     calendar_name="Personal", conflicts_with=["canvas-1"]),
    ]
    out = academic_filter.anonymize(items)
    assert out[0].title == "Busy" and out[0].calendar_name is None and out[0].location is None
    assert out[1].title == "Dinner" and out[1].conflicts_with == [out[0].id]


def test_weather_notes_on_dashboard_skip_academic_events(c):
    from app.db.session import SessionLocal
    from app.integrations.weather.service import _events
    from app.services.common import local_today, user_tz
    add_academic(c)
    c.post("/api/events", json={"title": "Run in the park", "start_at": at(17), "end_at": at(18)})
    with SessionLocal() as db:
        tz = user_tz(db)
        day = local_today(tz)
        everything = {e["title"] for e in _events(db, day, tz, tz)}
        dashboard = {e["title"] for e in _events(db, day, tz, tz, hide_academic=True)}
    assert "Organic Chemistry" in everything  # the briefings keep their behaviour
    assert dashboard == {"Run in the park"}


def _touch(title: str, days_ago: int):
    from app.db.models import Task
    from app.db.session import SessionLocal
    from sqlalchemy import update
    with SessionLocal() as db:
        db.execute(update(Task).where(Task.title == title)
                   .values(updated_at=datetime.now(UTC) - timedelta(days=days_ago)))
        db.commit()


def test_priorities_have_one_reason_each_in_order(c):
    now = datetime.now(UTC)
    started = c.post("/api/tasks", json={"title": "Started"}).json()
    c.post(f"/api/tasks/{started['id']}/start")
    c.post("/api/tasks", json={"title": "Late", "due_at": (now - timedelta(days=2)).isoformat()})
    c.post("/api/tasks", json={"title": "Tomorrow", "due_at": at(12, days=1)})
    c.post("/api/tasks", json={"title": "Big one", "priority": "urgent"})
    c.post("/api/tasks", json={"title": "Someday", "priority": "low"})
    c.post("/api/tasks", json={"title": "Forgotten", "priority": "low", "due_at": at(12, days=4)})
    _touch("Forgotten", 10)
    items = c.get("/api/dashboard").json()["priorities"]
    got = [(p["task"]["title"], p["kind"], p["reason"]) for p in items]
    assert got[0] == ("Started", "in_progress", "In progress")
    assert got[1] == ("Late", "overdue", "Overdue · 2 days")
    assert got[2][:2] == ("Tomorrow", "due_soon") and got[2][2].startswith("Due tomorrow")
    assert got[3] == ("Big one", "high", "Urgent")
    assert got[4] == ("Forgotten", "overlooked", "Untouched for 10 days")
    assert "Someday" not in [g[0] for g in got] and len(got) == 5
    assert c.get("/api/dashboard").json()["next_action"]["reason"] == "You've already started it."


def test_next_action_tip_uses_a_real_free_gap():
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from app.db.models import Priority, TaskStatus
    from app.services.dashboard_data import next_action
    tz = ZoneInfo("UTC")
    now = datetime(2026, 12, 4, 13, 0, tzinfo=UTC)
    end = datetime(2026, 12, 5, tzinfo=UTC)
    t = SimpleNamespace(id=1, title="Draft budget", status=TaskStatus.not_started, priority=Priority.high,
                        due_at=datetime(2026, 12, 4, 17, 0, tzinfo=UTC), due_has_time=True, estimated_minutes=60,
                        tracked_seconds=900, subtasks=[])
    short = (datetime(2026, 12, 4, 13, 0, tzinfo=UTC), datetime(2026, 12, 4, 13, 20, tzinfo=UTC))
    long = (datetime(2026, 12, 4, 14, 15, tzinfo=UTC), datetime(2026, 12, 4, 16, 0, tzinfo=UTC))
    a = next_action([t], [short, long], now, end, tz)
    assert a.title == "Draft budget" and "due today at 5:00 PM" in a.reason
    assert a.tip == "You have 1 h 45 min free from 2:15 PM: a good time for “Draft budget” (about 45 min left)."
    assert next_action([t], [short], now, end, tz).tip is None       # no gap fits: no tip, nothing guessed
    assert next_action([], [long], now, end, tz) is None


def test_tomorrow_preview_counts_busy_time_without_details(c):
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    c.post("/api/courses", json={"name": "Organic Chemistry", "schedule": [
        {"weekday": tomorrow.weekday(), "start": "09:00", "end": "10:00", "location": "Room 204"}]})
    c.post("/api/events", json={"title": "Dentist", "start_at": at(11, days=1), "end_at": at(12, days=1)})
    c.post("/api/tasks", json={"title": "Send invoice", "due_at": at(15, days=1)})
    t = c.get("/api/dashboard").json()["tomorrow"]
    assert t["date"] == tomorrow.isoformat() and t["events"] == 2 and t["tasks_due"] == 1
    assert t["first_event_title"] == "Busy" and t["first_event_at"].startswith(f"{tomorrow.isoformat()}T09:00")


def _habit_with_history(c, name: str, created_days_ago: int, done_days_ago: list[int], **kw) -> int:
    from app.db.models import Habit, HabitLog
    from app.db.session import SessionLocal
    hid = c.post("/api/habits", json={"name": name, **kw}).json()["id"]
    today = datetime.now(UTC).date()
    with SessionLocal() as db:
        db.get(Habit, hid).created_at = datetime.now(UTC) - timedelta(days=created_days_ago)
        for n in done_days_ago:
            db.add(HabitLog(habit_id=hid, day=today - timedelta(days=n)))
        db.commit()
    return hid


def test_streak_at_risk_and_consistency(c):
    hid = _habit_with_history(c, "Stretch", 60, [1, 2] + list(range(5, 28, 2)) + [30, 34, 38, 42])
    _habit_with_history(c, "New habit", 3, [1])
    weeks = {w["name"]: w for w in c.get("/api/dashboard").json()["habit_weeks"]}
    w = weeks["Stretch"]
    assert w["id"] == hid and w["at_risk"] is True and w["risk"] == "2-day streak · not done yet today"
    assert w["rate_4w"] == round(14 / 28, 3) and w["rate_prev_4w"] == round(4 / 28, 3)
    new = weeks["New habit"]
    assert new["rate_4w"] is None and new["rate_prev_4w"] is None   # too new: no made-up rate
    assert new["at_risk"] is False and new["week_seconds"] == 0 and new["week_sessions"] == 0

    assert c.put(f"/api/habits/{hid}/logs/{datetime.now(UTC).date().isoformat()}", json={}).status_code == 200
    assert {w["name"]: w for w in c.get("/api/dashboard").json()["habit_weeks"]}["Stretch"]["at_risk"] is False


def test_weekly_habit_risk_counts_days_left(c):
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from app.db.models import Habit
    from app.db.session import SessionLocal
    from app.services.dashboard_data import habit_week
    monday = date(2026, 11, 23)
    hid = c.post("/api/habits", json={"name": "Swim", "frequency": "weekly", "target_per_period": 3}).json()["id"]
    from app.db.models import HabitLog
    with SessionLocal() as db:
        db.add(HabitLog(habit_id=hid, day=monday))
        db.commit()
        h = db.get(Habit, hid)
        stats = SimpleNamespace(current_streak=2, done_today=False, streak_unit="weeks")
        tz = ZoneInfo("UTC")
        thursday = habit_week(db, h, stats, monday + timedelta(days=3), monday, tz, "monday")
        saturday = habit_week(db, h, stats, monday + timedelta(days=5), monday, tz, "monday")
    assert thursday.week_done == 1 and thursday.week_target == 3 and thursday.at_risk is False   # 2 needed, 4 days left
    assert saturday.at_risk is True and saturday.risk == "2 more this week to keep a 2-week streak · 2 days left"


def test_recorded_habit_time_this_week(c):
    hid = c.post("/api/habits", json={"name": "Reading"}).json()["id"]
    sid = c.post(f"/api/habits/{hid}/sessions").json()["id"]
    c.post(f"/api/habit-sessions/{sid}/stop")
    c.put(f"/api/habit-sessions/{sid}", json={"duration_seconds": 1500})
    w = c.get("/api/dashboard").json()["habit_weeks"][0]
    assert w["week_sessions"] == 1 and w["week_seconds"] == 1500


def test_goals_on_dashboard(c):
    today = datetime.now(UTC).date()
    assert c.get("/api/dashboard").json()["goals"] == []
    g = c.post("/api/goals", json={"title": "Run a 10k", "progress": 0.1,
                                   "target_date": (today + timedelta(days=10)).isoformat()}).json()
    from app.db.models import Goal
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        db.get(Goal, g["id"]).created_at = datetime.now(UTC) - timedelta(days=30)   # 75 % of the time has passed
        db.commit()
    c.post("/api/goals", json={"title": "Done already", "completed": True})
    goals = c.get("/api/dashboard").json()["goals"]
    assert [x["title"] for x in goals] == ["Run a 10k"]
    assert goals[0]["percent"] == 10 and goals[0]["days_left"] == 10 and goals[0]["behind"] is True


def test_habit_week_days_marks(c):
    from app.services.habits import week_start
    today = datetime.now(UTC).date()
    ws = week_start(today, "monday")
    hid = _habit_with_history(c, "Walk", 30, [(today - ws).days] if today != ws else [])
    marks = c.get("/api/dashboard").json()["habit_weeks"][0]["week_days"]
    i = (today - ws).days
    assert len(marks) == 7 and marks[i] == "today" and all(m == "future" for m in marks[i + 1:])
    if i > 0:
        assert marks[0] == "done" and all(m == "missed" for m in marks[1:i])
    c.put(f"/api/habits/{hid}/logs/{today.isoformat()}", json={})
    assert c.get("/api/dashboard").json()["habit_weeks"][0]["week_days"][i] == "done"
