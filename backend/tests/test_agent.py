import json
from datetime import datetime, timedelta, timezone

import pytest

from app.ai.tools import TOOLS, parse_args
from zoneinfo import ZoneInfo


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "America/New_York"})
    return client


def events(r):
    return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]


def chat(c, text, script, conv=None):
    c.app.state.llm.script = list(script)
    conv = conv or c.post("/api/conversations", json={}).json()["id"]
    ev = events(c.post(f"/api/conversations/{conv}/messages", json={"content": text}))
    return conv, ev


def tomorrow_local():
    return (datetime.now(ZoneInfo("America/New_York")) + timedelta(days=1)).date()


# ---------- write tools only propose ----------

def test_write_tool_proposes_and_confirm_executes(c):
    day = tomorrow_local()
    conv, ev = chat(c, "Remind me to study finance tomorrow at 10 AM", [
        [("create_event", {"title": "Study finance", "start": f"{day}T10:00", "category": "study"})],
        "I've prepared it — confirm below.",
    ])
    types = [e["type"] for e in ev]
    assert types == ["start", "action", "delta", "done"]
    action = ev[1]["action"]
    assert action["status"] == "pending" and action["tool"] == "create_event"
    assert "Study finance" in action["summary"] and "10:00–11:00" in action["summary"]
    assert c.get("/api/events", params={"start": str(day)}).json() == []  # nothing created yet!

    # The model was told the truth: proposed, not done.
    tool_msg = c.app.state.llm.last_messages[-1]
    assert tool_msg["role"] == "tool" and "awaiting_user_confirmation" in tool_msg["content"]

    done = c.post(f"/api/actions/{action['id']}/confirm").json()
    assert done["status"] == "executed"
    created = c.get("/api/events", params={"start": str(day)}).json()
    assert len(created) == 1 and created[0]["category"] == "study"
    # local 10:00 New York, stored as UTC
    start = datetime.fromisoformat(created[0]["start_at"]).astimezone(ZoneInfo("America/New_York"))
    assert (start.hour, start.minute) == (10, 0)
    # confirming twice never runs it twice
    assert c.post(f"/api/actions/{action['id']}/confirm").json()["status"] == "executed"
    assert len(c.get("/api/events", params={"start": str(day)}).json()) == 1

    # The outcome is recorded for the model's next turn, and the card shows in the conversation.
    detail = c.get(f"/api/conversations/{conv}").json()
    assert [a["status"] for a in detail["actions"]] == ["executed"]
    chat(c, "thanks", ["You're welcome"], conv)
    hist = c.app.state.llm.last_messages
    assert any(m["role"] == "tool" and "confirmed_and_executed" in m["content"] for m in hist)


def test_reject_changes_nothing(c):
    _, ev = chat(c, "add task", [[("create_task", {"title": "Buy notebook"})], "Confirm below."])
    aid = ev[1]["action"]["id"]
    assert c.post(f"/api/actions/{aid}/reject").json()["status"] == "rejected"
    assert c.post(f"/api/actions/{aid}/confirm").json()["status"] == "rejected"  # can't confirm after cancel
    assert c.get("/api/tasks").json() == []


def test_delete_is_flagged_destructive_and_describes_target(c):
    t = c.post("/api/tasks", json={"title": "Old essay"}).json()
    _, ev = chat(c, "delete the old essay task", [[("delete_task", {"task_id": t["id"]})], "Confirm below."])
    a = ev[1]["action"]
    assert a["destructive"] and "Old essay" in a["summary"]
    c.post(f"/api/actions/{a['id']}/confirm")
    assert c.get("/api/tasks").json() == []


def test_failed_execution_is_reported(c):
    t = c.post("/api/tasks", json={"title": "X"}).json()
    _, ev = chat(c, "complete it", [[("update_task", {"task_id": t["id"], "status": "completed"})], "ok"])
    c.delete(f"/api/tasks/{t['id']}")  # deleted before the user confirms
    res = c.post(f"/api/actions/{ev[1]['action']['id']}/confirm").json()
    assert res["status"] == "failed" and "No task with id" in res["error"]


# ---------- read tools run immediately ----------

def test_read_tools_feed_results_back(c):
    c.post("/api/tasks", json={"title": "Email professor", "priority": "urgent"})
    _, ev = chat(c, "what's urgent?", [[("get_tasks", {"status": "open"})], "Email your professor."])
    assert [e["type"] for e in ev] == ["start", "tool", "delta", "done"]
    assert ev[1]["status"] == "done" and "1 tasks" in ev[1]["label"]
    tool_result = json.loads(c.app.state.llm.last_messages[-1]["content"])
    assert tool_result["tasks"][0]["title"] == "Email professor" and tool_result["tasks"][0]["priority"] == "urgent"


def test_bad_arguments_and_unknown_tools_go_back_to_model(c):
    _, ev = chat(c, "x", [[("create_task", {"title": ""}), ("launch_rocket", {})],
                          [("create_task", {"title": "Fixed"})], "Done proposing."])
    assert [e["type"] for e in ev] == ["start", "tool", "tool", "action", "delta", "done"]
    sent = c.app.state.llm.last_messages
    errors = [json.loads(m["content"]) for m in sent if m["role"] == "tool"][:2]
    assert "Invalid arguments" in errors[0]["error"] and "Unknown tool" in errors[1]["error"]


def test_bad_id_is_a_tool_error_not_a_card(c):
    _, ev = chat(c, "x", [[("update_task", {"task_id": 999, "status": "completed"})], "Sorry."])
    assert ev[1]["type"] == "tool" and ev[1]["status"] == "error" and "No task with id 999" in ev[1]["label"]


def test_round_limit(c):
    _, ev = chat(c, "loop", [[("get_tasks", {})]] * 10)
    assert "too many tool steps" in "".join(e.get("content", "") for e in ev if e["type"] == "delta")
    assert c.app.state.llm.calls == 6


def test_identical_proposals_are_deduplicated(c):
    _, ev = chat(c, "x", [[("create_task", {"title": "A"}), ("create_task", {"title": "A"})], "ok"])
    assert [e["type"] for e in ev].count("action") == 1


# ---------- habits, notes, memory, context ----------

def test_habit_logging_flow(c):
    gym = c.post("/api/habits", json={"name": "Exercise"}).json()
    study = c.post("/api/habits", json={"name": "Study", "target_value": 120, "unit": "minutes"}).json()
    _, ev = chat(c, "I went to the gym today and studied for two hours", [
        [("get_habit_progress", {})],
        [("log_habit", {"habit_id": gym["id"]}), ("log_habit", {"habit_id": study["id"], "value": 120})],
        "Confirm below to log both.",
    ])
    actions = [e["action"] for e in ev if e["type"] == "action"]
    assert [a["summary"] for a in actions] == ["Check off “Exercise” for today", "Check off “Study” for today — 120 minutes"]
    for a in actions:
        c.post(f"/api/actions/{a['id']}/confirm")
    stats = {h["name"]: h["stats"]["done_today"] for h in c.get("/api/habits").json()}
    assert stats == {"Exercise": True, "Study": True}


def test_study_flow_reads_note_and_saves_flashcards(c):
    course = c.post("/api/courses", json={"name": "Accounting"}).json()
    note = c.post("/api/notes", json={"title": "Lecture 3", "content": "Depreciation spreads cost over useful life.",
                                      "course_id": course["id"]}).json()
    _, ev = chat(c, "Summarize my latest accounting notes and make flashcards", [
        [("search_notes", {"course_id": course["id"]})],
        [("get_note", {"note_id": note["id"]})],
        [("create_note", {"title": "Lecture 3 flashcards", "content": "**Q:** What is depreciation?\n**A:** …",
                          "course_id": course["id"]})],
        "## From your notes\n…",
    ])
    got_note = [json.loads(m["content"]) for m in c.app.state.llm.last_messages if m["role"] == "tool"]
    assert got_note[1]["content"] == "Depreciation spreads cost over useful life."
    action = next(e["action"] for e in ev if e["type"] == "action")
    assert action["summary"].startswith("Save a new note “Lecture 3 flashcards” in Accounting")


def test_memories_are_reviewable_and_used(c):
    _, ev = chat(c, "I study best in the morning, remember that", [
        [("save_memory", {"content": "Studies best in the morning", "category": "preference"})], "Confirm below."])
    c.post(f"/api/actions/{ev[1]['action']['id']}/confirm")
    mems = c.get("/api/memories").json()
    assert [m["content"] for m in mems] == ["Studies best in the morning"]
    chat(c, "plan my day", ["ok"])
    assert "Studies best in the morning" in c.app.state.llm.last_messages[0]["content"]
    m = c.patch(f"/api/memories/{mems[0]['id']}", json={"content": "Studies best before noon"}).json()
    assert m["content"] == "Studies best before noon"
    assert c.delete(f"/api/memories/{m['id']}").status_code == 204
    chat(c, "again", ["ok"])
    assert "before noon" not in c.app.state.llm.last_messages[0]["content"]


def test_notion_tools_hidden_when_not_connected(c):
    chat(c, "add a task and put it in notion", ["hello"])
    names = {t["function"]["name"] for t in c.app.state.llm.last_tools}
    assert "create_task" in names and "search_notion" not in names


def test_schedule_tool_and_naive_datetimes():
    tz = ZoneInfo("America/New_York")
    args = parse_args(TOOLS["create_event"], {"title": "x", "start": "2026-12-01T10:00"}, tz)
    assert args.start.tzinfo == tz
    with pytest.raises(Exception):
        parse_args(TOOLS["create_event"], {"title": "x", "start": "2026-12-01T10:00", "bogus": 1}, tz)


def test_tool_schemas_are_compact_and_complete():
    for t in TOOLS.values():
        params = t.schema()["function"]["parameters"]
        assert "$defs" not in json.dumps(params) and "$ref" not in json.dumps(params)
        for field in t.args.model_fields:
            assert field in params.get("properties", {}), f"{t.name}.{field} missing from schema"


def test_fuzzy_search_and_course_names(c):
    c.post("/api/tasks", json={"title": "Email professor"})
    course = c.post("/api/courses", json={"name": "Accounting 101"}).json()
    c.post("/api/notes", json={"title": "Lecture 3", "content": "Depreciation", "course_id": course["id"]})
    chat(c, "x", [[("get_tasks", {"search": "emailing my professor"}), ("search_notes", {"query": "accounting notes"})], "ok"])
    results = [json.loads(m["content"]) for m in c.app.state.llm.last_messages if m["role"] == "tool"]
    assert [t["title"] for t in results[0]["tasks"]] == ["Email professor"]
    assert [n["title"] for n in results[1]["notes"]] == ["Lecture 3"]


def test_free_time_has_minutes_and_skips_the_past(c):
    chat(c, "x", [[("get_schedule", {})], "ok"])
    day = json.loads(c.app.state.llm.last_messages[-1]["content"])["days"][0]
    for slot in day["free_time"]:
        if slot != "none left":
            assert slot.endswith(" min)")
            start = slot.split("–")[0]
            assert start >= datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M")[:2]  # not earlier than now


def test_rounds_are_separated(c):
    _, ev = chat(c, "x", [{"text": "Let me check:", "calls": [("get_tasks", {})]}, "Here it is."])
    text = "".join(e.get("content", "") for e in ev if e["type"] == "delta")
    assert text == "Let me check:\n\nHere it is."


def test_checkoff_habit_ignores_amount(c):
    h = c.post("/api/habits", json={"name": "Exercise"}).json()
    _, ev = chat(c, "gym", [[("log_habit", {"habit_id": h["id"], "value": 0})], "ok"])
    a = ev[1]["action"]
    assert a["summary"] == "Check off “Exercise” for today"
    c.post(f"/api/actions/{a['id']}/confirm")
    assert c.get("/api/habits").json()[0]["stats"]["done_today"] is True


def test_promise_without_tool_call_is_corrected(c):
    h = c.post("/api/habits", json={"name": "Exercise"}).json()
    conv, ev = chat(c, "went to the gym", [
        "I'll propose logging Exercise. Confirm below.",          # no tool call: a broken promise
        [("log_habit", {"habit_id": h["id"]})],                  # after the nudge it calls the tool
        "Now there's a card to confirm.",
    ])
    assert [e["type"] for e in ev].count("action") == 1
    nudge = [m for m in c.app.state.llm.last_messages if m["role"] == "user" and "Automatic check" in m["content"]]
    assert len(nudge) == 1
    # the nudge is internal: it never appears as a user message in the saved conversation
    users = [m["content"] for m in c.get(f"/api/conversations/{conv}").json()["messages"] if m["role"] == "user"]
    assert users == ["went to the gym"]


def test_false_claim_is_corrected_once(c):
    _, ev = chat(c, "add a task", ["I've added the task for you.", "Correction: nothing was added yet.", "extra"])
    text = "".join(e.get("content", "") for e in ev if e["type"] == "delta")
    assert "Correction" in text and "extra" not in text  # nudged once, then stops
    assert c.get("/api/tasks").json() == []


def test_no_nudge_for_normal_answers(c):
    _, ev = chat(c, "hi", ["Hello! How can I help?", "should not be used"])
    assert c.app.state.llm.calls == 1


def test_tools_follow_the_topic_and_unshown_tools_still_work(c):
    chat(c, "hi", ["hello"])
    assert {t["function"]["name"] for t in c.app.state.llm.last_tools} == {"get_daily_summary"}
    conv, _ = chat(c, "add a task: buy milk", ["ok"])
    names = {t["function"]["name"] for t in c.app.state.llm.last_tools}
    assert {"create_task", "get_tasks"} <= names and "create_calendar_event" not in names
    chat(c, "yes", ["fine"], conv)  # a follow-up keeps the previous topic
    assert "create_task" in {t["function"]["name"] for t in c.app.state.llm.last_tools}
    chat(c, "thanks!", [[("get_habit_progress", {})], "done"], conv)  # not shown, still allowed and run
    tool_msgs = [m for m in c.app.state.llm.last_messages if m["role"] == "tool"]
    assert "habits" in tool_msgs[-1]["content"]
    assert "log_habit" in {t["function"]["name"] for t in c.app.state.llm.last_tools}  # its group is shown next
