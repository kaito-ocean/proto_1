"""Phase 1: central manager views, course lookup and context, tools, Telegram commands, permissions."""

from app.academic import context as actx
from app.academic import manager
from app.academic.settings import AcademicSettings
from app.ai.tools import TOOL_PERMISSIONS, TOOLS
from app.db.session import SessionLocal
from app.security import rbac
from app.security.rbac import Category, Perm
from app.services.common import user_tz
from tests.academic_helpers import GUEST, OWNER, ask, said, school, tg  # noqa: F401


def test_find_course_and_bundle(school):
    with SessionLocal() as db:
        assert actx.find_course(db, "finance").name == "Corporate Finance"
        assert actx.find_course(db, "accounting").name == "Financial Accounting"
        try:
            actx.find_course(db, "biology")
            raise AssertionError
        except actx.CourseNotFound as e:
            assert "Corporate Finance" in str(e)
        b = actx.course_bundle(db, actx.find_course(db, "finance"), user_tz(db))
    assert [u["title"] for u in b["upcoming"]] == ["Problem Set 3", "Midterm", "Valuation Project"]
    assert b["next_exam"]["title"] == "Midterm" and b["class_times"] == ["Mon 09:00–10:15"]


def test_status_and_views(school):
    with SessionLocal() as db:
        tz = user_tz(db)
        s = manager.status(db, tz)
        assert s["due_next_7_days"] == 3 and [o["title"] for o in s["overdue"]] == ["Old homework"]
        assert s["exams_next_3_weeks"][0]["title"] == "Midterm"
        w = manager.week_view(db, tz)
        assert w["count"] == 3
        assert manager.cached("k", lambda: 1) == 1 and manager.cached("k", lambda: 2) == 1  # cache


def test_tools(school):
    results, _ = ask(school, "how am I doing academically?", [[("academic_overview", {"view": "status"})], "ok"])
    assert results[0]["due_next_7_days"] == 3
    results, _ = ask(school, "tell me about my finance course", [[("academic_course", {"course": "finance"})], "ok"])
    assert results[0]["name"] == "Corporate Finance"
    results, _ = ask(school, "biology course?", [[("academic_course", {"course": "biology"})], "ok"])
    assert "No course matches" in results[0]["error"]
    for name in ("academic_overview", "academic_course"):
        assert TOOL_PERMISSIONS[name] == (Perm.AUTHORIZED_READ, Category.ACADEMICS)


def test_telegram_commands_and_permissions(school, tg):
    out = said(tg, OWNER, "/academic")
    assert "Academic status" in out and "Midterm" in out and "Old homework" in out
    assert "Problem Set 3" in said(tg, OWNER, "/academic_week")
    assert "Prof. Smith" in said(tg, OWNER, "/course_details finance")
    assert "/academic_today" in said(tg, OWNER, "/help")
    with SessionLocal() as db:
        u = rbac.register(db, GUEST, username="friend", first_message="hi")
        rbac.approve(db, u.id, [Category.GENERAL_AI])
    assert "don't have access" in said(tg, GUEST, "/academic")
    with SessionLocal() as db:
        rbac.set_categories(db, u.id, [Category.GENERAL_AI, Category.ACADEMICS])
    assert "Academic status" in said(tg, GUEST, "/academic")
    assert "only the owner" in said(tg, GUEST, "/academic_sync")


def test_after_sync_hooks_isolate_failures(school):
    calls = []

    def good(db):
        calls.append("good")
        return "ok"

    def bad(db):
        raise RuntimeError("boom")
    manager.AFTER_SYNC[:0] = [bad, good]
    try:
        with SessionLocal() as db:
            out = manager.after_canvas_sync(db)
        assert out["bad"] == "failed" and out["good"] == "ok" and calls == ["good"]
    finally:
        manager.AFTER_SYNC.remove(bad)
        manager.AFTER_SYNC.remove(good)


def test_settings_validation():
    s = AcademicSettings(reminder_days=[1, 7, 3, 7])
    assert s.reminder_days == [7, 3, 1]
    assert s.grading_scale[0]["letter"] == "A" and s.grading_scale[-1]["min"] == 0
