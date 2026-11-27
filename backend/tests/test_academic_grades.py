"""Phase 6: weighted grades, required score, what-if, GPA, Canvas import, asking instead of assuming."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.academic import grades as gr
from app.ai.tools import TOOL_PERMISSIONS
from app.db.models import CanvasAssignment, CanvasCourse, Course, GradeCategory, GradeEntry, PastTerm
from app.db.session import SessionLocal
from app.security.rbac import Perm
from tests.academic_helpers import OWNER, actions, ask, said, school, tg  # noqa: F401


def weights(cid, **w):
    with SessionLocal() as db:
        for name, (weight, match) in w.items():
            db.add(GradeCategory(course_id=cid, name=name, weight=weight, match=match, confirmed=True, source="manual"))
        db.commit()


def grade(cid, title, earned, possible, cat=None):
    with SessionLocal() as db:
        c = db.scalar(select(GradeCategory).where(GradeCategory.course_id == cid, GradeCategory.name == cat)) if cat else None
        db.add(GradeEntry(course_id=cid, title=title, points_earned=earned, points_possible=possible,
                          category_id=c.id if c else None))
        db.commit()


def test_spec_example_required_final(school):
    cid = school.courses["fin"]["id"]
    weights(cid, Homework=(30, ["homework", "problem set"]), Midterm=(30, ["midterm"]), Final=(40, ["final"]))
    grade(cid, "Midterm", 85, 100, "Midterm")
    grade(cid, "Homework 1", 92, 100, "Homework")
    with SessionLocal() as db:
        c = db.get(Course, cid)
        g = gr.course_grade(db, c)
        assert g["current_percent"] == 88.5 and g["current_letter"] == "B+" and "30×92.0" in g["formula"] or \
            "30×85.0" in g["formula"]
        r = gr.required_score(db, c, "A", "final")          # A = 93: 93*100 = 30*92 + 30*85 + 40x → x = 99.75
        assert r["needed_percent"] == 99.8 and r["on"] == "Final" and "need about 99.8%" in r["verdict"]
        r = gr.required_score(db, c, 90, "Final")
        assert r["needed_percent"] == 92.2                   # (9000 - 5310)/40
        assert "not reachable" in gr.required_score(db, c, 99, "final")["verdict"]
        assert "already secured" in gr.required_score(db, c, 50, "final")["verdict"]
        w = gr.what_if(db, c, [{"category": "Final", "percent": 75}])
        assert w["projected_percent"] == 83.1 and w["projected_letter"] == "B"   # (2760+2550+3000)/100
        assert "not an official" in w["note"]


def test_drop_lowest_and_unconfirmed_and_uncategorised(school):
    cid = school.courses["fin"]["id"]
    with SessionLocal() as db:
        db.add(GradeCategory(course_id=cid, name="Quizzes", weight=100, drop_lowest=1, source="syllabus",
                             confirmed=False, match=["quiz"]))
        db.commit()
    for t, e in (("Quiz 1", 5), ("Quiz 2", 10), ("Quiz 3", 9)):
        grade(cid, t, e, 10, "Quizzes")
    grade(cid, "Bonus thing", 1, 1)
    with SessionLocal() as db:
        g = gr.course_grade(db, db.get(Course, cid))
    assert g["current_percent"] == 95.0 and "unconfirmed_weights" in g and g["uncategorised"] == ["Bonus thing"]


def test_asks_instead_of_assuming(school):
    cid = school.courses["acc"]["id"]
    grade(cid, "HW1", 8, 10)
    with SessionLocal() as db:
        c = db.get(Course, cid)
        g = gr.course_grade(db, c)
        assert g["method"] == "unknown weights" and g["points_percent"] == 80.0 and "tell me the weights" in g["note"]
        with pytest.raises(gr.NeedInfo, match="how Financial Accounting is weighted"):
            gr.required_score(db, c, "A", "final")
    weights(cid, Homework=(50, ["hw"]), Exam=(50, ["exam"]))
    with SessionLocal() as db:
        gr.recategorise(db, cid)
        r = gr.required_score(db, db.get(Course, cid), "B", "exam")
        assert r["needed_percent"] == 86.0                    # 83*100 = 50*80 + 50x


def test_gpa_credits_past_terms_whatif(school):
    fin, acc = school.courses["fin"]["id"], school.courses["acc"]["id"]
    weights(fin, All=(100, ["midterm", "hw"]))
    grade(fin, "Midterm", 95, 100, "All")
    grade(acc, "hw", 81, 100)
    with SessionLocal() as db:
        g = gr.gpa(db)
        assert g["this_semester"]["projected_gpa"] is None and len(g["left_out"]) == 2   # no credits yet
        db.get(Course, fin).credits, db.get(Course, acc).credits = 3, 4
        db.add(PastTerm(name="Spring 2026", credits=15, gpa=3.5))
        db.commit()
        g = gr.gpa(db)
        assert g["this_semester"]["projected_gpa"] == round((4.0 * 3 + 2.7 * 4) / 7, 2)   # A + B-
        assert g["projected_cumulative_gpa"] == round((3.5 * 15 + (4.0 * 3 + 2.7 * 4)) / 22, 2)
        h = gr.gpa(db, {"accounting": "A"})
        assert h["this_semester"]["projected_gpa"] == 4.0 and "not an official" in h["note"]


def test_canvas_grades_import(school):
    cid = school.courses["acc"]["id"]
    with SessionLocal() as db:
        db.add(CanvasCourse(id=500, name="Financial Accounting", current_score=88.2, current_grade="B+"))
        db.flush()
        db.get(Course, cid).canvas_course_id = 500
        db.add(CanvasAssignment(id=9001, course_id=500, name="Exam 1", points_possible=50, score=45,
                                workflow_state="graded", submitted_at=datetime(2026, 10, 1, tzinfo=timezone.utc)))
        db.add(CanvasAssignment(id=9002, course_id=500, name="HW 2", points_possible=10, workflow_state="unsubmitted"))
        db.add(GradeCategory(course_id=cid, name="Exams", weight=60, match=["exam"], confirmed=True))
        db.commit()
        assert gr.import_canvas(db) == {"grades_imported": 1, "grades_updated": 0}
        assert gr.import_canvas(db) == {"grades_imported": 0, "grades_updated": 1}      # no duplicates
        e = db.scalar(select(GradeEntry).where(GradeEntry.canvas_assignment_id == 9001))
        assert e.source == "canvas" and e.category_id is not None
        g = gr.course_grade(db, db.get(Course, cid))
        assert g["canvas_current_score"]["percent"] == 88.2 and g["current_percent"] == 90.0


def test_tools_permissions_and_telegram(school, tg):
    for name in ("grades_overview", "required_score", "what_if_grade", "gpa_report"):
        assert TOOL_PERMISSIONS[name][0] == Perm.OWNER_READ               # grades are private
    _, ev = ask(school, "finance is homework 30, midterm 30, final 40",
                [[("set_grade_category", {"course": "finance", "name": "Final", "weight": 40, "match": ["final"]})],
                 "Confirm below."])
    [a] = actions(ev)
    assert "Final = 40%" in a["summary"]
    school.post(f"/api/actions/{a['id']}/confirm")
    for name, w, m in (("Homework", 30, ["homework"]), ("Midterm", 30, ["midterm"])):
        weights(school.courses["fin"]["id"], **{name: (w, m)})
    grade(school.courses["fin"]["id"], "Midterm", 85, 100, "Midterm")
    grade(school.courses["fin"]["id"], "Homework 1", 92, 100, "Homework")
    results, _ = ask(school, "what do I need on the final for an A in finance?",
                     [[("required_score", {"course": "finance", "target": "A", "item": "final"})], "ok"])
    assert results[0]["needed_percent"] == 99.8
    results, _ = ask(school, "what do I need in accounting?", [[("required_score", {"course": "accounting",
                                                                                    "target": "A"})], "ok"])
    assert "need_information" in results[0]
    assert "99.8%" in said(tg, OWNER, "/grade_predictor finance A final")
    assert "Corporate Finance" in said(tg, OWNER, "/grades") and "Projection" in said(tg, OWNER, "/gpa")
