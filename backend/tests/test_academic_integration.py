"""Phase 9: the academic modules working together, end to end, through the real API (fake Canvas, fake models)."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.academic import jobs, lectures, llm
from app.config import Config
from app.db.models import Course, Event, GradeCategory, Milestone, StudySession
from app.db.session import SessionLocal
from app.main import create_app
from tests.conftest import TOKEN as API_TOKEN, FakeLLM
from tests.fake_canvas import TOKEN, FakeCanvas, make_pdf
from tests.test_academic_lectures import FakeEngine


@pytest.fixture
def app(tmp_path, monkeypatch):
    fake = FakeCanvas()
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=API_TOKEN, PROTO_1_REMINDERS=False, _env_file=None)
    a = create_app(cfg, canvas_transport=fake.transport())

    async def no_embeddings(texts, model, timeout=120):
        return None
    monkeypatch.setattr(llm, "embed", no_embeddings)
    FakeEngine.calls, FakeEngine.fail_on_window = 0, None
    monkeypatch.setattr(lectures, "make_engine", lambda m, d: FakeEngine())
    with TestClient(a, headers={"Authorization": f"Bearer {API_TOKEN}"}) as c:
        a.state.llm = FakeLLM()
        c.fake = fake
        c.put("/api/settings/general", json={"timezone": "America/New_York"})
        c.put("/api/canvas/credentials", json={"base_url": "school.instructure.com", "token": TOKEN})
        assert c.post("/api/canvas/sync").json()["status"] in ("ok", "partial")
        yield c


def course_id(name):
    with SessionLocal() as db:
        return db.scalar(select(Course.id).where(Course.name == name))


def test_canvas_to_syllabus_to_grades(app):
    acc = course_id("Financial Accounting")
    with SessionLocal() as db:
        cats = {c.name: c.weight for c in db.scalars(select(GradeCategory).where(GradeCategory.course_id == acc))}
    assert cats == {"Exams": 40, "Homework": 25, "Project": 20, "Participation": 15}   # from the syllabus
    r = app.post("/api/academic/grades/required", json={"course_id": acc, "target": "B", "item": "Exams",
                                                        "assume_others": 90}).json()
    assert r["on"] == "Exams" and "Weights from the syllabus are unconfirmed" in r["assumptions"]
    docs = app.get("/api/academic/documents", params={"course_id": acc}).json()
    assert docs[0]["category"] == "syllabus" and docs[0]["source"] == "canvas"   # syllabus is searchable too


def test_deadlines_and_steps_drive_the_plan_and_calendar_only_after_approval(app):
    fin = course_id("Corporate Finance")
    with SessionLocal() as db:
        from app.db.models import Assignment
        ps3 = db.scalar(select(Assignment).where(Assignment.title == "Problem Set 3"))
        db.add(Milestone(assignment_id=ps3.id, ordinal=0, title="Questions 1-5", minutes=50))
        db.add(Milestone(assignment_id=ps3.id, ordinal=1, title="Questions 6-10", minutes=50))
        db.commit()
    p = app.post("/api/academic/plan", json={"days": 7}).json()
    titles = [s["title"] for s in p["sessions"]]
    assert any("Problem Set 3 — Questions 1-5" in t for t in titles)              # steps shape sessions
    with SessionLocal() as db:
        assert db.scalar(select(Event).where(Event.category == "study")) is None    # nothing in the calendar yet
    r = app.post(f"/api/academic/plan/{p['plan_id']}/schedule", json={}).json()
    assert len(r["added_to_calendar"]) + len(r["skipped_past"]) == len(p["sessions"])
    with SessionLocal() as db:
        assert len(list(db.scalars(select(Event).where(Event.category == "study")))) == len(r["added_to_calendar"])


def test_documents_lectures_flashcards_and_analytics(app):
    fin = course_id("Corporate Finance")
    up = app.post("/api/academic/documents", params={"course_id": fin, "category": "slides"},
                  content=make_pdf(["Capital budgeting", "NPV is the sum of discounted cash flows."]),
                  headers={"X-Filename": "Week%205.pdf"}).json()
    assert up["created"] and up["title"] == "Week 5"
    lec = app.post("/api/academic/lectures", params={"course_id": fin, "title": "Lecture 5"}, content=b"audio",
                   headers={"X-Filename": "l5.m4a"}).json()
    app.app.state.llm.reply = ["## Overview\nBonds and the final."]
    asyncio.run(jobs.run_all(app.app.state))
    lectures_ = app.get("/api/academic/lectures").json()
    assert lectures_[0]["status"] == "done" and "Bonds" in lectures_[0]["summary"]
    from app.academic import study
    app.app.state.llm.reply = [json.dumps({"cards": [{"kind": "qa", "front": "What does the final cover?",
                                                      "back": "Chapters five to eight", "source": "S1"}]})]
    with SessionLocal() as db:
        r = asyncio.run(study.generate_cards(db, query="final exam chapters", course_id=fin))
    assert r["created"] == 1 and r["cards"][0]["source"].startswith("Lecture: Lecture 5")   # lecture → flashcards
    due = app.get("/api/academic/flashcards/due").json()
    cid = due["cards"][0]["card_id"]
    assert app.post(f"/api/academic/flashcards/{cid}/review", json={"grade": 4}).json()["next_review_in_days"] == 1
    with SessionLocal() as db:
        from app.academic import planner
        planner.log_study(db, minutes=60, course_id=fin)
    w = app.get("/api/academic/report/weekly").json()
    assert w["report"]["study_last_7_days"]["hours_by_course"] == {"Corporate Finance": 1.0}   # sessions → analytics
    ov = app.get("/api/academic/overview").json()
    assert ov["status"]["active_courses"] and "risks" in ov and ov["flashcards"]["cards"] == 1


def test_settings_api(app):
    s = app.put("/api/academic/settings", json={"session_minutes": 40, "weights": {"deadline": 50}}).json()
    assert s["session_minutes"] == 40 and s["weights"]["deadline"] == 50 and s["weights"]["weight"] == 20
    assert app.put("/api/academic/settings", json={"nope": 1}).status_code == 422
    assert app.put("/api/academic/settings", json={"reminder_days": [99]}).status_code == 422
