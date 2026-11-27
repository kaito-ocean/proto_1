import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from tests.google_helpers import fake, gc  # noqa: F401

NY = ZoneInfo("America/New_York")
CAL = "me@example.com"


def tomorrow():
    return datetime.now(NY).date() + timedelta(days=1)


def at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY)


def chat(gc, text, script):
    gc.app.state.llm.script = list(script)
    conv = gc.post("/api/conversations", json={}).json()["id"]
    r = gc.post(f"/api/conversations/{conv}/messages", json={"content": text})
    return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]


def tool_results(gc):
    return [json.loads(m["content"]) for m in gc.app.state.llm.last_messages if m["role"] == "tool"]


def test_calendar_tools_only_when_connected(gc, fake):
    chat(gc, "add lunch to my calendar tomorrow", ["hello"])
    names = {t["function"]["name"] for t in gc.app.state.llm.last_tools}
    assert {"get_calendar_events", "create_calendar_event", "find_available_slots"} <= names
    assert "get_schedule" not in names and "create_event" not in names  # replaced while Google is connected
    assert "Google Calendar is connected" in gc.app.state.llm.last_messages[0]["content"]
    gc.post("/api/google/disconnect")
    chat(gc, "when am I free tomorrow?", ["hello"])
    names = {t["function"]["name"] for t in gc.app.state.llm.last_tools}
    assert "get_calendar_events" not in names and "get_schedule" in names and "find_available_slots" in names


def test_schedule_gym_tomorrow_with_conflict_and_confirm(gc, fake):
    d = tomorrow()
    fake.add_event(CAL, "Dinner with Sam", at(d, 18, 30), at(d, 19, 30))
    ev = chat(gc, "Schedule a gym session tomorrow at 6 PM", [
        [("create_calendar_event", {"title": "Gym session", "start": f"{d}T18:00", "duration_minutes": 60})],
        "Confirm below.",
    ])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert card["status"] == "pending" and "Google Calendar (Personal)" in card["summary"]
    assert "18:00–19:00" in card["summary"] and "overlaps: Dinner with Sam" in card["summary"]
    assert not [e for e in fake.events[CAL].values() if e["summary"] == "Gym session"]  # not before Confirm
    done = gc.post(f"/api/actions/{card['id']}/confirm").json()
    assert done["status"] == "executed"
    gym = next(e for e in fake.events[CAL].values() if e["summary"] == "Gym session")
    assert datetime.fromisoformat(gym["start"]["dateTime"].replace("Z", "+00:00")).astimezone(NY).hour == 18
    assert fake.inserts[-1]["sendUpdates"] == "none"


def test_find_event_then_move_it(gc, fake):
    d = tomorrow()
    fake.add_event(CAL, "Gym", at(d, 18), at(d, 19))
    ev = chat(gc, "Move my gym session from 6 PM to 7 PM", [
        [("get_calendar_events", {"start_date": str(d), "search": "gym"})],
        "Found it.",
    ])
    events = tool_results(gc)[0]["events"]
    assert [e["title"] for e in events] == ["Gym"] and events[0]["start"] == "18:00"
    ref = events[0]["event_ref"]
    ev = chat(gc, "yes move it", [[("update_calendar_event", {"event_ref": ref, "start": f"{d}T19:00"})], "Confirm below."])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert "move from" in card["summary"] and "19:00–20:00" in card["summary"]
    gc.post(f"/api/actions/{card['id']}/confirm")
    g = next(e for e in fake.events[CAL].values() if e["summary"] == "Gym")
    assert datetime.fromisoformat(g["start"]["dateTime"].replace("Z", "+00:00")).astimezone(NY).hour == 19


def test_repeating_event_requires_asking(gc, fake):
    d = tomorrow()
    fake.add_event(CAL, "Study", at(d, 10), at(d, 11), recurrence=["RRULE:FREQ=WEEKLY;COUNT=3"])
    gc.post("/api/calendar/sync")
    ref = gc.get("/api/schedule", params={"start": str(d)}).json()[0]["google_ref"]
    ev = chat(gc, "cancel study", [[("delete_calendar_event", {"event_ref": ref})], "Just this one or all?"])
    assert ev[1]["type"] == "tool" and ev[1]["status"] == "error"
    assert "Ask the user whether to delete only this occurrence" in tool_results(gc)[0]["error"]
    ev = chat(gc, "all of them", [[("delete_calendar_event", {"event_ref": ref, "scope": "series"})], "Confirm below."])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert card["destructive"] and "and all its repeats" in card["summary"]
    gc.post(f"/api/actions/{card['id']}/confirm")
    assert gc.get("/api/schedule", params={"start": str(d), "end": str(d + timedelta(days=20))}).json() == []


def test_find_available_slots_uses_real_busy_time(gc, fake):
    d = tomorrow()
    gc.patch("/api/settings/scheduling", json={"study_hours": [{"start": "09:00", "end": "13:00"}], "buffer_min": 0})
    fake.add_event(CAL, "Lecture", at(d, 9), at(d, 11))
    chat(gc, "find 2 hours to study tomorrow", [
        [("find_available_slots", {"duration_minutes": 120, "start_date": str(d), "end_date": str(d), "activity": "study"})],
        "Option 1 works?"])
    r = tool_results(gc)[0]
    assert [s["start"] for s in r["slots"]] == ["11:00"] and "study hours" in r["slots"][0]["why"]


def test_how_busy_am_i_tomorrow(gc, fake):
    d = tomorrow()
    fake.add_event(CAL, "A", at(d, 9), at(d, 10))
    fake.add_event(CAL, "B", at(d, 9, 30), at(d, 11))
    chat(gc, "How busy am I tomorrow?", [[("analyze_schedule", {"start_date": str(d), "days": 1})], "Fairly light."])
    day = tool_results(gc)[0]["days"][0]
    assert day["events"] == 2 and day["busy_minutes"] == 120 and day["conflicts"] == ["A ↔ B"]
    assert day["longest_free"] is not None


def test_create_without_confirmation_when_user_turned_it_off(gc, fake):
    gc.patch("/api/settings/scheduling", json={"confirm_before_creating": False})
    d = tomorrow()
    ev = chat(gc, "add reading at 8pm tomorrow", [
        [("create_calendar_event", {"title": "Reading", "start": f"{d}T20:00", "duration_minutes": 30})], "Added."])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert card["status"] == "executed"  # still shown, as done
    assert any(e["summary"] == "Reading" for e in fake.events[CAL].values())
    assert tool_results(gc)[0]["status"] == "executed"
    # deleting still always asks
    ref = gc.get("/api/schedule", params={"start": str(d)}).json()[0]["google_ref"]
    ev = chat(gc, "delete it", [[("delete_calendar_event", {"event_ref": ref})], "Confirm below."])
    assert next(e["action"] for e in ev if e["type"] == "action")["status"] == "pending"


def test_guests_only_when_given_and_past_times_rejected(gc, fake):
    d = tomorrow()
    ev = chat(gc, "meeting with john@example.com monday 2pm", [
        [("create_calendar_event", {"title": "Meeting with John", "start": f"{d}T14:00", "guests": ["john@example.com"]})],
        "Confirm."])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert "invites john@example.com by email" in card["summary"]
    ev = chat(gc, "yesterday", [[("create_calendar_event", {"title": "Old", "start": "2020-01-01T10:00"})], "Oops."])
    assert ev[1]["status"] == "error" and "in the past" in tool_results(gc)[0]["error"]


def test_weekly_repeat_rule(gc, fake):
    d = tomorrow()
    ev = chat(gc, "study every Monday and Wednesday", [
        [("create_calendar_event", {"title": "Study", "start": f"{d}T10:00", "duration_minutes": 90,
                                    "repeat": "weekly", "repeat_days": ["MO", "WE"]})], "Confirm."])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert "Weekly on Monday, Wednesday" in card["summary"]
    gc.post(f"/api/actions/{card['id']}/confirm")
    assert fake.inserts[-1]["body"]["recurrence"] == ["RRULE:FREQ=WEEKLY;BYDAY=MO,WE"]


def test_new_time_keeps_the_same_day(gc, fake):
    d = tomorrow() + timedelta(days=1)
    fake.add_event(CAL, "Dentist", at(d, 10), at(d, 11))
    gc.post("/api/calendar/sync")
    ref = gc.get("/api/schedule", params={"start": str(d)}).json()[0]["google_ref"]
    ev = chat(gc, "move dentist to 3pm", [[("update_calendar_event", {"event_ref": ref, "new_time": "15:00"})], "ok"])
    card = next(e["action"] for e in ev if e["type"] == "action")
    assert f"to {at(d, 15):%a %b %-d} 15:00–16:00" in card["summary"]
    chat(gc, "x", [[("get_calendar_events", {"search": "dentist"})], "ok"])
    found = tool_results(gc)[0]["events"]
    assert found and found[0]["when"].startswith(at(d, 10).strftime("%a %b %-d"))  # searched without dates, found days ahead


def test_chat_keeps_working_when_google_is_down(gc, fake):
    gc.post("/api/calendar/sync")
    gc.app.state.gsync.state.synced_at = None  # stale -> the turn tries to sync first
    fake.fail_next = [503] * 30
    ev = chat(gc, "what's up today?", [[("get_calendar_events", {})], "Here's your day."])
    types = [e["type"] for e in ev]
    assert types[-1] == "done" and "error" not in types  # the reply completes normally
    assert "503" in gc.get("/api/calendar/status").json()["error"]  # and the problem is visible in Calendar
