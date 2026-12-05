"""Dashboard insights: rule-based from your data, AI ones validated and cached, never academic."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import AgentJournal, Setting, Task
from app.db.session import SessionLocal
from app.services import insights

UTC = timezone.utc


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC", "week_start": "monday"})
    return client


def _llm(c):
    return c.app.state.llm


def test_rules_explain_overdue_tasks_and_skip_course_tasks(c):
    c.post("/api/tasks", json={"title": "Pay rent", "due_at": (datetime.now(UTC) - timedelta(days=2)).isoformat()})
    course = c.post("/api/courses", json={"name": "Chemistry"}).json()
    with SessionLocal() as db:
        db.add(Task(title="Lab report", course_id=course["id"], due_at=datetime.now(UTC) - timedelta(days=5)))
        db.commit()
        f = insights.facts(db)
    assert f["tasks"]["overdue"] == 1 and f["tasks"]["oldest_overdue"]["title"] == "Pay rent"
    assert "Chemistry" not in json.dumps(f) and "Lab report" not in json.dumps(f)
    d = c.get("/api/dashboard").json()["insights"]
    assert d["source"] == "rules"
    first = d["items"][0]
    assert first["kind"] == "attention" and "1 overdue task" in first["text"] and "Pay rent" in first["why"]


def test_no_data_means_no_made_up_insights(c):
    d = c.get("/api/dashboard").json()["insights"]
    assert d["source"] == "rules" and d["items"] == []


def test_ai_insights_are_validated_and_cached(c):
    c.post("/api/tasks", json={"title": "Pay rent", "due_at": (datetime.now(UTC) - timedelta(days=2)).isoformat()})
    _llm(c).script = [json.dumps({"insights": [
        {"text": "Pay rent is two days late; do it first.", "why": "1 overdue task, due 2 days ago.", "kind": "attention"},
        {"text": "Review your exam notes tonight.", "why": "You have an exam.", "kind": "suggestion"},   # academic: dropped
        {"text": "No why here.", "why": "", "kind": "positive"},                                          # no why: dropped
        {"text": "Weird kind.", "why": "x", "kind": "celebration"},                                       # bad kind: dropped
        {"text": "Little focus tracked.", "why": "tracked_days_this_week: 1", "kind": "attention"},        # raw key: dropped
    ]})]
    r = c.post("/api/dashboard/insights/refresh").json()
    assert r["source"] == "ai" and r["slot"] == "manual"
    assert [i["text"] for i in r["items"]] == ["Pay rent is two days late; do it first."]
    sent = _llm(c).last_messages[-1]["content"]
    assert "Pay rent" in sent                                           # the facts went to the local model
    d = c.get("/api/dashboard").json()["insights"]                      # cached: no new AI call
    assert d["source"] == "ai" and len(d["items"]) == 1 and _llm(c).calls == 1


def test_ai_off_falls_back_to_rules_with_a_note(c):
    c.post("/api/tasks", json={"title": "Pay rent", "due_at": (datetime.now(UTC) - timedelta(days=2)).isoformat()})
    _llm(c).fail = "Ollama isn't running"
    r = c.post("/api/dashboard/insights/refresh").json()
    assert r["source"] == "rules" and r["note"] and "isn't available" in r["note"] and r["items"]
    _llm(c).fail = None
    _llm(c).script = ["no json at all"]
    r = c.post("/api/dashboard/insights/refresh").json()
    assert r["source"] == "rules" and r["note"]


def test_due_slot_morning_then_evening(c, monkeypatch):
    def at(hour):
        monkeypatch.setattr(insights, "utcnow", lambda: datetime.now(UTC).replace(hour=hour, minute=5))
    with SessionLocal() as db:
        at(4)
        assert insights.due_slot(db) is None                  # too early
        at(8)
        assert insights.due_slot(db) == "morning"
        insights._save(db, insights.InsightSet(source="ai", generated_at=insights.utcnow(), slot="morning",
                                               items=[insights.Insight(text="a", why="b", kind="positive")]),
                       insights.utcnow() - timedelta(hours=1))
        assert insights.due_slot(db) is None                  # morning done
        at(18)
        assert insights.due_slot(db) == "evening"
        insights._save(db, None, insights.utcnow())           # a failed attempt just now
        assert insights.due_slot(db) is None                  # wait before retrying


def test_agent_activity_skips_academic_entries(c):
    c.post("/api/courses", json={"name": "Chemistry"})
    now = datetime.now(UTC)
    with SessionLocal() as db:
        for i, (action, cat) in enumerate([("Researched laptop prices", "research"),
                                           ("Summarised Chemistry readings", "notes"),
                                           ("Planned the homework schedule", "planning"),
                                           ("Organised Downloads folder", "files"),
                                           ("Researched laptop prices", "research"),       # repeat: shown once
                                           ("Agent settings changed (by you)", "system")]):  # your change, not the Agent's
            db.add(AgentJournal(at=now - timedelta(minutes=i), category=cat, action=action, status="completed"))
        db.commit()
    acts = c.get("/api/dashboard").json()["agent_activity"]
    assert [a["action"] for a in acts] == ["Researched laptop prices", "Organised Downloads folder"]


def test_insights_show_live_cards_and_charts_never_academic(c):
    """Each insight may show OpenUI built from live data; the AI only picks what (unknown picks are dropped)."""
    past = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    rent = c.post("/api/tasks", json={"title": "Pay rent", "due_at": past}).json()
    course = c.post("/api/courses", json={"name": "Chemistry"}).json()
    with SessionLocal() as db:
        db.add(Task(title="Lab report", course_id=course["id"], due_at=datetime.now(UTC) - timedelta(days=5)))
        db.commit()
    first = c.get("/api/dashboard").json()["insights"]["items"][0]
    assert first["show"] == "overdue_tasks"
    cards = first["ui"]["children"]
    assert [n["type"] for n in cards] == ["TaskCard"] and cards[0]["props"]["task"]["id"] == rent["id"]
    assert "Lab report" not in json.dumps(first)
    with SessionLocal() as db:
        for key in ("tasks_week", "tomorrow"):
            s = insights.InsightSet(source="ai", items=[insights.Insight(text="x", why="y", kind="positive", show=key)])
            ui = insights.with_ui(db, s).items[0].ui
            assert ui is not None, key
        for key in ("completion_times", "focus_week"):  # no data yet: nothing drawn (never zeros)
            assert insights.with_ui(db, insights.InsightSet(source="ai", items=[insights.Insight(
                text="x", why="y", kind="positive", show=key)])).items[0].ui is None
    got = insights.validate({"insights": [{"text": "a", "why": "b", "kind": "attention", "show": "overdue_tasks"},
                                          {"text": "c", "why": "d", "kind": "positive", "show": "rm -rf"}]})
    assert [i.show for i in got] == ["overdue_tasks", None]
