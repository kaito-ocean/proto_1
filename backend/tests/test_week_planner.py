import asyncio
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.db.session import SessionLocal
from app.services.week_planner import week_overview
from tests.google_helpers import fake, gc  # noqa: F401

NY = ZoneInfo("America/New_York")
CAL = "me@example.com"


def start():
    return datetime.now(NY).date() + timedelta(days=1)


def at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY)


def overview(gc, d):
    with SessionLocal() as db:
        return asyncio.run(week_overview(db, gc.app.state.gcal, d, 7))


def test_week_overview_combines_everything(gc, fake):
    d = start()
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "09:00", "end": "17:00"}, "buffer_min": 0,
                                               "study_hours": [{"start": "09:00", "end": "17:00"}]})
    fake.add_event(CAL, "Lecture", at(d, 9), at(d, 12))
    fake.add_event(CAL, "Seminar", at(d, 11), at(d, 13))  # conflict
    gc.post("/api/calendar/sync")
    gc.post("/api/tasks", json={"title": "Finance problem set", "priority": "urgent", "estimated_minutes": 120,
                                "due_at": at(d + timedelta(days=2), 17).isoformat()})
    gc.post("/api/tasks", json={"title": "Old essay", "due_at": at(d - timedelta(days=3), 9).isoformat()})
    gc.post("/api/tasks", json={"title": "Plan trip", "priority": "high"})
    course = gc.post("/api/courses", json={"name": "Accounting"}).json()
    gc.post("/api/assignments", json={"course_id": course["id"], "title": "Midterm", "kind": "exam",
                                      "due_at": at(d + timedelta(days=4), 9).isoformat()})
    gc.post("/api/habits", json={"name": "Run", "frequency": "weekly", "target_per_period": 3})
    gc.post("/api/goals", json={"title": "CFA L1", "progress": 0.4, "target_date": str(d + timedelta(days=20))})

    o = overview(gc, d)
    assert o["calendar"]["conflicts"] == 1 and o["calendar"]["busiest_day"].startswith(d.strftime("%A"))
    assert [t["title"] for t in o["tasks_due"]] == ["Finance problem set"]
    assert o["overdue_tasks"] == ["Old essay"] and o["important_tasks_without_date"] == ["Plan trip"]
    assert [x["title"] for x in o["deadlines"]] == ["Midterm"]
    assert o["habits"][0]["target"] == "3× per week" and o["goals_due_soon"][0]["title"] == "CFA L1"
    # 2 h task + exam estimated at 3 h of study (v2.1: by type/points; was a flat 1.5 h)
    assert o["workload"]["estimated_work_hours"] == 5.0 and o["workload"]["fits"]

    # Suggestions: most important first, each slot before its deadline, slots don't overlap, nothing scheduled
    sug = o["suggestions"]
    assert [s["for"] for s in sug] == ["Finance problem set", "Midterm (Accounting)"]
    assert all(s["suggested_slot"] for s in sug)
    assert sug[0]["suggested_slot"].split()[0] in {(d + timedelta(days=i)).strftime("%A") for i in range(3)}
    assert sug[0]["suggested_slot"] != sug[1]["suggested_slot"]
    assert not any(e["summary"] in ("Finance problem set", "Midterm") for e in fake.events[CAL].values())


def test_overloaded_week_is_flagged(gc, fake):
    d = start()
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "09:00", "end": "10:00"}, "days_available": [0]})
    gc.post("/api/tasks", json={"title": "Huge project", "priority": "high", "estimated_minutes": 1200,
                                "due_at": at(d + timedelta(days=5), 9).isoformat()})
    o = overview(gc, d)
    assert not o["workload"]["fits"] and "more than your free time" in o["workload"]["note"]


def test_plan_week_tool_and_endpoint(gc, fake):
    d = start()
    gc.post("/api/tasks", json={"title": "Read chapter 4", "estimated_minutes": 60, "due_at": at(d + timedelta(days=1), 20).isoformat()})
    gc.app.state.llm.script = [[("plan_week", {"start_date": str(d)})], "Here's a plan."]
    conv = gc.post("/api/conversations", json={}).json()["id"]
    gc.post(f"/api/conversations/{conv}/messages", json={"content": "Analyze my upcoming week and help me plan it"})
    result = json.loads(gc.app.state.llm.last_messages[-1]["content"])
    assert result["suggestions"][0]["for"] == "Read chapter 4" and result["suggestions"][0]["suggested_slot"]
    assert "don't" in gc.app.state.llm.last_messages[0]["content"] or "fill every free block" in gc.app.state.llm.last_messages[0]["content"]
    r = gc.get("/api/calendar/week-overview", params={"start_date": str(d)}).json()
    assert r["tasks_due"][0]["title"] == "Read chapter 4"
