from datetime import datetime, timedelta, timezone

from app.db.session import SessionLocal
from app.services.notifications import scan

UTC = timezone.utc


def run_scan(now=None):
    with SessionLocal() as db:
        return scan(db, now)


def test_reminders_are_created_once(client):
    # the 8:00 "Plan your day" reminder is only used when the morning briefing (v2.1) is off
    client.put("/api/assistant/settings", json={"morning_on": False})
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    now = datetime.now(UTC)
    course = client.post("/api/courses", json={"name": "Finance"}).json()
    client.post("/api/assignments", json={"course_id": course["id"], "title": "PS 4",
                                          "due_at": (now + timedelta(hours=5)).isoformat()})
    client.post("/api/assignments", json={"course_id": course["id"], "title": "Far away",
                                          "due_at": (now + timedelta(days=5)).isoformat()})
    t = client.post("/api/tasks", json={"title": "Pay rent", "due_at": (now - timedelta(hours=1)).isoformat()}).json()
    client.post("/api/events", json={"title": "Dentist", "start_at": (now + timedelta(minutes=10)).isoformat(),
                                     "end_at": (now + timedelta(minutes=40)).isoformat()})
    client.patch("/api/notifications/settings", json={"habit_reminder_time": "00:00", "daily_plan_time": "00:00"})
    client.post("/api/habits", json={"name": "Read"})

    assert run_scan() == 5
    assert run_scan() == 0  # second scan: nothing new
    titles = {n["kind"]: n["title"] for n in client.get("/api/notifications").json()}
    assert titles["assignment_due"].startswith("Assignment due today") and "PS 4" in titles["assignment_due"]
    assert titles["task_overdue"] == "Overdue: Pay rent"
    assert "Dentist" in titles["event_soon"]
    assert titles["habit"] == "1 habit left today" and titles["daily_plan"] == "Plan your day"
    assert client.get("/api/notifications/unread_count").json() == {"count": 5}

    # Moving the due date creates a fresh reminder for the new date
    client.patch(f"/api/tasks/{t['id']}", json={"due_at": (now - timedelta(minutes=5)).isoformat()})
    assert run_scan() == 1


def test_read_and_settings(client):
    # the 8:00 "Plan your day" reminder is only used when the morning briefing (v2.1) is off
    client.put("/api/assistant/settings", json={"morning_on": False})
    client.patch("/api/notifications/settings", json={"daily_plan_time": "00:00", "habits": False})
    assert client.post("/api/notifications/scan").json() == {"created": 1}
    n = client.get("/api/notifications").json()[0]
    assert client.post(f"/api/notifications/{n['id']}/read").json()["read"] is True
    assert client.get("/api/notifications", params={"unread_only": True}).json() == []
    assert client.patch("/api/notifications/settings", json={"daily_plan_time": "8am"}).status_code == 422


def test_disabled_kinds_and_completed_items_dont_notify(client):
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    client.patch("/api/notifications/settings", json={"overdue_tasks": False, "habits": False, "daily_plan": False})
    now = datetime.now(UTC)
    client.post("/api/tasks", json={"title": "Old", "due_at": (now - timedelta(days=1)).isoformat()})
    client.post("/api/tasks", json={"title": "Done", "status": "completed", "due_at": (now - timedelta(days=1)).isoformat()})
    assert run_scan() == 0


def test_week_analytics_and_report_tool(client):
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    now = datetime.now(UTC)
    t = client.post("/api/tasks", json={"title": "A"}).json()
    client.patch(f"/api/tasks/{t['id']}", json={"status": "completed"})
    client.post("/api/events", json={"title": "Study", "category": "study", "start_at": now.isoformat(),
                                     "end_at": (now + timedelta(minutes=90)).isoformat()})
    h = client.post("/api/habits", json={"name": "Read"}).json()
    client.post("/api/habits", json={"name": "Run"})
    client.put(f"/api/habits/{h['id']}/logs/{now.date().isoformat()}", json={})
    r = client.get("/api/analytics/week").json()
    assert r["tasks_completed"] == 1 and r["minutes_by_category"]["study"] == 90
    today = next(d for d in r["days"] if d["day"] == now.date().isoformat())
    assert (today["habits_done"], today["habits_total"]) == (1, 2)
    assert r["best_habit"] == "Read" and r["habit_to_focus_on"] == "Run"

    client.app.state.llm.script = [[("get_weekly_report", {})], "Nice week!"]
    conv = client.post("/api/conversations", json={}).json()["id"]
    client.post(f"/api/conversations/{conv}/messages", json={"content": "weekly report"})
    import json
    report = json.loads(client.app.state.llm.last_messages[-1]["content"])
    assert report["tasks_completed"] == 1 and report["hours_scheduled_by_category"] == {"study": 1.5}


def test_morning_briefing_replaces_plan_your_day_reminder(client):
    from app.db.models import Notification
    from sqlalchemy import select
    run_scan()
    with SessionLocal() as db:
        assert not db.scalars(select(Notification).where(Notification.kind == "daily_plan")).all()


def test_time_breakdown_by_event_and_free_time(client):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    day = datetime.now(ZoneInfo("UTC")).replace(hour=0, minute=0, second=0, microsecond=0)
    def ev(title, h1, h2):
        client.post("/api/events", json={"title": title, "start_at": (day + timedelta(hours=h1)).isoformat(),
                                         "end_at": (day + timedelta(hours=h2)).isoformat()})
    ev("Sleep Time", 0, 7)
    ev("sleep  time", 23, 24)          # same activity, different spacing/case: one slice
    ev("Gym", 18, 19)
    ev("Call", 18.5, 19.5)            # overlaps Gym: free time counts the gap only once
    r = client.get("/api/analytics/time?period=today").json()
    by = {x["label"]: x["minutes"] for x in r["slices"]}
    assert by["Sleep Time"] == 480 and by["Gym"] == 60 and by["Call"] == 60
    assert r["busy_minutes"] == 480 + 90 and by["Free time"] == 24 * 60 - 570
    assert r["slices"][-1]["kind"] == "free"
    day_total = {x["label"]: x["minutes"] for x in r["by_day"]}
    assert day_total["Sleep Time"] == 480 and "Free time" not in day_total
    assert client.get("/api/analytics/time?period=week").json()["period"] == "week"
    assert client.get("/api/analytics/time?period=year").status_code == 422
