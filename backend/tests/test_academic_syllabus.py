"""Phase 2: syllabus facts with sources, dates, verification, AI quotes checked, conflicts, comparisons."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.academic import syllabus_facts as sf
from app.db.models import CanvasCourse, CanvasSyllabus, Course, GradeCategory, SyllabusFact
from app.db.session import SessionLocal
from app.integrations.canvas.html_text import html_to_text
from tests.academic_helpers import OWNER, ask, actions, said, school, tg  # noqa: F401
from tests.fake_canvas import SYLLABUS_HTML

TEXT = html_to_text(SYLLABUS_HTML) + "\n\n## Academic Integrity\nPlagiarism results in a zero for the assignment."


def link_canvas(school, text=TEXT):
    """Make Financial Accounting a Canvas course with a fall term and the sample syllabus."""
    with SessionLocal() as db:
        c = db.get(Course, school.courses["acc"]["id"])
        db.add(CanvasCourse(id=102, name=c.name, start_at=datetime(2026, 8, 25, tzinfo=timezone.utc),
                            end_at=datetime(2026, 12, 20, tzinfo=timezone.utc)))
        db.flush()
        db.add(CanvasSyllabus(course_id=102, source="syllabus_body", html="x", text=text))
        c.canvas_course_id = 102
        db.commit()
        return c.id


def test_parse_dates_with_term():
    start, end = date(2026, 8, 25), date(2026, 12, 20)
    assert sf.parse_date("October 15", start, end, date(2026, 9, 1)) == (date(2026, 10, 15), "medium")
    assert sf.parse_date("Dec 12, 2026", start, end, date(2026, 9, 1)) == (date(2026, 12, 12), "high")
    assert sf.parse_date("12 December", None, None, date(2026, 11, 30))[0] == date(2026, 12, 12)
    assert sf.parse_date("10/15", start, end, date(2026, 9, 1))[0] == date(2026, 10, 15)
    assert sf.parse_date("someday", start, end, date(2026, 9, 1)) == (None, "low")


def test_extraction_after_canvas_sync(school):
    cid = link_canvas(school)
    with SessionLocal() as db:
        assert sf.refresh_from_canvas(db) == {"courses_updated": 1}
        assert sf.refresh_from_canvas(db) == {"courses_updated": 0}        # unchanged text: not redone
        facts = {(f.category, f.label): f for f, _ in sf.facts_for(db, cid)}
        g = facts[("grading", "Exams")]
        assert g.number == 40 and g.confidence == "high" and g.section == "Grading" and not g.verified
        mid = facts[("exam_date", "Midterm Exam")]
        assert mid.date == "2026-10-15" and "October 15" in mid.excerpt
        assert facts[("exam_date", "Final Exam")].date == "2026-12-12"
        assert "10% per day" in facts[("late_policy", None)].value
        assert "Plagiarism" in facts[("integrity", None)].value
        assert any(k[0] == "office_hours" for k in facts) and ("contact", "email") in facts
        cats = {c.name: c.weight for c in db.scalars(select(GradeCategory).where(GradeCategory.course_id == cid))}
        assert cats == {"Exams": 40, "Homework": 25, "Project": 20, "Participation": 15}


def test_verified_facts_survive_reextraction_and_correction(school):
    cid = link_canvas(school)
    with SessionLocal() as db:
        sf.refresh_from_canvas(db)
        f = db.scalar(select(SyllabusFact).where(SyllabusFact.label == "Exams"))
        sf.correct(db, f.id, percent=45)
        c = sf.store(db, db.get(Course, cid), sf.pattern_facts(db, db.get(Course, cid), TEXT, "Canvas syllabus page"),
                     "Canvas syllabus page", "pattern")
        assert db.get(SyllabusFact, f.id).number == 45 and db.get(SyllabusFact, f.id).verified
        exams_cat = db.scalar(select(GradeCategory).where(GradeCategory.course_id == cid, GradeCategory.name == "Exams"))
        assert exams_cat.weight == 45 and exams_cat.confirmed


def test_ai_facts_need_real_quotes(school):
    cid = link_canvas(school)
    school.app.state.llm.reply = [json.dumps([
        {"category": "textbooks", "value": "Kimmel 11th ed.", "quote": "Financial Accounting, 11th edition (Kimmel)"},
        {"category": "attendance", "value": "Attendance is mandatory", "quote": "Attendance is mandatory for all classes"},
    ])]
    with SessionLocal() as db:
        r = asyncio.run(sf.ai_facts(db, db.get(Course, cid), TEXT, "Canvas syllabus page"))
        assert r["facts"] == 1 and r["dropped_unquoted"] == 1               # invented attendance rule dropped
        assert [f.category for f, _ in sf.facts_for(db, cid, "attendance")] == []


def test_conflicts_and_compare(school):
    cid = link_canvas(school)
    with SessionLocal() as db:
        sf.refresh_from_canvas(db)
    school.post("/api/assignments", json={"course_id": cid, "title": "Midterm Exam", "kind": "exam",
                                          "due_at": "2026-10-20T15:00:00Z"})
    with SessionLocal() as db:
        c = sf.conflicts(db)
        assert c and c[0]["syllabus_says"] == "2026-10-15" and c[0]["elsewhere"][0]["date"] == "2026-10-20"
        cmp = sf.compare(db, "grading", "homework")
        assert cmp["percent_by_course"] == {"Financial Accounting": 25.0}
        assert "Corporate Finance" in cmp["courses_without"]


def test_tools_and_telegram(school, tg):
    link_canvas(school)
    with SessionLocal() as db:
        sf.refresh_from_canvas(db)
        fid = db.scalar(select(SyllabusFact.id).where(SyllabusFact.label == "Homework"))
    results, _ = ask(school, "what percentage of my grade is homework across courses?",
                     [[("syllabus_compare", {"category": "grading", "keyword": "homework"})], "ok"])
    assert results[0]["percent_by_course"]["Financial Accounting"] == 25.0
    results, _ = ask(school, "accounting syllabus grading", [[("syllabus_facts", {"course": "accounting",
                                                                                  "category": "grading"})], "ok"])
    assert results[0]["count"] == 4 and "verified=false" in results[0]["rule"]
    _, ev = ask(school, "homework is actually 30%", [[("correct_syllabus_fact", {"fact_id": fid, "percent": 30})],
                                                     "Confirm below."])
    [a] = actions(ev)
    assert "30%" in a["summary"]
    school.post(f"/api/actions/{a['id']}/confirm")
    with SessionLocal() as db:
        assert db.get(SyllabusFact, fid).number == 30
    out = said(tg, OWNER, "/course_policies accounting")
    assert "Late submission policy" in out and "unverified" in out and "Plagiarism" in out
    assert "No disagreements" in said(tg, OWNER, "/syllabus_conflicts")
