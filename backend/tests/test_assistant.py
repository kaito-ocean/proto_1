"""The background assistant: settings, briefings, suggestions (with confirm), check-ins at the chosen frequency,
quiet hours, daily limit, learning from skips, Canvas/clash updates, and delivery (bell, chat, Telegram, desktop).
Times are fixed; the model is a scripted fake."""

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.channels.telegram import delivery
from app.db.models import CanvasSyncRun, Conversation, Notification, PendingAction
from app.db.session import SessionLocal
from app.services import assistant as svc

NY = ZoneInfo("America/New_York")


def at(h, m=0, day=15):
    return datetime(2030, 1, day, h, m, tzinfo=NY)  # a Tuesday


class FakeBot:
    """Stands in for the Telegram bot and the owner's chat: records what would be sent to the owner."""
    def __init__(self):
        self.sent = []

    def owner_chat(self):
        return self

    async def send(self, html, buttons=None, reply_to=None):
        self.sent.append((html, buttons))

    async def send_photo(self, png, reply_to=None):
        pass

    async def aclose(self):
        pass


@pytest.fixture
def env(client):
    client.patch("/api/settings/general", json={"timezone": "America/New_York"})
    delivery.OUTBOX.drain()
    client.app.state.llm.reply = ["Good morning! ", "- Lecture at 09:00\nFocus: start the essay."]
    client.app.state.telegram = client.bot = FakeBot()
    return client


def tick(client, when):
    return asyncio.run(svc.tick(client.app.state, now=when))


def notes(kind=None):
    with SessionLocal() as db:
        q = select(Notification).order_by(Notification.id)
        if kind:
            q = q.where(Notification.kind == kind)
        return list(db.scalars(q))


# ---------- settings ----------

def test_settings_and_frequency(env):
    s = env.get("/api/assistant/settings").json()
    assert s["settings"]["morning_time"] == "07:30" and s["settings"]["checkin_hours"] == 3.0
    assert s["status"]["checkins_per_day"] == 3                       # 12:00, 15:00, 18:00 in 09:00–20:00
    s = env.put("/api/assistant/settings", json={"checkin_hours": 2, "morning_time": "06:45"}).json()
    assert s["settings"]["checkin_hours"] == 2 and s["status"]["checkins_per_day"] == 5
    assert s["status"]["next_morning"].endswith("06:45")
    assert env.put("/api/assistant/settings", json={"checkin_hours": 1.5}).json()["status"]["checkins_per_day"] == 7
    for bad in ({"checkin_hours": 0.2}, {"checkin_hours": 13}, {"morning_time": "25:00"},
                {"checkin_start": "18:00", "checkin_end": "09:00"}, {"nonsense": 1}):
        assert env.put("/api/assistant/settings", json=bad).status_code == 422, bad


def test_checkin_slots():
    s = svc.AssistantSettings(checkin_hours=3, checkin_start="09:00", checkin_end="20:00")
    assert [t.strftime("%H:%M") for t in svc.checkin_slots(at(0).date(), s, NY)] == ["12:00", "15:00", "18:00"]
    s = svc.AssistantSettings(checkin_hours=0.5, checkin_start="09:00", checkin_end="10:30")
    assert [t.strftime("%H:%M") for t in svc.checkin_slots(at(0).date(), s, NY)] == ["09:30", "10:00", "10:30"]


def test_quiet_hours_wrap_midnight():
    s = svc.AssistantSettings(quiet_start="22:30", quiet_end="07:00")
    assert svc.in_quiet_hours(at(23), s) and svc.in_quiet_hours(at(6, 59), s)
    assert not svc.in_quiet_hours(at(7), s) and not svc.in_quiet_hours(at(12), s)


# ---------- briefings ----------

def test_morning_briefing_once_at_the_set_time(env):
    env.post("/api/events", json={"title": "Lecture", "start_at": at(9).isoformat(), "end_at": at(10, 15).isoformat()})
    assert "morning" not in tick(env, at(7, 29))
    assert tick(env, at(7, 31))["morning"] is True
    assert tick(env, at(7, 40)).get("morning") is None                 # only once a day
    [n] = notes("briefing_morning")
    assert n.title.startswith("Good morning") and "Focus: start the essay" in n.body
    facts = env.app.state.llm.last_messages[1]["content"]
    assert "09:00–10:15 Lecture" in facts                              # the model was given the real schedule
    with SessionLocal() as db:
        conv = db.scalar(select(Conversation).where(Conversation.channel == "assistant"))
        assert conv.title == "Daily assistant"
    assert any("Good morning" in t for t, _ in env.bot.sent)           # sent to Telegram


def test_briefing_skipped_when_too_late_and_plain_text_without_model(env):
    assert "morning" not in tick(env, at(11, 0))                       # app opened 3.5 h late: no stale briefing
    env.app.state.llm.fail = "Ollama isn't running"
    assert tick(env, at(21, 5))["evening"] is True
    [n] = notes("briefing_evening")
    assert n.body.startswith("- ")                                     # plain list instead of the model's text


def test_send_now_endpoint(env):
    r = env.post("/api/assistant/run/evening").json()
    assert r["title"].startswith("Good evening")
    r = env.post("/api/assistant/run/morning").json()                  # repeatable (test button)
    assert r["title"].startswith("Good morning")


# ---------- suggestions ----------

def make_work(env, title="Essay draft", hours=30, kind="assignment"):
    c = env.post("/api/courses", json={"name": "History"}).json()
    return env.post("/api/assignments", json={"course_id": c["id"], "title": title, "kind": kind,
                                              "due_at": (at(10) + timedelta(hours=hours)).isoformat()}).json()


def test_study_suggestion_with_confirm(env):
    make_work(env)
    r = tick(env, at(10))
    assert r["study"] == 1
    [n] = notes("nudge_study")
    assert "Essay draft" in n.title and "Free slot" in n.body
    with SessionLocal() as db:
        pa = db.scalar(select(PendingAction))
        assert pa.tool_name == "create_event" and pa.arguments["title"] == "Study: Essay draft"
    assert tick(env, at(10, 1))["study"] == 0                          # not repeated
    assert any(b and b[0][0]["callback_data"] == f"act:{pa.id}:c" for _, b in env.bot.sent)  # Add / Skip
    assert env.post(f"/api/actions/{pa.id}/confirm").json()["status"] == "executed"
    evs = env.get("/api/schedule", params={"start": "2030-01-15", "end": "2030-01-16"}).json()
    assert any(e["title"] == "Study: Essay draft" for e in evs)


def test_no_suggestion_when_already_planned_or_quiet_or_small(env):
    a = make_work(env)
    make_work(env, title="Reading quiz", kind="quiz")                 # small quiz: not worth a study block
    env.post("/api/events", json={"title": "Work on Essay draft", "start_at": at(14).isoformat(),
                                  "end_at": at(15).isoformat()})
    assert tick(env, at(10))["study"] == 0
    env.delete(f"/api/events/1")
    assert "study" not in tick(env, at(23))                             # quiet hours


def test_daily_limit(env):
    env.put("/api/assistant/settings", json={"max_per_day": 1})
    make_work(env, "A1"), make_work(env, "A2")
    tick(env, at(10)), tick(env, at(10, 1))
    assert len(notes("nudge_study")) == 1


def test_learning_pauses_after_five_skips_and_resume(env):
    for i in range(5):
        make_work(env, f"Work {i}", hours=20 + i)
    for m in range(3):
        tick(env, at(10, m))
    with SessionLocal() as db:
        ids = [p.id for p in db.scalars(select(PendingAction))]
    assert len(ids) == 5
    for i in ids:
        env.post(f"/api/actions/{i}/reject")
    tick(env, at(10, 5))
    assert notes("assistant_info")[0].title.startswith("Pausing study suggestions")
    st = env.get("/api/assistant/settings").json()["status"]
    assert "study" in st["paused"]
    make_work(env, "Later work", hours=25)
    assert tick(env, at(10, 6))["study"] == 0
    st = env.post("/api/assistant/resume/study").json()["status"]
    assert st["paused"] == {}
    assert tick(env, at(10, 7))["study"] == 1


def test_clash_and_canvas_updates(env):
    for t in ("Dentist", "Lab"):
        env.post("/api/events", json={"title": t, "start_at": at(14, day=16).isoformat(),
                                      "end_at": at(15, day=16).isoformat()})
    assert tick(env, at(10))["conflict"] == 1
    assert "Dentist" in notes("nudge_conflict")[0].body and notes("nudge_conflict")[0].title.endswith("tomorrow")
    assert tick(env, at(10, 1))["conflict"] == 0
    with SessionLocal() as db:
        db.add(CanvasSyncRun(kind="full", status="ok", changes={}))
        db.commit()
    tick(env, at(11))                                                    # first look: remembers where it is
    with SessionLocal() as db:
        db.add(CanvasSyncRun(kind="incremental", status="ok", changes={
            "new_assignment_names": ["Case study 2"], "graded": ["Problem Set 1"],
            "deadline_changes": [{"name": "Essay", "from": None, "to": at(17, day=20).isoformat()}]}))
        db.commit()
    assert tick(env, at(11, 1))["canvas"] == 1
    body = notes("nudge_canvas")[0].body
    assert "Case study 2" in body and "Problem Set 1" in body and "Essay → Sun Jan 20 17:00" in body


# ---------- check-ins ----------

def test_checkins_follow_the_frequency(env):
    env.app.state.llm.reply = ["You have 2 free hours now and the essay is due tomorrow: a good time to start."]
    assert "checkin" not in tick(env, at(11, 0))
    assert tick(env, at(12, 0))["checkin"].startswith("You have 2 free hours")
    assert "checkin" not in tick(env, at(12, 5))                       # same slot: once
    env.put("/api/assistant/settings", json={"checkin_hours": 2})     # 11, 13, 15, 17, 19
    assert "checkin" in tick(env, at(13, 2))
    env.app.state.llm.reply = ["NOTHING"]
    assert tick(env, at(15, 0))["checkin"] is None                     # model chose silence
    assert len(notes("checkin")) == 2
    env.put("/api/assistant/settings", json={"checkin_on": False})
    assert "checkin" not in tick(env, at(17, 0))


def test_everything_off(env):
    env.put("/api/assistant/settings", json={"enabled": False})
    make_work(env)
    assert tick(env, at(7, 31)) == {"telegram_sent": 0}


# ---------- delivery ----------

def test_reminder_forwarding_to_telegram(env):
    env.put("/api/assistant/settings", json={"quiet_start": "03:00", "quiet_end": "03:01"})  # not quiet whenever the test runs
    fwd = svc.TelegramForward()
    fwd.deliver(Notification(kind="task_overdue", title="Pay rent is overdue", dedupe_key="x"))
    fwd.deliver(Notification(kind="daily_plan", title="Plan your day", dedupe_key="y"))  # not forwarded
    assert [o.head for o in delivery.OUTBOX.drain()] == ["🔔 <b>Pay rent is overdue</b>"]
    env.put("/api/assistant/settings", json={"telegram": False})
    fwd.deliver(Notification(kind="task_overdue", title="Again", dedupe_key="z"))
    assert delivery.OUTBOX.drain() == []


def test_desktop_feed(env):
    first = env.get("/api/assistant/desktop_feed").json()
    assert first["items"] == []                                         # first poll: nothing old is shown
    tick(env, at(7, 31))
    with SessionLocal() as db:
        db.add(Notification(kind="nudge_study", title="Plan time?", dedupe_key="q1"))
        db.commit()
        got = svc.desktop_feed(db, after_id=first["last_id"], now=at(12))["items"]
        assert [i["title"][:12] for i in got] == ["Good morning", "Plan time?"] and "**" not in got[0]["body"]
        quiet = svc.desktop_feed(db, after_id=first["last_id"], now=at(23))["items"]
        assert [i["title"][:12] for i in quiet] == ["Good morning"]     # quiet hours: briefings only
    env.put("/api/assistant/settings", json={"desktop": False})
    assert env.get("/api/assistant/desktop_feed", params={"after_id": 0}).json()["items"] == []
