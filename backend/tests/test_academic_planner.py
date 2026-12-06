"""Phase 4: priority engine, study plan allocation, approval → calendar, replanning, logging, suggestions."""

import asyncio
from datetime import datetime, timedelta

from sqlalchemy import select

from app.academic import planner as pl
from app.academic import priority as prio
from app.academic import settings as acad
from app.db.models import Event, StudySession, utcnow
from app.db.session import SessionLocal
from app.services.common import user_tz
from tests.academic_helpers import OWNER, actions, ask, said, school, tg  # noqa: F401


def plan(days=7, start_offset=1):
    with SessionLocal() as db:
        tz = user_tz(db)
        start = (utcnow().astimezone(tz) + timedelta(days=start_offset)).date()
        p = asyncio.run(pl.build(db, None, tz, start=start, days=days))
        return p, tz


def test_priorities_explained(school):
    with SessionLocal() as db:
        rows = prio.score_all(db)
        by = {x.assignment.title: x for x in rows}
        assert by["Old homework"].group == "overdue" and by["Midterm"].group == "exam preparation"
        assert by["Valuation Project"].group == "long-term project"
        assert rows[0].assignment.title == "Old homework"               # overdue first by default weights
        assert "due in" in "; ".join(by["Journal entries"].reasons) and "work left" in by["Journal entries"].reasons[2]
        acad.save(db, {"weights": {"deadline": 0, "weight": 100, "effort": 0, "difficulty": 0, "progress": 0,
                                   "course": 0}})
        assert prio.score_all(db)[0].assignment.title == "Midterm"        # weights change the order


def test_plan_respects_time_rules(school):
    with SessionLocal() as db:
        tz = user_tz(db)
        tomorrow = (utcnow().astimezone(tz) + timedelta(days=1)).date()
        busy_s = datetime.combine(tomorrow, datetime.strptime("09:30", "%H:%M").time(), tzinfo=tz)
    school.post("/api/events", json={"title": "Lab", "start_at": busy_s.isoformat(),
                                     "end_at": (busy_s + timedelta(hours=2)).isoformat()})
    p, tz = plan()
    s = acad.AcademicSettings()
    assert p["sessions"]
    by_day: dict = {}
    for x in p["sessions"]:
        assert (x["end"] - x["start"]).total_seconds() / 60 <= s.session_minutes
        assert not (x["start"] < busy_s + timedelta(hours=2) and busy_s < x["end"])   # never over the Lab
        by_day.setdefault(x["start"].astimezone(tz).date(), []).append(x)
    with SessionLocal() as db:
        from app.db.models import Assignment
        for x in p["sessions"]:
            due = db.get(Assignment, x["assignment_id"]).due_at
            if due > utcnow():                                               # overdue work is planned ASAP
                assert x["end"] <= due                                       # finished before the deadline
    for day, rows in by_day.items():
        rows.sort(key=lambda r: r["start"])
        assert sum((r["end"] - r["start"]).seconds for r in rows) / 3600 <= s.max_study_hours_per_day
        for a, b in zip(rows, rows[1:]):
            assert (b["start"] - a["end"]).total_seconds() / 60 >= s.break_minutes or b["start"] >= a["end"]
            assert b["start"] >= a["end"]                                    # no overlaps
        counts: dict = {}
        for r in rows:
            counts[r["assignment_id"]] = counts.get(r["assignment_id"], 0) + 1
        assert max(counts.values()) <= pl.PER_ITEM_PER_DAY
    proj = [x for x in p["sessions"] if "Valuation" in x["title"]]
    assert len({x["start"].date() for x in proj}) >= 2                       # big work spread over days


def test_shortfall_reported(school):
    aid = school.work["Journal entries"]["id"]
    school.patch(f"/api/assignments/{aid}", json={})
    with SessionLocal() as db:
        from app.db.models import Assignment
        db.get(Assignment, aid).estimate_minutes = 60 * 30
        db.commit()
    p, _ = plan(start_offset=0)
    assert any(x["title"] == "Journal entries" and x["hours_short"] > 0 for x in p["shortfalls"])


def test_approve_schedule_replan_remove(school):
    results, _ = ask(school, "plan my week", [[("plan_study", {"days": 7, "start_date": (
        utcnow() + timedelta(days=1)).date().isoformat()})], "Here's the plan."])
    r = results[0]
    assert r["plan_id"] and r["session_count"] > 0 and "Nothing is in the calendar yet" in r["next"]
    with SessionLocal() as db:
        assert db.scalar(select(Event).where(Event.category == "study")) is None
    _, ev = ask(school, "yes add them", [[("schedule_study_plan", {"plan_id": r["plan_id"]})], "Confirm below."])
    [a] = actions(ev)
    assert a["summary"].startswith(f"Add {r['session_count']} study sessions to your proto_1 calendar")
    school.post(f"/api/actions/{a['id']}/confirm")
    with SessionLocal() as db:
        sessions = list(db.scalars(select(StudySession).where(StudySession.status == "scheduled")))
        assert len(sessions) == r["session_count"] and all(x.event_id for x in sessions)
        n_events = len(list(db.scalars(select(Event))))
        first = sessions[0]
        first.start_at, first.end_at = utcnow() - timedelta(hours=3), utcnow() - timedelta(hours=2)
        db.commit()
        sid = sessions[1].id
    results, _ = ask(school, "replan my week", [[("replan_study", {"days": 7})], "ok"])
    assert first.title in results[0]["missed_sessions"]
    _, ev = ask(school, "remove that session", [[("remove_study_session", {"session_id": sid})], "ok"])
    [a] = actions(ev)
    assert a["destructive"]
    school.post(f"/api/actions/{a['id']}/confirm")
    with SessionLocal() as db:
        assert len(list(db.scalars(select(Event)))) == n_events - 1           # only our event removed


def test_log_and_suggest(school):
    _, ev = ask(school, "I studied finance for 2 hours on the problem set",
                [[("log_study_time", {"minutes": 120, "assignment": "problem set 3"})], "ok"])
    school.post(f"/api/actions/{actions(ev)[0]['id']}/confirm")
    results, _ = ask(school, "study time this week?", [[("study_time_report", {"days": 7})], "ok"])
    assert results[0]["hours_by_course"] == {"Corporate Finance": 2.0}
    results, _ = ask(school, "I have three hours today, what should I work on?",
                     [[("what_to_study", {"hours": 3})], "ok"])
    plan_ = results[0]["plan"]
    assert plan_ and sum(x["minutes"] for x in plan_) <= 180 and plan_[0]["why"]
    results, _ = ask(school, "am I ready for my exams?", [[("exam_readiness", {"days": 10})], "ok"])
    assert results[0]["exams"][0]["exam"] == "Midterm" and "caveat" in results[0]


def test_telegram_plan_and_priorities(school, tg):
    out = said(tg, OWNER, "/priorities")
    assert "1. <b>Old homework</b>" in out and "overdue" in out
    out = said(tg, OWNER, "/plan_week")
    assert "Study plan" in out
    assert "Add" in tg.sent(OWNER)[-1]["reply_markup"]["inline_keyboard"][0][0]["text"]
    assert "Study, last 7 days" in said(tg, OWNER, "/study_time")


def test_large_results_fit_what_the_model_receives():
    import json
    from app.ai.academic_tools import BUDGET, fit
    big = {"sessions": [{"title": "x" * 200, "when": "Mon"} for _ in range(100)], "priorities": [1, 2]}
    out = fit(big)
    assert len(json.dumps(out)) <= BUDGET and out["sessions_omitted"] > 0 and "note_on_length" in out
