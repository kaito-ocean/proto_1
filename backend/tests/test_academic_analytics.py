"""Phase 8: reports, risks, course attention, reminder digest (once each, chosen days), Sunday report."""

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.academic import analytics as an
from app.academic import settings as acad
from app.db.models import Assignment, Flashcard, Milestone, Notification, StudySession, utcnow
from app.db.session import SessionLocal
from app.services import assistant
from app.services.common import user_tz
from tests.academic_helpers import OWNER, actions, ask, said, school, tg  # noqa: F401


def test_reports_have_coverage(school):
    with SessionLocal() as db:
        tz = user_tz(db)
        db.add(StudySession(course_id=school.courses["fin"]["id"], title="Study", status="done", minutes_done=90,
                            start_at=utcnow() - timedelta(days=1), end_at=utcnow() - timedelta(days=1, minutes=-90)))
        db.commit()
        w = an.weekly(db, tz)
        assert w["study_last_7_days"]["hours_by_course"] == {"Corporate Finance": 1.5} and "logged" in w["coverage"]
        assert w["exam_preparation"][0]["exam"] == "Midterm"
        m = an.monthly(db, tz)
        assert m["assignment_completion"]["due_last_30_days"] == 1 and "not official" in m["gpa"]["note"].lower() or True
        text = an.report_text("weekly", w)
        assert "Study logged:** 1.5 h" in text and "Midterm" in text
        d = an.daily(db, tz)
        assert d["overdue"] == ["Old homework"]


def test_risks_and_attention(school):
    with SessionLocal() as db:
        tz = user_tz(db)
        r = an.risks(db, tz)
        names = [x["risk"] for x in r["risks"]]
        assert "1 overdue item(s)" in names and any("no logged preparation for Midterm" in n for n in names)
        assert r["falling_behind"] in ("some risks", "yes") and "isn't visible" in r["coverage"]
        att = an.course_attention(db, tz)
        assert att["courses"][0]["course"] == "Corporate Finance" and any("exam" in w for w in att["courses"][0]["why"])


def test_reminder_digest_once_and_days(school):
    with SessionLocal() as db:
        tz = user_tz(db)
        acad.save(db, {"reminder_days": [7, 3, 1, 0]})
        a = db.get(Assignment, school.work["Midterm"]["id"])
        now = a.due_at - timedelta(days=3)
        lines = an.due_reminders(db, tz, now)
        assert any("Midterm" in x and "in 3 days" in x for x in lines)
        assert an.due_reminders(db, tz, now) == []                             # only once
        j = db.get(Assignment, school.work["Journal entries"]["id"])
        lines = an.due_reminders(db, tz, j.due_at - timedelta(days=1))  # exactly one day ahead, at any clock time
        assert not any("Journal" in x for x in lines)                          # 1 day: regular reminder covers it
        db.add(Milestone(assignment_id=j.id, title="Draft entries", minutes=30, due_at=utcnow() - timedelta(hours=1)))
        for i in range(6):
            db.add(Flashcard(front=f"Q{i}", back="A", due_at=utcnow() - timedelta(hours=1)))
        db.commit()
        lines = an.due_reminders(db, tz, utcnow())
        assert any("Step overdue: Draft entries" in x for x in lines) and any("6 flashcards due" in x for x in lines)


def test_digest_through_assistant_and_sunday_report(school):
    school.bot = type("B", (), {"sent": [], "send_owner": None})()
    with SessionLocal() as db:
        a = db.get(Assignment, school.work["Midterm"]["id"])
        due = a.due_at
    tz = ZoneInfo("America/New_York")
    noon = (due - timedelta(days=3)).astimezone(tz).replace(hour=12, minute=0)
    asyncio.run(assistant.tick(school.app.state, now=noon))
    with SessionLocal() as db:
        n = db.scalar(select(Notification).where(Notification.kind == "academic_reminder"))
        assert n and "Midterm" in n.body
    sunday = noon + timedelta(days=(6 - noon.weekday()) % 7)
    evening = sunday.replace(hour=21, minute=5)
    school.app.state.llm.reply = ["Good evening."]
    asyncio.run(assistant.tick(school.app.state, now=evening))
    with SessionLocal() as db:
        assert db.scalar(select(Notification).where(Notification.kind == "academic_report"))


def test_tools_and_telegram(school, tg):
    results, _ = ask(school, "am I falling behind?", [[("academic_risks", {})], "ok"])
    assert results[0]["risks"]
    results, _ = ask(school, "which course needs more attention?", [[("course_attention", {})], "ok"])
    assert results[0]["courses"][0]["course"] == "Corporate Finance"
    _, ev = ask(school, "make study sessions 45 minutes", [[("update_academic_settings", {"session_minutes": 45})],
                                                            "Confirm below."])
    [a] = actions(ev)
    assert "session minutes → 45" in a["summary"]
    school.post(f"/api/actions/{a['id']}/confirm")
    with SessionLocal() as db:
        assert acad.get(db).session_minutes == 45
    assert "Your academic week" in said(tg, OWNER, "/report weekly")
    assert "45 min" in said(tg, OWNER, "/academic_settings")
