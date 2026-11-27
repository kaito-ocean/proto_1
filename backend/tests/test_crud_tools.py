"""The assistant can create, edit and delete every kind of item the app manages (tasks, habits, goals, School
courses and assignments, notes, events), always through a confirm card. Ollama is replaced by a scripted fake."""

import json

import pytest

from app.ai.tools import TOOL_PERMISSIONS, TOOLS
from app.security.rbac import Perm


def propose(client, text, calls):
    """Send a message whose scripted reply calls `calls`; return the proposed actions (nothing executed yet)."""
    llm = client.app.state.llm
    llm.script = [calls, "Confirm below."]
    conv = client.post("/api/conversations", json={}).json()["id"]
    body = client.post(f"/api/conversations/{conv}/messages", json={"content": text}).text
    events = [json.loads(l[5:]) for l in body.splitlines() if l.startswith("data:")]
    errors = [e for e in events if e["type"] == "tool" and e.get("error")]
    assert not errors, errors
    return [e["action"] for e in events if e["type"] == "action"]


def confirm(client, action):
    r = client.post(f"/api/actions/{action['id']}/confirm").json()
    assert r["status"] == "executed", r
    return r


def test_every_kind_of_item_has_create_edit_delete_tools():
    kinds = {
        "task": ("create_task", "update_task", "delete_task"),
        "habit": ("create_habit", "update_habit", "delete_habit"),
        "goal": ("create_goal", "update_goal", "delete_goal"),
        "course": ("create_course", "update_course", "delete_course"),
        "assignment": ("create_assignment", "update_assignment", "delete_assignment"),
        "note": ("create_note", "update_note", "delete_note"),
        "event": ("create_event", "update_event", "delete_event"),
        "google event": ("create_calendar_event", "update_calendar_event", "delete_calendar_event"),
    }
    for kind, names in kinds.items():
        for n in names:
            assert n in TOOLS, (kind, n)
            assert TOOLS[n].kind == "write" and TOOL_PERMISSIONS[n][0] == Perm.OWNER_WRITE, n
        assert TOOLS[names[2]].destructive, names[2]


def test_habits(client):
    [a] = propose(client, "add a habit: read 30 minutes daily",
                  [("create_habit", {"name": "Read", "target_value": 30, "unit": "minutes"})])
    assert a["summary"] == "Add habit “Read” (daily, 30 minutes)" and not client.get("/api/habits").json()
    confirm(client, a)
    h = client.get("/api/habits").json()[0]
    [a] = propose(client, "make my reading habit 3 times a week",
                  [("update_habit", {"habit_id": h["id"], "frequency": "weekly", "times_per_week": 3})])
    confirm(client, a)
    h = client.get("/api/habits").json()[0]
    assert h["frequency"] == "weekly" and h["target_per_period"] == 3
    [a] = propose(client, "I read today", [("log_habit", {"habit_id": h["id"], "value": 30})])
    confirm(client, a)
    [a] = propose(client, "oops, undo that habit check-off", [("unlog_habit", {"habit_id": h["id"]})])
    confirm(client, a)
    assert client.get("/api/habits").json()[0]["stats"]["done_today"] is False
    [a] = propose(client, "delete the reading habit", [("delete_habit", {"habit_id": h["id"]})])
    assert a["destructive"]
    confirm(client, a)
    assert client.get("/api/habits").json() == []


def test_goals(client):
    [a] = propose(client, "new goal: pass CFA level 1 by June 2027",
                  [("create_goal", {"title": "Pass CFA L1", "target_date": "2027-06-01"})])
    confirm(client, a)
    g = client.get("/api/goals").json()[0]
    llm = client.app.state.llm
    llm.script = [[("get_goals", {})], "ok"]
    conv = client.post("/api/conversations", json={}).json()["id"]
    client.post(f"/api/conversations/{conv}/messages", json={"content": "what are my goals?"})
    res = [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][0]
    assert res["goals"][0]["title"] == "Pass CFA L1"
    [a] = propose(client, "I'm 40% through my CFA target", [("update_goal", {"goal_id": g["id"], "progress_percent": 40})])
    assert "progress_percent → 40" in a["summary"]
    confirm(client, a)
    assert client.get("/api/goals").json()[0]["progress"] == 0.4
    [a] = propose(client, "delete that goal", [("delete_goal", {"goal_id": g["id"]})])
    confirm(client, a)
    assert client.get("/api/goals").json() == []


def test_school_courses_and_assignments(client):
    c = client.post("/api/courses", json={"name": "History"}).json()
    x = client.post("/api/assignments", json={"course_id": c["id"], "title": "Essay"}).json()
    [a] = propose(client, "delete the essay assignment", [("delete_assignment", {"assignment_id": x["id"]})])
    assert a["destructive"] and "Essay" in a["summary"]
    confirm(client, a)
    assert client.get("/api/assignments").json() == []
    [a] = propose(client, "remove my history course", [("delete_course", {"course_id": c["id"]})])
    confirm(client, a)
    assert client.get("/api/courses").json() == []


def test_notes(client):
    n = client.post("/api/notes", json={"title": "Lecture 1", "content": "Intro"}).json()
    [a] = propose(client, "add the summary to my lecture 1 note",
                  [("update_note", {"note_id": n["id"], "append": "## Summary\n- point"})])
    assert "add" in a["summary"] and "at the end" in a["summary"]
    confirm(client, a)
    assert client.get(f"/api/notes/{n['id']}").json()["content"] == "Intro\n\n## Summary\n- point"
    [a] = propose(client, "delete that note", [("delete_note", {"note_id": n["id"]})])
    confirm(client, a)
    assert client.get(f"/api/notes/{n['id']}").status_code == 404


def test_local_events(client):
    ev = client.post("/api/events", json={"title": "Study group", "start_at": "2030-01-10T15:00:00Z",
                                          "end_at": "2030-01-10T16:30:00Z"}).json()
    [a] = propose(client, "move study group to 6pm", [("update_event", {"event_id": ev["id"], "start": "2030-01-10T18:00:00+00:00"})])
    confirm(client, a)
    moved = client.get(f"/api/events/{ev['id']}").json()
    assert moved["start_at"].startswith("2030-01-10T18:00") and moved["end_at"].startswith("2030-01-10T19:30")
    [a] = propose(client, "cancel the study group", [("delete_event", {"event_id": ev["id"]})])
    confirm(client, a)
    assert client.get(f"/api/events/{ev['id']}").status_code == 404


def test_nothing_changes_without_confirm_and_cancel_works(client):
    [a] = propose(client, "add a goal", [("create_goal", {"title": "Run a marathon"})])
    assert client.post(f"/api/actions/{a['id']}/reject").json()["status"] == "rejected"
    assert client.get("/api/goals").json() == []


def test_routing_offers_the_right_tools():
    from app.ai.routing import select_tools
    def offered(text):
        return select_tools([{"role": "user", "content": text}])
    assert {"create_goal", "update_goal", "delete_goal", "get_goals"} <= offered("set a new goal for this year")
    assert {"delete_habit", "update_habit", "create_habit"} <= offered("delete my meditation habit")
    assert {"update_note", "delete_note"} <= offered("delete my lecture notes")
    assert {"delete_assignment", "delete_course"} <= offered("remove the essay assignment from my course")
    assert {"update_event", "delete_event"} <= offered("cancel my meeting tomorrow")


def test_habit_tools_offered_for_common_spellings():
    from app.ai.routing import select_tools
    for text in ("edit one of my habbits", "delete my habit", "change my morning routine", "rename my habbit"):
        assert {"update_habit", "delete_habit", "get_habit_progress"} <= select_tools(
            [{"role": "user", "content": text}]), text
