"""Canvas LMS integration against a fake Canvas: auth, courses, syllabus, assignments, calendar, pagination,
sync (full, incremental, deadline changes, archival), persistence, failures. No real Canvas is contacted."""

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from app.config import Config
from app.db.models import CanvasAssignment, CanvasCalendarEvent, CanvasCourse, CanvasSyllabus, CanvasSyncRun
from app.db.session import SessionLocal
from app.integrations.canvas import syllabus as syl
from app.integrations.canvas.academic import Academic, submission_status
from app.integrations.canvas.auth import CanvasConfigError, TokenAuth, clean_token, normalize_base_url
from app.integrations.canvas.client import CanvasClient, CanvasError, next_link
from app.integrations.canvas.html_text import html_to_text
from app.main import create_app
from tests.conftest import TOKEN as API_TOKEN, FakeLLM
from tests.fake_canvas import BASE, TOKEN, FakeCanvas

UTC = timezone.utc


@pytest.fixture
def canvas(tmp_path):
    fake = FakeCanvas()
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=API_TOKEN, PROTO_1_REMINDERS=False, _env_file=None)
    app = create_app(cfg, canvas_transport=fake.transport())
    with TestClient(app, headers={"Authorization": f"Bearer {API_TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        fake.api = c
        yield fake


def connect(fake, sync=True):
    r = fake.api.put("/api/canvas/credentials", json={"base_url": "school.instructure.com", "token": TOKEN})
    assert r.status_code == 200, r.text
    if sync:
        r = fake.api.post("/api/canvas/sync")
        assert r.status_code == 200 and r.json()["status"] in ("ok", "partial"), r.text
        return r.json()
    return r.json()


def ac(now=None) -> Academic:
    db = SessionLocal()
    return Academic(db, ZoneInfo("America/New_York"), now=now)


# ---------- Phase 2: authentication ----------

def test_base_url_rules():
    assert normalize_base_url("school.instructure.com/") == "https://school.instructure.com"
    assert normalize_base_url("https://canvas.uni.edu/api/v1") == "https://canvas.uni.edu"
    for bad in ("http://school.instructure.com", "https://school.instructure.com/courses/5", "https://localhost",
                "https://192.168.1.4", "", "https://user:pw@school.edu"):
        with pytest.raises(CanvasConfigError):
            normalize_base_url(bad)
    assert clean_token("Bearer " + TOKEN).get_secret_value() == TOKEN
    with pytest.raises(CanvasConfigError):
        clean_token("short")
    assert "aaaa" not in repr(TokenAuth(SecretStr(TOKEN)))


def test_connect_validates_and_never_returns_token(canvas):
    out = connect(canvas, sync=False)
    assert out["configured"] and out["user_name"] == "Test Student" and out["base_url"] == BASE
    assert TOKEN not in str(out) and TOKEN not in canvas.api.get("/api/canvas/status").text
    # every request carried the Bearer header (checked by the fake) over https to the school host only
    assert all(p.startswith("/api/v1/") for p in canvas.paths())


def test_invalid_token_is_rejected_with_clear_message(canvas):
    r = canvas.api.put("/api/canvas/credentials", json={"base_url": BASE, "token": "7~" + "b" * 64})
    assert r.status_code == 400 and "rejected the access token" in r.json()["detail"]
    assert canvas.api.get("/api/canvas/status").json()["configured"] is False
    r = canvas.api.put("/api/canvas/credentials", json={"base_url": "http://school.instructure.com", "token": TOKEN})
    assert r.status_code == 422 and "https" in r.json()["detail"]


def test_revoked_token_during_sync_keeps_data_and_reports(canvas):
    connect(canvas)
    canvas.token = "revoked"
    r = canvas.api.post("/api/canvas/sync").json()
    assert r["status"] == "error" and "token" in r["error"]
    st = canvas.api.get("/api/canvas/status?live=true").json()
    assert st["connected"] is False and st["error_kind"] == "auth"
    assert st["counts"]["courses"] == 3  # nothing was wiped


def test_env_credentials(tmp_path):
    fake = FakeCanvas()
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=API_TOKEN, PROTO_1_REMINDERS=False, _env_file=None,
                 CANVAS_BASE_URL=BASE, CANVAS_API_TOKEN=TOKEN)
    app = create_app(cfg, canvas_transport=fake.transport())
    with TestClient(app, headers={"Authorization": f"Bearer {API_TOKEN}"}) as c:
        assert c.get("/api/canvas/status").json()["configured"] is True


# ---------- client: pagination, rate limits, failures ----------

def test_next_link_parsing():
    h = '<https://x.edu/api/v1/courses?page=1>; rel="current", <https://x.edu/api/v1/courses?page=2>; rel="next"'
    assert next_link(h).endswith("page=2") and next_link('<a>; rel="last"') is None


def run(coro):
    return asyncio.run(coro)


def test_pagination_fetches_every_page():
    fake = FakeCanvas()
    client = CanvasClient(BASE, TokenAuth(SecretStr(TOKEN)), transport=fake.transport(), backoff=0)
    items = run(client.assignments(101))
    assert len(items) == 126 and len({a["id"] for a in items}) == 126
    assert sum(1 for p in fake.paths() if p.endswith("/courses/101/assignments")) == 2


def test_pagination_refuses_other_hosts_and_runaway_lists():
    def handler(request):
        return httpx.Response(200, json=[{"id": 1}], headers={"Link": '<https://evil.example/api/v1/x>; rel="next"'})
    client = CanvasClient(BASE, TokenAuth(SecretStr(TOKEN)), transport=httpx.MockTransport(handler), backoff=0)
    with pytest.raises(CanvasError, match="another site"):
        run(client.get_all("courses"))

    def loop(request):
        return httpx.Response(200, json=[{"id": 1}], headers={"Link": f'<{BASE}/api/v1/courses?page=2>; rel="next"'})
    client = CanvasClient(BASE, TokenAuth(SecretStr(TOKEN)), transport=httpx.MockTransport(loop), backoff=0, max_pages=3)
    with pytest.raises(CanvasError, match="incomplete"):
        run(client.get_all("courses"))


def test_rate_limit_and_server_errors_are_retried():
    fake = FakeCanvas()
    fake.rate_limit_next = 2
    client = CanvasClient(BASE, TokenAuth(SecretStr(TOKEN)), transport=fake.transport(), backoff=0)
    assert run(client.me())["name"] == "Test Student"
    fake.down = True
    with pytest.raises(CanvasError) as e:
        run(client.me())
    assert e.value.kind == "server"
    fake.down, fake.rate_limit_next = False, 99
    with pytest.raises(CanvasError) as e:
        run(client.me())
    assert e.value.kind == "rate_limited"


def test_network_failure_is_readable():
    def boom(request):
        raise httpx.ConnectError("no route")
    client = CanvasClient(BASE, TokenAuth(SecretStr(TOKEN)), transport=httpx.MockTransport(boom), backoff=0,
                          max_retries=1)
    with pytest.raises(CanvasError) as e:
        run(client.me())
    assert e.value.kind == "network" and "internet" in str(e.value)


def test_client_is_read_only():
    public = {n for n in dir(CanvasClient) if not n.startswith("_")}
    assert not public & {"post", "put", "patch", "delete", "submit"}


# ---------- Phase 3: data ----------

def test_courses_and_details(canvas):
    connect(canvas)
    courses = canvas.api.get("/api/canvas/courses").json()
    assert [c["name"] for c in courses["courses"]] == ["Corporate Finance", "Financial Accounting", "Marketing Basics"]
    fin = canvas.api.get("/api/canvas/courses/101").json()
    assert fin["course"]["instructors"] == ["Prof. Ada Smith"] and fin["course"]["current_grade"]["grade"] == "A-"
    assert fin["course"]["url"] == f"{BASE}/courses/101" and fin["course"]["description"].startswith("Valuation")
    a = ac()
    assert a.find_course("finance").id == 101 and a.find_course("ACCT 201").id == 102
    assert a.find_course("accounting").id == 102


def test_submission_statuses(canvas):
    connect(canvas)
    with SessionLocal() as db:
        s = {a.id: submission_status(a) for a in db.scalars(select(CanvasAssignment))}
    assert s[1] == "unsubmitted" and s[2] == "overdue" and s[3] == "graded"
    assert s[4] == "not_submitted_online"           # on paper: never "overdue"
    assert s[5] == "no_due_date"                    # no due date: never "overdue"
    assert s[20] == "submitted"


def test_upcoming_overdue_and_details(canvas):
    connect(canvas)
    a = ac()
    up = a.get_upcoming_assignments(7)
    names = [x["name"] for x in up["assignments"]]
    assert names == ["Journal entries", "Problem Set 3", "Midterm Exam"]  # submitted case study left out
    assert up["per_course"] == {"Corporate Finance": 2, "Financial Accounting": 1}
    assert up["undated_open_assignments"] == 1
    assert [x["name"] for x in a.get_overdue_assignments()["assignments"]] == ["Week 1 warm-up", "Problem Set 2"]
    d = a.get_assignment_details(1, 101)["assignment"]
    assert d["description"] == "Chapter 5, problems 1-10." and d["days_left"] == pytest.approx(2, abs=0.1)
    assert a.get_assignment_submission_status(3, 101)["score"] == 18
    hidden = Academic(a.db, a.tz, include_grades=False)
    assert "score" not in hidden.get_assignment_submission_status(3, 101)
    assert "current_grade" not in hidden.get_course_details(101)["course"]


def test_syllabus_from_body_and_file(canvas):
    connect(canvas)
    a = ac()
    s = a.get_course_syllabus("accounting", topic="grading")
    dist = {r["component"]: r["percent"] for r in s["grading"]["distribution"]}
    assert dist == {"Exams": 40, "Homework": 25, "Project": 20, "Participation": 15}
    late = a.get_course_syllabus(102, topic="late_policy")["late_policy"]
    assert late["found"] and "10% per day" in late["excerpts"][0]
    att = a.get_course_syllabus(102, topic="attendance")["attendance"]
    assert att == {"found": False, "label": "Attendance"}  # not in the syllabus → not invented
    exams = a.get_course_syllabus(102, topic="exams")["exams"]
    assert any("October 15" in m["line"] for m in exams["dated_mentions"])
    assert "lee@school.edu" in a.get_course_syllabus(102, topic="contact")["contact"]["emails"]
    # course 101: empty syllabus; 103: only a PDF link → known file, text unreadable, honestly reported
    assert "no syllabus" in a.get_course_syllabus(101)["availability"]
    mk = a.get_course_syllabus(103, topic="grading")
    assert "from file MKT100 Syllabus.pdf" in mk["availability"]  # PDF syllabus read
    assert {r["component"]: r["percent"] for r in mk["grading"]["distribution"]} == {
        "Exams": 50, "Campaign project": 30, "Quizzes": 20}
    with SessionLocal() as db:
        row = db.get(CanvasSyllabus, 102)
        assert row.html == canvas.syllabus[102]  # original kept for verification


def test_calendar_exams_and_class_meetings(canvas):
    connect(canvas)
    a = ac()
    week = a.get_upcoming_academic_events(7)
    titles = [i["title"] for i in week["items"]]
    assert "Midterm review session" in titles and "Due: Problem Set 3" in titles and "FIN 301 Lecture" in titles
    exams = a.get_exam_schedule()
    assert [e["title"] for e in exams["exams"]][:2] == ["Midterm Exam", "Final Exam"]
    assert exams["also_mentioned_in_syllabuses"]
    sched = a.get_academic_schedule()
    assert sched["count"] == 1 and "limitation" not in sched
    # calendar requests stay within Canvas's 10-context limit (checked by the fake)


def test_times_are_local_not_utc(canvas):
    connect(canvas)
    a = ac(now=datetime(2026, 12, 1, 12, tzinfo=UTC))
    row = CanvasAssignment(id=9, course_id=101, name="x", due_at=datetime(2026, 12, 2, 4, 59, tzinfo=UTC),
                           submission_types=["online_upload"], workflow_state="unsubmitted")
    row.course = a.db.get(CanvasCourse, 101)
    assert a.assignment_row(row)["due"] == "Tue Dec 1, 23:59"  # 04:59 UTC = 23:59 in New York


def test_no_class_times_is_reported_not_invented(canvas):
    canvas.events = [e for e in canvas.events if e["id"] != 7003]
    connect(canvas)
    assert "won't guess a timetable" in ac().get_academic_schedule()["limitation"]


# ---------- Phase 4/5: persistence and sync ----------

def test_sync_is_idempotent_and_tracks_deadline_changes(canvas):
    first = connect(canvas)
    assert first["kind"] == "full" and first["courses"] == 3 and first["assignments"] == 128
    with SessionLocal() as db:
        n = db.scalar(select(func.count()).select_from(CanvasAssignment))
    new_due = canvas.now + timedelta(days=4)
    canvas.assignments[101][120]["due_at"] = new_due.strftime("%Y-%m-%dT%H:%M:%SZ")  # Problem Set 3 moved
    second = canvas.api.post("/api/canvas/sync").json()
    assert second["kind"] == "incremental" and second["syllabuses"] == 0  # syllabus not re-read yet
    assert [c["name"] for c in second["deadline_changes"]] == ["Problem Set 3"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(CanvasAssignment)) == n  # no duplicates
        ps3 = db.get(CanvasAssignment, 1)
        assert ps3.previous_due_at is not None and ps3.due_changed_at is not None
    assert "deadline_changed" in ac().get_assignment_details(1)["assignment"]
    third = canvas.api.post("/api/canvas/sync?syllabus=true").json()
    assert third["syllabuses"] == 3


def test_removed_items_and_dropped_courses_are_archived(canvas):
    connect(canvas)
    canvas.assignments[102] = canvas.assignments[102][:1]
    canvas.courses = canvas.courses[:2]
    canvas.api.post("/api/canvas/sync")
    with SessionLocal() as db:
        assert db.get(CanvasAssignment, 21).removed is True
        assert db.get(CanvasCourse, 103).active is False  # kept, archived
    assert [c["name"] for c in ac().get_all_courses()["courses"]] == ["Corporate Finance", "Financial Accounting"]
    assert len(ac().get_all_courses(include_archived=True)["courses"]) == 3


def test_one_failing_course_makes_sync_partial(canvas):
    canvas.fail_assignments_for = {103}
    r = connect(canvas)
    assert r["status"] == "partial" and "Marketing Basics" in r["error"]
    assert canvas.api.get("/api/canvas/status").json()["counts"]["assignments"] == 128


def test_background_sync_respects_interval(canvas):
    connect(canvas)
    state = canvas.api.app.state.canvas
    before = len(canvas.calls)
    asyncio.run(state.sync.ensure_fresh())
    assert len(canvas.calls) == before  # fresh: nothing fetched
    state.save_settings(sync_minutes=5)
    with SessionLocal() as db:
        last = db.scalar(select(CanvasSyncRun).order_by(CanvasSyncRun.id.desc()))
        last.finished_at = last.finished_at - timedelta(minutes=10)
        db.commit()
    asyncio.run(state.sync.ensure_fresh())
    assert len(canvas.calls) > before


def test_switching_canvas_site_clears_old_copy(canvas):
    connect(canvas)
    st = canvas.api.app.state.canvas
    st.save_settings(base_url="https://old.instructure.com")
    connect(canvas, sync=False)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(CanvasCourse)) == 0


def test_history_and_disconnect(canvas):
    connect(canvas)
    hist = canvas.api.get("/api/canvas/sync/history").json()
    assert hist[0]["status"] == "ok" and hist[0]["requests"] > 0
    assert canvas.api.delete("/api/canvas/credentials").json()["configured"] is False
    assert canvas.api.post("/api/canvas/sync").status_code == 400
    assert canvas.api.get("/api/canvas/courses").json()["count"] == 3  # local copy still readable


def test_html_to_text_and_syllabus_parser():
    t = html_to_text("<h2>Grading</h2><ul><li>Exams 50%</li><li>Labs 50%</li></ul><script>x()</script>")
    assert t.startswith("## Grading") and "- Exams 50%" in t and "x()" not in t
    ex = syl.extract(t)
    assert [r["percent"] for r in ex["grading"]["distribution"]] == [50, 50]
    assert ex["attendance"]["found"] is False


# ---------- Phase 6: the assistant (Ollama replaced by a scripted fake) ----------

import json as _json

from app.ai.tools import TOOL_PERMISSIONS, TOOLS
from app.channels import guest_chat
from app.security import rbac
from app.security.rbac import Category, Perm
from app.services.llm.base import ModelOptions

OPTS = ModelOptions(model="m", base_url="http://x")
CANVAS_TOOLS = {"canvas_courses", "canvas_assignments", "canvas_calendar", "canvas_syllabus", "academic_workload"}


def ask(api, text, script):
    llm = api.app.state.llm
    llm.script = list(script)
    conv = api.post("/api/conversations", json={}).json()["id"]
    r = api.post(f"/api/conversations/{conv}/messages", json={"content": text})
    assert r.status_code == 200
    offered = {t["function"]["name"] for t in llm.last_tools or []}
    results = [_json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"]
    return offered, results, r.text


def test_canvas_tools_hidden_until_canvas_has_data(canvas):
    offered, _, _ = ask(canvas.api, "what assignments are due this week?", ["ok"])
    assert not offered & CANVAS_TOOLS
    connect(canvas)
    offered, _, _ = ask(canvas.api, "what assignments are due this week?", ["ok"])
    assert {"canvas_assignments", "canvas_courses"} <= offered


def test_assistant_answers_from_canvas_tools(canvas):
    connect(canvas)
    _, results, _ = ask(canvas.api, "What do I have to submit this week?",
                        [[("canvas_assignments", {"filter": "upcoming", "days": 7})], "Here you go."])
    names = [a["name"] for a in results[0]["assignments"]]
    assert "Problem Set 3" in names and "Case Study Project" not in names
    assert all("course" in a and "due" in a for a in results[0]["assignments"])
    _, results, _ = ask(canvas.api, "What percentage of my grade comes from exams in accounting?",
                        [[("canvas_syllabus", {"course": "accounting", "topic": "grading"})], "40%."])
    assert {"component": "Exams", "percent": 40.0} in [
        {k: r[k] for k in ("component", "percent")} for r in results[0]["grading"]["distribution"]]
    assert "answer_rule" in results[0]
    _, results, _ = ask(canvas.api, "when is my next exam?", [[("canvas_calendar", {"view": "exams"})], "ok"])
    assert results[0]["exams"][0]["title"] == "Midterm Exam"
    _, results, _ = ask(canvas.api, "who teaches my finance class?", [[("canvas_courses", {"course": "finance"})], "ok"])
    assert results[0]["course"]["instructors"] == ["Prof. Ada Smith"]
    _, results, _ = ask(canvas.api, "summarize the finance syllabus",
                        [[("canvas_syllabus", {"course": "finance", "full_text": True})], "ok"])
    assert "answer_rule" in results[0] and "text" not in results[0]  # empty syllabus: nothing to invent from


def test_unknown_course_gives_model_a_correctable_error(canvas):
    connect(canvas)
    _, results, _ = ask(canvas.api, "biology syllabus?", [[("canvas_syllabus", {"course": "biology"})], "ok"])
    assert "No Canvas course matches" in results[0]["error"] and "Corporate Finance" in results[0]["error"]


def test_canvas_tools_are_read_only_and_classified():
    for name in CANVAS_TOOLS:
        assert TOOLS[name].kind == "read"
        assert TOOL_PERMISSIONS[name][0] in (Perm.AUTHORIZED_READ, Perm.OWNER_READ)
    assert TOOL_PERMISSIONS["academic_workload"] == (Perm.OWNER_READ, None)


def test_guest_permissions_for_canvas(canvas):
    connect(canvas)
    with SessionLocal() as db:
        rbac.set_owner_id(db, 1)
        u = rbac.register(db, 42, username="friend", first_message="hi")
        rbac.approve(db, u.id, [Category.GENERAL_AI])
        no_academics = rbac.resolve(db, 42)
    llm = canvas.api.app.state.llm

    def chat(p, script):
        llm.script = list(script)
        async def go():
            return [e async for e in guest_chat.chat(p, "what are their grades in finance?", llm=llm, opts=OPTS)]
        asyncio.run(go())
        return [_json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"]

    res = chat(no_academics, [[("canvas_courses", {"course": "finance"})], "ok"])
    assert "don't have access" in res[-1]["error"]
    with SessionLocal() as db:
        rbac.set_categories(db, u.id, [Category.GENERAL_AI, Category.ACADEMICS])
        guest = rbac.resolve(db, 42)
    res = chat(guest, [[("canvas_courses", {"course": "finance"})], "ok"])
    assert res[-1]["course"]["name"] == "Corporate Finance" and "current_grade" not in res[-1]["course"]
    res = chat(guest, [[("canvas_assignments", {"filter": "search", "search": "Problem Set 1"})], "ok"])
    assert "score" not in res[-1]["matches"][0]
    res = chat(guest, [[("academic_workload", {})], "ok"])
    assert "error" in res[-1]  # owner-only view of the owner's calendar


def test_workload_combines_deadlines_and_calendar(canvas):
    connect(canvas)
    _, results, _ = ask(canvas.api, "create a study schedule for next week",
                        [[("academic_workload", {"days": 7})], "ok"])
    w = results[0]
    assert len(w["days"]) == 7 and w["total_deadlines"] >= 3
    assert any("Problem Set 3" in d for day in w["days"] for d in day["deadlines_and_exams"])
    assert "not connected" in w["calendar_source"]


def test_workload_flags_conflicts_with_calendar(canvas):
    connect(canvas)
    lecture = next(e for e in canvas.events if e["id"] == 7003)
    canvas.api.post("/api/events", json={"title": "Dentist", "start_at": lecture["start_at"],
                                         "end_at": lecture["end_at"]})
    _, results, _ = ask(canvas.api, "how busy is my week with school?", [[("academic_workload", {"days": 3})], "ok"])
    assert any("Dentist" in c for d in results[0]["days"] for c in d.get("conflicts", []))


def test_tool_results_fit_what_the_model_receives(canvas):
    from app.ai.canvas_tools import BUDGET
    connect(canvas)
    for args in ({"view": "exams"}, {"view": "range", "days": 60}):
        _, results, _ = ask(canvas.api, "exams?", [[("canvas_calendar", args)], "ok"])
        r = results[0]  # parsed fine = not cut off
        assert len(_json.dumps(r)) <= BUDGET + 200
    assert r.get("items_omitted", 0) > 0 and "note_on_length" in r
    _, results, _ = ask(canvas.api, "all assignments", [[("canvas_assignments", {"filter": "all"})], "ok"])
    assert results[0]["count"] == 128 and results[0].get("assignments_omitted", 0) > 0


# ---------- Phase 7: Telegram commands ----------

from app.channels.telegram.bot import TelegramBot
from app.channels.telegram.client import TelegramClient
from app.db.models import UserAccessLog
from tests.test_telegram import GOOD, FakeTelegram, msg

TG_OWNER, TG_GUEST = 111111111, 222222222


@pytest.fixture
def tgc(canvas):
    with SessionLocal() as db:
        rbac.set_owner_id(db, TG_OWNER)
    fake = FakeTelegram()
    transport = httpx.MockTransport(fake.handler)

    def run(*updates):
        async def go():
            b = TelegramBot(canvas.api.app.state, transport=transport)
            b.client = TelegramClient(GOOD, transport)
            b.me = {"id": 1, "is_bot": True, "username": "sudo_test_bot"}
            for u in updates:
                await b.handle_update(u)
            await b.client.aclose()
        asyncio.run(go())
    fake.run = run
    fake.canvas = canvas
    return fake


def last(tg, chat):
    return tg.texts(chat)[-1]


def test_commands_before_canvas_is_connected(tgc):
    tgc.run(msg(TG_OWNER, "/courses"))
    assert "isn't connected" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/canvas_sync"))
    assert "isn't connected" in last(tgc, TG_OWNER)


def test_owner_canvas_commands(tgc):
    connect(tgc.canvas)
    tgc.run(msg(TG_OWNER, "/courses"))
    assert "Corporate Finance" in last(tgc, TG_OWNER) and "Prof. Ada Smith" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/assignments"))
    t = last(tgc, TG_OWNER)
    assert "Problem Set 3" in t and "Case Study Project" not in t
    tgc.run(msg(TG_OWNER, "/deadlines"))
    assert "Journal entries" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/overdue"))
    t = last(tgc, TG_OWNER)
    assert "Problem Set 2" in t and "Reflection" not in t and "Midterm Exam" not in t
    tgc.run(msg(TG_OWNER, "/schedule"))
    assert "FIN 301 Lecture" in last(tgc, TG_OWNER)
    n = len(tgc.texts(TG_OWNER))
    tgc.run(msg(TG_OWNER, "/exams"))
    t = "\n".join(tgc.texts(TG_OWNER)[n:])  # long replies are split into several messages
    assert "Midterm Exam" in t and "Final Exam" in t and "Canvas data from just now" in t
    assert "Quizzes</b>: 120 upcoming" in t and t.index("Final Exam") < t.index("Quizzes")
    tgc.run(msg(TG_OWNER, "/syllabus accounting grading"))
    t = last(tgc, TG_OWNER)
    assert "Exams: 40%" in t and "Source:" in t
    tgc.run(msg(TG_OWNER, "/syllabus financial accounting attendance"))
    assert "not found in this syllabus" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/syllabus accounting"))
    assert "Not stated" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/syllabus biology"))
    assert "No Canvas course matches" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/canvas_status"))
    t = last(tgc, TG_OWNER)
    assert "connected" in t and TOKEN not in t
    tgc.run(msg(TG_OWNER, "/canvas_sync"))
    assert "Canvas synced" in last(tgc, TG_OWNER)
    tgc.run(msg(TG_OWNER, "/help"))
    assert "/canvas_sync" in last(tgc, TG_OWNER) and "/approve" in last(tgc, TG_OWNER)  # old commands still listed


def test_guest_canvas_command_permissions(tgc):
    connect(tgc.canvas)
    with SessionLocal() as db:
        u = rbac.register(db, TG_GUEST, username="friend", first_message="hi")
        rbac.approve(db, u.id, [Category.GENERAL_AI])
    tgc.run(msg(TG_GUEST, "/courses"))
    assert "don't have access" in last(tgc, TG_GUEST)
    with SessionLocal() as db:
        rbac.set_categories(db, u.id, [Category.GENERAL_AI, Category.ACADEMICS])
    tgc.run(msg(TG_GUEST, "/courses"))
    assert "Corporate Finance" in last(tgc, TG_GUEST)
    tgc.run(msg(TG_GUEST, "/assignments 30"))
    assert "score" not in last(tgc, TG_GUEST)
    before = len(tgc.canvas.calls)
    for cmd in ("/canvas_sync", "/canvas_status"):
        tgc.run(msg(TG_GUEST, cmd))
        assert "only the owner" in last(tgc, TG_GUEST)
    assert len(tgc.canvas.calls) == before  # nothing reached Canvas
    tgc.run(msg(TG_GUEST, "/help"))
    assert "/courses" in last(tgc, TG_GUEST) and "/canvas_sync" not in last(tgc, TG_GUEST)
    with SessionLocal() as db:
        denied = db.scalars(select(UserAccessLog).where(UserAccessLog.operation == "command:/canvas_sync")).all()
        assert denied and not denied[-1].allowed
    # pending strangers get nothing
    tgc.run(msg(333333333, "/courses"))
    assert "Corporate Finance" not in last(tgc, 333333333)


def test_owner_sees_grades_in_private_chat(tgc):
    connect(tgc.canvas)
    tgc.canvas.assignments[101][122]["due_at"] = (tgc.canvas.now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    tgc.canvas.api.post("/api/canvas/sync")
    tgc.run(msg(TG_OWNER, "/assignments"))
    # graded Problem Set 1 is excluded from "upcoming" (already done); grades show via the assistant instead
    tgc.run(msg(TG_OWNER, "/overdue"))
    assert "score" not in last(tgc, TG_OWNER)


def test_canvas_failure_never_breaks_the_bot(tgc, monkeypatch):
    connect(tgc.canvas)
    from app.channels.telegram import canvas_commands
    monkeypatch.setattr(canvas_commands, "render", lambda *a: 1 / 0)
    tgc.run(msg(TG_OWNER, "/courses"), msg(TG_OWNER, "/settings"))
    texts = tgc.texts(TG_OWNER)
    assert "isn't available right now" in texts[-2] and "Status" in texts[-1]


# ---------- Phase 8: alongside Google Calendar ----------

from app.db.models import GoogleCalendar, GoogleEvent, PendingAction


def test_workload_uses_google_calendar_copy_and_never_writes(canvas):
    from tests.fake_canvas import iso
    lecture = next(e for e in canvas.events if e["id"] == 7003)
    # Midday tomorrow (UTC 18:00), so the lecture and the meeting never straddle midnight whenever the test runs.
    noon = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)
    lecture["start_at"], lecture["end_at"] = iso(noon), iso(noon + timedelta(minutes=75))
    connect(canvas)
    from app.integrations.canvas.sync_service import ts
    with SessionLocal() as db:
        db.add(GoogleCalendar(id="primary", summary="Me", primary=True, access_role="owner", selected=True))
        db.add(GoogleEvent(calendar_id="primary", event_id="g1", summary="Team meeting",
                           start_at=ts(lecture["start_at"]) + timedelta(minutes=30),
                           end_at=ts(lecture["end_at"]) + timedelta(minutes=30)))
        db.commit()
    _, results, _ = ask(canvas.api, "am I overloaded this week with school?", [[("academic_workload", {"days": 3})], "ok"])
    day = next(d for d in results[0]["days"] if d.get("conflicts"))
    assert any("Team meeting" in c and "FIN 301 Lecture" in c for c in day["conflicts"])
    assert day["calendar_busy_hours"] > 0
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PendingAction)) == 0      # nothing proposed
        assert db.scalar(select(func.count()).select_from(GoogleEvent)) == 1        # nothing added


def test_existing_free_time_tools_unchanged_with_canvas(canvas):
    connect(canvas)
    _, results, _ = ask(canvas.api, "find 2 hours to study this week",
                        [[("find_available_slots", {"duration_minutes": 120, "activity": "study"})], "ok"])
    assert "slots" in results[0]


def test_remove_with_forget_clears_local_copy(canvas):
    connect(canvas)
    out = canvas.api.delete("/api/canvas/credentials?forget_data=true").json()
    assert out["configured"] is False and out["counts"]["courses"] == 0
    assert canvas.api.post("/api/canvas/sync/syllabus").status_code == 400


def test_routing_offers_canvas_for_academic_wording():
    from app.ai.routing import groups_for_text
    for q in ("How many days do I have to finish Problem Set 3?", "What do I have due tomorrow?",
              "Which assignments have I not submitted?", "Summarize my finance syllabus",
              "When is my next exam?", "What should I work on today?", "Who teaches my finance class?",
              "How much time should I dedicate to each course?", "What happens if I miss a class?"):
        assert "canvas" in groups_for_text(q), q


# ---------- Canvas → School page ----------

from app.db.models import Assignment as SchoolAssignment, Course as SchoolCourse


def school(api):
    courses = api.get("/api/courses", params={"include_archived": "true"}).json()
    items = api.get("/api/assignments").json()
    return courses, items


def test_sync_copies_canvas_into_school(canvas):
    r = connect(canvas)
    assert r["school"]["courses_created"] == 3 and r["school"]["assignments_created"] == 127
    courses, items = school(canvas.api)
    fin = next(c for c in courses if c["name"] == "Corporate Finance")
    assert fin["professor"] == "Prof. Ada Smith" and fin["semester"] == "Fall 2026" and fin["canvas_course_id"] == 101
    ps3 = next(a for a in items if a["title"] == "Problem Set 3")
    assert ps3["canvas_assignment_id"] == 1 and ps3["due_at"] and ps3["materials"] == [f"{BASE}/courses/101/assignments/1"]
    by_title = {a["title"]: a for a in items}
    assert by_title["Midterm Exam"]["kind"] == "exam" and by_title["Midterm Exam"]["priority"] == "high"
    assert by_title["Case Study Project"]["completed"] is True      # submitted in Canvas
    assert by_title["Problem Set 1"]["completed"] is True           # graded
    assert by_title["Problem Set 2"]["completed"] is False          # overdue stays open
    # syncing again creates nothing new
    again = canvas.api.post("/api/canvas/sync").json()["school"]
    assert again["courses_created"] == 0 and again["assignments_created"] == 0
    assert len(school(canvas.api)[1]) == len(items)


def test_existing_school_course_is_linked_not_duplicated(canvas):
    own = canvas.api.post("/api/courses", json={"name": "Financial Accounting", "description": "My own notes",
                                                "schedule": [{"weekday": 0, "start": "09:00", "end": "10:15"}]}).json()
    canvas.api.post("/api/assignments", json={"course_id": own["id"], "title": "Journal entries", "priority": "urgent"})
    r = connect(canvas)
    assert r["school"]["courses_linked"] == 1 and r["school"]["courses_created"] == 2
    courses, items = school(canvas.api)
    acc = [c for c in courses if c["name"] == "Financial Accounting"]
    assert len(acc) == 1 and acc[0]["id"] == own["id"] and acc[0]["description"] == "My own notes"
    assert acc[0]["schedule"][0]["start"] == "09:00"                 # class times stay yours
    je = [a for a in items if a["title"] == "Journal entries"]
    assert len(je) == 1 and je[0]["priority"] == "urgent" and je[0]["canvas_assignment_id"] == 21


def test_local_edits_survive_until_canvas_changes(canvas):
    connect(canvas)
    ps3 = next(a for a in school(canvas.api)[1] if a["title"] == "Problem Set 3")
    canvas.api.patch(f"/api/assignments/{ps3['id']}", json={"title": "PS3 (hard!)", "priority": "high"})
    canvas.api.post("/api/canvas/sync")
    row = canvas.api.get(f"/api/assignments/{ps3['id']}").json()
    assert row["title"] == "PS3 (hard!)" and row["priority"] == "high"   # your edit kept
    new_due = canvas.now + timedelta(days=9)
    canvas.assignments[101][120]["due_at"] = new_due.strftime("%Y-%m-%dT%H:%M:%SZ")
    canvas.api.post("/api/canvas/sync")
    row = canvas.api.get(f"/api/assignments/{ps3['id']}").json()
    assert row["due_at"].startswith(new_due.strftime("%Y-%m-%d")) and row["title"] == "PS3 (hard!)"
    canvas.assignments[101][120]["name"] = "Problem Set 3 (revised)"
    canvas.api.post("/api/canvas/sync")
    assert canvas.api.get(f"/api/assignments/{ps3['id']}").json()["title"] == "Problem Set 3 (revised)"


def test_completion_is_never_undone_and_removals(canvas):
    connect(canvas)
    items = {a["title"]: a for a in school(canvas.api)[1]}
    canvas.api.patch(f"/api/assignments/{items['Problem Set 2']['id']}", json={"completed": True})
    canvas.assignments[101] = [a for a in canvas.assignments[101] if a["id"] not in (2, 5)]  # PS2 (done), Reflection
    canvas.courses = canvas.courses[:2]
    r = canvas.api.post("/api/canvas/sync").json()["school"]
    courses, after = school(canvas.api)
    titles = {a["title"] for a in after}
    assert "Reflection (no date)" not in titles                    # untouched + removed in Canvas → removed
    assert "Problem Set 2" in titles                               # you completed it → kept
    assert next(c for c in courses if c["name"] == "Marketing Basics")["archived"] is True
    assert r["assignments_removed"] == 1 and r["courses_archived"] == 1


def test_school_copy_can_be_turned_off(canvas):
    connect(canvas, sync=False)
    st = canvas.api.put("/api/canvas/settings", json={"school_mirror": False}).json()
    assert st["school_mirror"] is False
    canvas.api.post("/api/canvas/sync")
    assert school(canvas.api)[0] == []
    canvas.api.put("/api/canvas/settings", json={"school_mirror": True})  # turning on copies right away
    assert len(school(canvas.api)[0]) == 3


def test_school_copy_shows_in_existing_school_tool_and_reminder_data(canvas):
    connect(canvas)
    _, results, _ = ask(canvas.api, "what assignments do I have for school?",
                        [[("get_school_assignments", {"due_within_days": 7})], "ok"])
    r = results[0]
    assert any(a["title"] == "Problem Set 3" and a.get("from_canvas") for a in r["assignments"])
    assert all(c.get("from_canvas") for c in r["courses"])


def test_ai_creates_and_edits_school_courses_with_confirmation(canvas):
    connect(canvas)
    api = canvas.api
    llm = api.app.state.llm
    llm.script = [[("create_course", {"name": "Spanish 101", "professor": "Sra. Ruiz",
                                      "class_times": [{"weekday": "Tue", "start": "10:00", "end": "11:15"}]})],
                  "Confirm below."]
    conv = api.post("/api/conversations", json={}).json()["id"]
    body = api.post(f"/api/conversations/{conv}/messages", json={"content": "add my Spanish class to school"}).text
    assert not any(c["name"] == "Spanish 101" for c in school(api)[0])   # nothing before confirming
    action = next(_json.loads(l[5:])["action"] for l in body.splitlines()
                  if l.startswith("data:") and '"action"' in l and _json.loads(l[5:]).get("type") == "action")
    assert "Tue 10:00–11:15" in action["summary"]
    api.post(f"/api/actions/{action['id']}/confirm")
    sp = next(c for c in school(api)[0] if c["name"] == "Spanish 101")
    assert sp["schedule"] == [{"weekday": 1, "start": "10:00", "end": "11:15", "location": None}]
    fin = next(c for c in school(api)[0] if c["name"] == "Corporate Finance")
    llm.script = [[("update_course", {"course_id": fin["id"], "class_times": [
        {"weekday": "Mon", "start": "13:00", "end": "14:15", "location": "Hall B"}]})], "Confirm below."]
    body = api.post(f"/api/conversations/{conv}/messages", json={"content": "finance class is Mondays 1pm in Hall B"}).text
    action = next(_json.loads(l[5:])["action"] for l in body.splitlines()
                  if l.startswith("data:") and _json.loads(l[5:]).get("type") == "action")
    api.post(f"/api/actions/{action['id']}/confirm")
    fin = next(c for c in school(api)[0] if c["name"] == "Corporate Finance")
    assert fin["schedule"][0]["location"] == "Hall B"
    canvas.api.post("/api/canvas/sync")  # Canvas sync doesn't wipe class times you added
    assert next(c for c in school(api)[0] if c["name"] == "Corporate Finance")["schedule"][0]["start"] == "13:00"
    assert TOOL_PERMISSIONS["create_course"][0] == Perm.OWNER_WRITE


def test_exam_schedule_puts_exams_first_and_summarizes_quizzes(canvas):
    connect(canvas)
    ex = ac().get_exam_schedule()
    assert [e["title"] for e in ex["exams"]] == ["Midterm Exam", "Final Exam"]
    assert ex["quizzes"]["upcoming_total"] == 120 and ex["quizzes"]["next_14_days"] == []
    canvas.assignments[101][0]["due_at"] = (canvas.now + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    canvas.api.post("/api/canvas/sync")
    assert [q["title"] for q in ac().get_exam_schedule()["quizzes"]["next_14_days"]] == ["Reading quiz 0"]


def test_course_time_note_is_short(canvas):
    connect(canvas)
    a = Academic(SessionLocal(), ZoneInfo("America/Los_Angeles"), now=datetime(2026, 12, 1, 12, tzinfo=UTC))
    row = CanvasAssignment(id=9, course_id=101, name="x", due_at=datetime(2026, 12, 2, 20, 0, tzinfo=UTC),
                           submission_types=["online_upload"], workflow_state="unsubmitted")
    row.course = a.db.get(CanvasCourse, 101)
    assert a.assignment_row(row)["due"] == "Wed Dec 2, 12:00 (15:00 New York time)"


def test_canvas_due_date_replaces_hand_typed_one_on_link(canvas):
    own = canvas.api.post("/api/courses", json={"name": "Financial Accounting"}).json()
    canvas.api.post("/api/assignments", json={"course_id": own["id"], "title": "Journal entries",
                                              "due_at": "2030-01-01T10:00:00Z"})
    connect(canvas)
    je = next(a for a in school(canvas.api)[1] if a["title"] == "Journal entries")
    assert not je["due_at"].startswith("2030")


def test_word_and_unreadable_syllabus_files(canvas):
    from tests.fake_canvas import make_docx
    canvas.files[555] = {"id": 555, "display_name": "Syllabus.docx", "url": f"{BASE}/files/555/download?verifier=x",
                         "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    canvas.file_bytes[555] = make_docx(["Late Policy:", "No late work is accepted without a doctor's note."])
    connect(canvas)
    late = ac().get_course_syllabus(103, topic="late_policy")["late_policy"]
    assert late["found"] and "doctor's note" in late["excerpts"][0]
    canvas.files[555] = {"id": 555, "display_name": "Old.doc", "url": f"{BASE}/files/555/download?verifier=x",
                         "content-type": "application/msword"}
    canvas.api.post("/api/canvas/sync/syllabus")
    assert "couldn't be read" in ac().get_course_syllabus(103)["availability"]
    canvas.files[555] = {"id": 555, "display_name": "Scan.pdf", "url": f"{BASE}/files/555/download?verifier=x",
                         "content-type": "application/pdf"}
    canvas.file_bytes[555] = b"%PDF-1.4 not really a pdf"
    canvas.api.post("/api/canvas/sync/syllabus")
    assert "couldn't be read" in ac().get_course_syllabus(103)["availability"]


def test_canvas_classes_and_exams_count_as_busy_time(canvas):
    from app.services import scheduling_engine as engine
    connect(canvas)
    lecture = next(e for e in canvas.events if e["id"] == 7003)
    from app.integrations.canvas.sync_service import ts
    start = ts(lecture["start_at"])
    day = start.astimezone(ZoneInfo("America/New_York")).date()
    with SessionLocal() as db:
        from app.services.common import user_tz
        from app.services import schedule as schedule_svc
        tz = user_tz(db)
        items = schedule_svc.get_schedule(db, start - timedelta(hours=1), start + timedelta(hours=3), tz)
        assert [i.title for i in items if i.kind == "canvas"] == ["FIN 301 Lecture"]
        busy = asyncio.run(engine.busy_time(db, None, start - timedelta(hours=1), start + timedelta(hours=3), tz,
                                            __import__("app.services.settings", fromlist=["x"]).get_scheduling(db)))
        assert any(s <= start < e for s, e in busy.intervals)
    # a copy of the same event in Google Calendar isn't counted twice
    with SessionLocal() as db:
        db.add(GoogleCalendar(id="primary", summary="Me", primary=True, access_role="owner", selected=True))
        db.add(GoogleEvent(calendar_id="primary", event_id="g1", summary="FIN 301 Lecture", start_at=start,
                           end_at=ts(lecture["end_at"])))
        db.commit()
        items = schedule_svc.get_schedule(db, start - timedelta(hours=1), start + timedelta(hours=3), tz)
        assert [i.kind for i in items if i.title == "FIN 301 Lecture"] == ["google"]
    # the owner can switch it off
    canvas.api.put("/api/canvas/settings", json={"in_schedule": False})
    with SessionLocal() as db:
        db.query(GoogleEvent).delete(); db.commit()
        items = schedule_svc.get_schedule(db, start - timedelta(hours=1), start + timedelta(hours=3), tz)
        assert not [i for i in items if i.kind == "canvas"]
    canvas.api.put("/api/canvas/settings", json={"in_schedule": True})
    r = canvas.api.get("/api/schedule", params={"start": (day - timedelta(days=1)).isoformat(),
                                                 "end": (day + timedelta(days=1)).isoformat()})
    assert r.status_code == 200 and any(i["kind"] == "canvas" for i in r.json())


def test_old_work_is_not_copied_and_past_paper_work_is_ticked(canvas):
    connect(canvas)
    items = {a["title"]: a for a in school(canvas.api)[1]}
    assert "Week 1 warm-up" not in items                 # due 40 days ago: not copied into School
    assert "Week 1 warm-up" in [x["name"] for x in ac().get_overdue_assignments()["assignments"]]  # still in Canvas view
    canvas.assignments[101][-3]["due_at"] = (canvas.now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")  # midterm passed
    canvas.api.post("/api/canvas/sync")
    assert next(a for a in school(canvas.api)[1] if a["title"] == "Midterm Exam")["completed"] is True


def test_deleted_canvas_copies_stay_deleted(canvas):
    connect(canvas)
    fin = next(c for c in school(canvas.api)[0] if c["name"] == "Corporate Finance")
    acc_ps = next(a for a in school(canvas.api)[1] if a["title"] == "Journal entries")
    actions = []
    for text, call in (("delete my finance course", ("delete_course", {"course_id": fin["id"]})),
                       ("delete journal entries from school", ("delete_assignment", {"assignment_id": acc_ps["id"]}))):
        canvas.api.app.state.llm.script = [[call], "Confirm below."]
        conv = canvas.api.post("/api/conversations", json={}).json()["id"]
        body = canvas.api.post(f"/api/conversations/{conv}/messages", json={"content": text}).text
        a = next(_json.loads(l[5:])["action"] for l in body.splitlines()
                 if l.startswith("data:") and _json.loads(l[5:]).get("type") == "action")
        assert "stays in Canvas" in a["summary"]
        canvas.api.post(f"/api/actions/{a['id']}/confirm")
    canvas.api.post("/api/canvas/sync")
    courses, items = school(canvas.api)
    assert "Corporate Finance" not in [c["name"] for c in courses]
    assert "Journal entries" not in [a["title"] for a in items] and "Case Study Project" in [a["title"] for a in items]
    assert ac().get_course_details(101)["course"]["name"] == "Corporate Finance"  # still in the Canvas view


def test_deleting_canvas_copy_on_school_screen_sticks(canvas):
    connect(canvas)
    mk = next(c for c in school(canvas.api)[0] if c["name"] == "Marketing Basics")
    assert canvas.api.delete(f"/api/courses/{mk['id']}").status_code == 204
    canvas.api.post("/api/canvas/sync")
    assert "Marketing Basics" not in [c["name"] for c in school(canvas.api)[0]]
