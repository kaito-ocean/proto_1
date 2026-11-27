"""Phase 3: assignment analysis, breakdown from real instructions, milestones, progress, workload."""

import asyncio
import json
from datetime import timedelta

from sqlalchemy import select

from app.academic import breakdown as bd
from app.db.models import Assignment, Milestone, utcnow
from app.db.session import SessionLocal
from app.services.common import user_tz
from tests.academic_helpers import OWNER, actions, ask, said, school, tg  # noqa: F401

STEPS = {"steps": [
    {"title": "Read the case and list the 3 required questions", "detail": "From the instructions", "minutes": 30},
    {"title": "Build the DCF model in Excel", "detail": "Part 2", "minutes": 180, "depends_on": [1]},
    {"title": "Write the 2-page memo", "detail": "Part 3", "minutes": 120, "depends_on": [2]},
    {"title": "Check against the rubric and submit", "detail": "", "minutes": 30, "depends_on": [3]}]}


def with_instructions(school):
    aid = school.work["Valuation Project"]["id"]
    school.patch(f"/api/assignments/{aid}", json={"description": "Part 1: answer the 3 questions. Part 2: DCF model. "
                                                                 "Part 3: 2-page memo."})
    return aid


def test_draft_from_instructions_and_save(school):
    aid = with_instructions(school)
    school.app.state.llm.reply = [json.dumps(STEPS)]
    with SessionLocal() as db:
        tz = user_tz(db)
        d = asyncio.run(bd.draft(db, db.get(Assignment, aid), tz))
        assert d["note"].startswith("Steps are based on") and [s["step"] for s in d["steps"]] == [1, 2, 3, 4]
        assert d["total"] == "6 h 0 min"
        prompt = school.app.state.llm.last_messages[1]["content"]
        assert "Part 2: DCF model" in prompt                              # the model saw the real instructions
        rows = bd.save(db, d["draft_id"])
        assert [m.title for m in rows][1] == "Build the DCF model in Excel" and rows[2].depends_on == [1]
        due = db.get(Assignment, aid).due_at
        assert all(m.due_at < due for m in rows) and rows[0].due_at < rows[-1].due_at   # spread before the deadline


def test_bad_model_output_is_retried_then_refused(school):
    aid = with_instructions(school)
    school.app.state.llm.reply = ['{"steps": [{"title": "Do it all", "minutes": 3}]}']
    with SessionLocal() as db:
        try:
            asyncio.run(bd.draft(db, db.get(Assignment, aid), user_tz(db)))
            raise AssertionError
        except Exception as e:
            assert "couldn't be used" in str(e)


def test_template_without_instructions(school):
    with SessionLocal() as db:
        d = asyncio.run(bd.draft(db, db.get(Assignment, school.work["Midterm"]["id"]), user_tz(db)))
    assert "no instructions" in d["note"] and d["steps"][0]["title"].startswith("Collect the exam topics")


def test_progress_workload_and_tools(school):
    aid = with_instructions(school)
    school.app.state.llm.reply = [json.dumps(STEPS)]
    results, _ = ask(school, "break down my valuation project",   # the tool's own model call is the 2nd step
                     [[("break_down_assignment", {"assignment": "valuation project"})], json.dumps(STEPS),
                      "Here are the steps."])
    did = results[0]["draft_id"]
    _, ev = ask(school, "yes save them", [[("save_assignment_steps", {"draft_id": did})], "Confirm below."])
    [a] = actions(ev)
    assert a["summary"].startswith("Save 4 steps for “Valuation Project”")
    school.post(f"/api/actions/{a['id']}/confirm")
    _, ev = ask(school, "I finished the DCF model", [[("update_assignment_progress",
                                                       {"assignment": "valuation", "step": "DCF model"})], "ok"])
    [a] = actions(ev)
    assert "Build the DCF model" in a["summary"]
    r = school.post(f"/api/actions/{a['id']}/confirm").json()
    assert r["status"] == "executed"
    with SessionLocal() as db:
        info = bd.analyze(db, db.get(Assignment, aid), user_tz(db))
        assert info["progress_percent"] == 50 and info["remaining_minutes"] == 180
        w = bd.workload(db, user_tz(db))
        row = next(x for x in w["assignments"] if x["title"] == "Valuation Project")
        assert row["basis"] == "steps" and row["remaining_minutes"] == 180
        m = db.scalar(select(Milestone).where(Milestone.ordinal == 0))
        m.due_at = utcnow() - timedelta(hours=1)
        db.commit()
        assert "Valuation Project" in bd.workload(db, user_tz(db))["behind_schedule"]
    results, _ = ask(school, "how much work do I have left?", [[("remaining_workload", {})], "ok"])
    assert results[0]["total_remaining_hours"] > 0
    _, ev = ask(school, "the project is about 8 hours, difficulty 4",
                [[("set_assignment_estimate", {"assignment": "valuation", "hours": 8, "difficulty": 4})], "ok"])
    assert "8 h of work, difficulty 4/5" in actions(ev)[0]["summary"]


def test_ambiguous_and_unknown(school):
    with SessionLocal() as db:
        try:
            bd.find_assignment(db, "chemistry lab")
            raise AssertionError
        except bd.AssignmentNotFound as e:
            assert "No open assignment" in str(e)


def test_telegram_breakdown_with_buttons(school, tg):
    with_instructions(school)
    school.app.state.llm.reply = [json.dumps(STEPS)]
    out = said(tg, OWNER, "/assignment_breakdown valuation project")
    assert "Build the DCF model" in out and "Total: 6 h 0 min" in out
    sent = tg.sent(OWNER)[-1]
    assert sent["reply_markup"]["inline_keyboard"][0][0]["text"] == "✅ Save steps"
    out = said(tg, OWNER, "/assignment_progress")
    assert "Work left" in out
