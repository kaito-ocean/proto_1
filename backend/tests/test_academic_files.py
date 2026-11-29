"""Opening documents (file and text), editing and deleting lectures from the Mac app, without orphans."""

from pathlib import Path

from sqlalchemy import select

from app.academic import documents as docs
from app.academic import lectures
from app.db.models import AcademicDocument, Lecture
from app.db.session import SessionLocal
from tests.academic_helpers import school  # noqa: F401


def test_open_pdf_and_text_documents(client, school):
    fin = school.courses["fin"]["id"]
    pdf = b"%PDF-1.4\n%fake pdf for the test\n"
    r = client.post(f"/api/academic/documents?course_id={fin}&category=syllabus", content=pdf,
                    headers={"x-filename": "Syllabus.pdf"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["has_file"] is True and d["course_id"] == fin
    f = client.get(f"/api/academic/documents/{d['document_id']}/file")
    assert f.status_code == 200 and f.content == pdf and "inline" in f.headers["content-disposition"]
    with SessionLocal() as db:  # a Canvas syllabus is saved as text
        t = docs.add_text_document(db, "# Grading\n- Final 40%", "Finance syllabus", course_id=fin,
                                   category="syllabus", source="canvas")
        tid = t[0].id if isinstance(t, tuple) else t.id
    txt = client.get(f"/api/academic/documents/{tid}/text").json()
    assert "Final 40%" in txt["text"]
    assert client.get("/api/academic/documents/99999/file").status_code == 404


def test_edit_and_delete_lecture_removes_files(client, school):
    fin = school.courses["fin"]["id"]
    with SessionLocal() as db:
        lec, _ = lectures.add_lecture(db, b"audio-bytes", "Lecture 1.m4a", course_id=fin)
        lid, audio = lec.id, lec.audio_path
        tdoc, _ = docs.add_document(db, b"transcript text", "Lecture 1 transcript.txt", course_id=fin,
                                    category="transcript", source="lecture")
        db.get(Lecture, lid).document_id = tdoc.id
        db.commit()
        tid, tpath = tdoc.id, tdoc.path
    assert Path(audio).is_file()
    listed = client.get(f"/api/academic/lectures?course_id={fin}").json()
    assert listed[0]["lecture_id"] == lid and listed[0]["has_audio"] is True
    assert client.get(f"/api/academic/lectures/{lid}/audio").content == b"audio-bytes"
    r = client.patch(f"/api/academic/lectures/{lid}", json={"title": "Bonds", "summary": "## Notes\n- coupons"})
    assert r.json()["title"] == "Bonds" and r.json()["summary"].startswith("## Notes")
    assert client.patch(f"/api/academic/lectures/{lid}", json={"course_id": 9999}).status_code == 422
    assert client.delete(f"/api/academic/lectures/{lid}").json() == {"deleted": "Bonds"}
    with SessionLocal() as db:
        assert db.get(Lecture, lid) is None and db.get(AcademicDocument, tid) is None
    assert not Path(audio).exists() and not Path(tpath).exists()
    assert client.delete(f"/api/academic/lectures/{lid}").status_code == 404


def test_deleting_a_transcript_keeps_the_lecture_consistent(client, school):
    with SessionLocal() as db:
        lec, _ = lectures.add_lecture(db, b"other-audio", "Lecture 2.m4a")
        tdoc, _ = docs.add_document(db, b"words", "t.txt", category="transcript", source="lecture")
        db.get(Lecture, lec.id).document_id = tdoc.id
        db.commit()
        lid, tid = lec.id, tdoc.id
    client.delete(f"/api/academic/documents/{tid}")
    with SessionLocal() as db:
        assert db.get(Lecture, lid).document_id is None


def test_grade_history_uses_real_entries_only(client, school):
    from datetime import datetime, timezone
    from app.db.models import GradeEntry
    fin = school.courses["fin"]["id"]
    assert client.get("/api/academic/grades/history").json()["courses"] == []  # no data: nothing invented
    with SessionLocal() as db:
        db.add_all([GradeEntry(course_id=fin, title="HW1", points_earned=8, points_possible=10,
                               graded_at=datetime(2026, 9, 1, tzinfo=timezone.utc)),
                    GradeEntry(course_id=fin, title="HW2", points_earned=10, points_possible=10,
                               graded_at=datetime(2026, 9, 8, tzinfo=timezone.utc)),
                    GradeEntry(course_id=fin, title="Planned", points_earned=None, points_possible=10)])
        db.commit()
    h = client.get(f"/api/academic/grades/history?course_id={fin}").json()["courses"][0]
    assert [p["title"] for p in h["points"]] == ["HW1", "HW2"]
    assert [p["percent"] for p in h["points"]] == [80.0, 100.0] and h["points"][1]["running_percent"] == 90.0
    assert h["points"][0]["date_source"] == "submitted/synced"
