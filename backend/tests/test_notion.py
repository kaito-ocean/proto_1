import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from app.services.notion.client import NotionClient, NotionError
from app.services.notion.convert import blocks_to_markdown, markdown_to_blocks
from tests.conftest import TOKEN, FakeLLM
from tests.fake_notion import GOOD_TOKEN, FakeNotion


@pytest.fixture
def fake():
    return FakeNotion()


@pytest.fixture
def nclient(tmp_path, fake):
    cfg = Config(SUDOAI_DATA_DIR=tmp_path, SUDOAI_AUTH_TOKEN=TOKEN, _env_file=None)
    app = create_app(cfg, notion_transport=fake.transport)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        yield c


@pytest.fixture
def connected(nclient):
    assert nclient.put("/api/notion/token", json={"token": GOOD_TOKEN}).status_code == 200
    return nclient


TASK_DB = {"Name": ("title", None), "Due": ("date", None), "Status": ("status", ["Not started", "In progress", "Done"]),
           "Priority": ("select", ["High"]), "Estimate": ("number", None), "Notes": ("rich_text", None),
           "Course": ("relation", None)}


# ---------- token handling ----------

def test_token_validation_and_never_returned(nclient, tmp_path):
    assert nclient.get("/api/notion/status").json()["configured"] is False
    assert nclient.put("/api/notion/token", json={"token": "hello"}).status_code == 422  # wrong shape
    bad = nclient.put("/api/notion/token", json={"token": "ntn_" + "b" * 40})
    assert bad.status_code == 400 and "rejected the token" in bad.json()["detail"]
    ok = nclient.put("/api/notion/token", json={"token": GOOD_TOKEN}).json()
    assert ok == {"configured": True, "connected": True, "api_version": "2025-09-03", "bot_name": "sudoAI",
                  "workspace_name": "My Workspace"}
    assert nclient.get("/api/settings").json()["notion"] == {"configured": True}
    # the token must not appear in any response or in the log
    for path in ("/api/notion/status", "/api/settings", "/api/notion/mappings"):
        assert GOOD_TOKEN not in nclient.get(path).text
    assert GOOD_TOKEN not in (tmp_path / "logs" / "backend.log").read_text()
    assert nclient.delete("/api/notion/token").status_code == 204
    assert nclient.get("/api/notion/search").status_code == 400  # "Notion isn't connected"


def test_unvalidated_token_for_offline_startup(nclient):
    # The Mac app hands over the Keychain token at startup without a network round-trip.
    r = nclient.put("/api/notion/token", json={"token": "ntn_" + "c" * 40, "validate": False})
    assert r.status_code == 200 and r.json()["connected"] is False


# ---------- client behaviour ----------

def test_client_retries_rate_limit_and_throttles(fake):
    fake.rate_limit_next = 2

    async def run():
        c = NotionClient(GOOD_TOKEN, transport=fake.transport, min_interval=0.05)
        t0 = time.monotonic()
        await c.me()
        await c.me()
        await c.me()
        elapsed = time.monotonic() - t0
        await c.aclose()
        return elapsed

    elapsed = asyncio.run(run())
    assert len(fake.calls) == 5  # two 429s retried, then three successes
    assert elapsed >= 0.05 * 4  # requests were spaced out


def test_client_error_messages(fake):
    async def run():
        c = NotionClient(GOOD_TOKEN, transport=fake.transport, min_interval=0)
        with pytest.raises(NotionError) as e:
            await c.get_page("00000000-0000-0000-0000-000000000000")
        await c.aclose()
        return e.value

    err = asyncio.run(run())
    assert err.status == 404 and "shared with your integration" in str(err)


def test_network_failure_is_friendly():
    def boom(req):
        raise httpx.ConnectError("offline")

    async def run():
        c = NotionClient(GOOD_TOKEN, transport=httpx.MockTransport(boom), min_interval=0, max_retries=1)
        with pytest.raises(NotionError, match="Couldn't reach Notion"):
            await c.me()
        await c.aclose()

    asyncio.run(run())


# ---------- markdown <-> blocks ----------

def test_markdown_roundtrip_and_limits():
    md = "# Title\n\nPara one\n\n- a\n- [x] done\n1. first\n> quote\n```python\nx = 1\n```\n---\n"
    blocks = markdown_to_blocks(md)
    assert [b["type"] for b in blocks] == ["heading_1", "paragraph", "bulleted_list_item", "to_do",
                                           "numbered_list_item", "quote", "code", "divider"]
    assert blocks[6]["code"]["language"] == "python"
    back = blocks_to_markdown(blocks)
    assert "# Title" in back and "- [x] done" in back and "```python" in back
    long = markdown_to_blocks("x" * 4500)
    assert [len(r["text"]["content"]) for r in long[0]["paragraph"]["rich_text"]] == [2000, 2000, 500]


# ---------- browsing & pages ----------

def test_search_read_import_create(connected, fake):
    pid = fake.add_page("Week 3 lecture", {"page_id": "root"},
                        markdown_to_blocks("## Depreciation\n- straight-line"))
    res = connected.get("/api/notion/search", params={"q": "week"}).json()
    assert res[0]["title"] == "Week 3 lecture" and res[0]["object"] == "page"
    page = connected.get(f"/api/notion/pages/{pid}").json()
    assert "## Depreciation" in page["markdown"]
    note = connected.post(f"/api/notion/pages/{pid}/import", json={}).json()
    assert note["title"] == "Week 3 lecture" and "- straight-line" in note["content"]
    assert connected.get("/api/notion/pages/not-an-id").status_code == 422

    created = connected.post("/api/notion/pages", json={"parent_page_id": pid, "title": "Summary", "markdown": "Hi"})
    assert created.status_code == 201
    new_id = created.json()["id"]
    connected.patch(f"/api/notion/pages/{new_id}", json={"title": "Summary v2", "append_markdown": "- more"})
    assert fake._title(fake.pages[new_id]) == "Summary v2" and len(fake.blocks[new_id]) == 2


# ---------- mappings & sync ----------

def test_mapping_suggest_validate_save(connected, fake):
    ds = fake.add_data_source("Tasks", TASK_DB)
    schema = connected.get(f"/api/notion/data_sources/{ds}", params={"entity": "tasks"}).json()
    assert schema["title"] == "Tasks"
    assert schema["suggested_map"] == {"title": "Name", "due_at": "Due", "status": "Status", "priority": "Priority",
                                       "estimated_minutes": "Estimate", "course": "Course", "description": "Notes"}
    bad = connected.put("/api/notion/mappings/tasks", json={"data_source_id": ds, "property_map": {"title": "Due"}})
    assert bad.status_code == 422 and "title column" in bad.json()["detail"]
    bad2 = connected.put("/api/notion/mappings/tasks", json={"data_source_id": ds,
                                                             "property_map": {"title": "Name", "due_at": "Status"}})
    assert "is a status property" in bad2.json()["detail"]
    ok = connected.put("/api/notion/mappings/tasks", json={"data_source_id": ds, "property_map": schema["suggested_map"]})
    assert ok.status_code == 200 and ok.json()["data_source_name"] == "Tasks"


def test_sync_creates_updates_and_never_duplicates(connected, fake):
    ds = fake.add_data_source("Tasks", TASK_DB)
    connected.put("/api/notion/mappings/tasks", json={"data_source_id": ds, "property_map": {
        "title": "Name", "due_at": "Due", "status": "Status", "priority": "Priority", "description": "Notes"}})
    t1 = connected.post("/api/tasks", json={"title": "Study finance", "priority": "high",
                                            "due_at": "2026-12-01T15:00:00Z"}).json()
    connected.post("/api/tasks", json={"title": "Email professor"})
    # A page with the same title already exists in Notion (e.g. created by hand): link, don't duplicate.
    existing = fake.add_page("Email professor", {"type": "data_source_id", "data_source_id": ds}, title_prop="Name")

    r1 = connected.post("/api/notion/sync/tasks").json()
    assert (r1["created"], r1["linked_existing"], r1["failed"]) == (1, 1, [])
    rows = [p for p in fake.pages.values() if p["parent"].get("data_source_id") == ds]
    assert len(rows) == 2
    finance = next(p for p in rows if fake._title(p) == "Study finance")
    assert finance["properties"]["Status"]["status"] == {"name": "Not started"}
    assert finance["properties"]["Priority"]["select"] == {"name": "High"}
    assert finance["properties"]["Due"]["date"]["start"].startswith("2026-12-01T15:00")

    r2 = connected.post("/api/notion/sync/tasks").json()
    assert (r2["created"], r2["updated"], r2["unchanged"]) == (0, 0, 2)  # nothing changed -> no writes

    connected.patch(f"/api/tasks/{t1['id']}", json={"status": "completed"})
    r3 = connected.post("/api/notion/sync/tasks").json()
    assert (r3["created"], r3["updated"], r3["unchanged"]) == (0, 1, 1)
    assert finance["properties"]["Status"]["status"] == {"name": "Done"}
    assert len([p for p in fake.pages.values() if p["parent"].get("data_source_id") == ds]) == 2

    # Deleted in Notion -> reported, not re-created.
    fake.pages[existing]["archived"] = True
    connected.patch("/api/tasks/2", json={"priority": "low"})
    r4 = connected.post("/api/notion/sync/tasks").json()
    assert r4["deleted_in_notion"] == 1 and r4["created"] == 0


def test_status_option_missing_is_reported(connected, fake):
    ds = fake.add_data_source("Tasks", {"Name": ("title", None), "Status": ("status", ["Backlog", "Shipped"])})
    connected.put("/api/notion/mappings/tasks", json={"data_source_id": ds, "property_map": {"title": "Name", "status": "Status"}})
    connected.post("/api/tasks", json={"title": "A", "status": "in_progress"})
    connected.post("/api/tasks", json={"title": "B"})  # not_started -> "Backlog" matches
    r = connected.post("/api/notion/sync/tasks").json()
    assert r["created"] == 1 and len(r["failed"]) == 1
    assert "No status option like 'In progress'" in r["failed"][0]["error"]


def test_notes_body_and_course_relation(connected, fake):
    courses = fake.add_data_source("Courses", {"Name": ("title", None), "Professor": ("rich_text", None)})
    notes = fake.add_data_source("Notes", {"Title": ("title", None), "Course": ("relation", None), "Tags": ("multi_select", None)})
    connected.put("/api/notion/mappings/courses", json={"data_source_id": courses, "property_map": {"name": "Name", "professor": "Professor"}})
    connected.put("/api/notion/mappings/notes", json={"data_source_id": notes, "property_map": {"title": "Title", "course": "Course", "tags": "Tags"}})
    course = connected.post("/api/courses", json={"name": "Accounting", "professor": "Dr. Lee"}).json()
    note = connected.post("/api/notes", json={"title": "Lecture 1", "content": "# NPV\n- discounting",
                                              "course_id": course["id"], "tags": ["exam", "week 1"]}).json()
    results = connected.post("/api/notion/sync").json()  # courses first, so the relation can be filled
    assert [r["entity"] for r in results] == ["courses", "notes"]
    course_page = next(p for p in fake.pages.values() if p["parent"].get("data_source_id") == courses)
    note_page = next(p for p in fake.pages.values() if p["parent"].get("data_source_id") == notes)
    assert note_page["properties"]["Course"]["relation"] == [{"id": course_page["id"]}]
    assert [t["name"] for t in note_page["properties"]["Tags"]["multi_select"]] == ["exam", "week 1"]
    assert [b["type"] for b in fake.blocks[note_page["id"]]] == ["heading_1", "bulleted_list_item"]

    connected.patch(f"/api/notes/{note['id']}", json={"content": "Rewritten"})
    connected.post("/api/notion/sync/notes")
    assert [b["type"] for b in fake.blocks[note_page["id"]]] == ["paragraph"]  # body replaced, not appended


def test_changing_database_resets_links(connected, fake):
    a = fake.add_data_source("Goals A", {"Name": ("title", None)})
    b = fake.add_data_source("Goals B", {"Name": ("title", None)})
    connected.post("/api/goals", json={"title": "Run a 10k"})
    connected.put("/api/notion/mappings/goals", json={"data_source_id": a, "property_map": {"title": "Name"}})
    connected.post("/api/notion/sync/goals")
    m = connected.put("/api/notion/mappings/goals", json={"data_source_id": b, "property_map": {"title": "Name"}}).json()
    assert m["synced_count"] == 0
    assert connected.post("/api/notion/sync/goals").json()["created"] == 1  # created in B, not "unchanged"


def test_bad_token_aborts_sync_quickly(connected, fake):
    ds = fake.add_data_source("Goals", {"Name": ("title", None)})
    connected.put("/api/notion/mappings/goals", json={"data_source_id": ds, "property_map": {"title": "Name"}})
    for i in range(5):
        connected.post("/api/goals", json={"title": f"Goal {i}"})
    connected.app.state.notion.set_token(type("S", (), {"get_secret_value": lambda self: "ntn_" + "z" * 40})())
    r = connected.post("/api/notion/sync/goals")
    assert r.status_code == 400 and "rejected the token" in r.json()["detail"]
