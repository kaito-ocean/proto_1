import json
from datetime import datetime, timedelta, timezone


def iso(dt):
    return dt.isoformat()


# ---------- health & auth ----------

def test_health_is_public(client):
    r = client.get("/health", headers={"Authorization": ""})
    assert r.status_code == 200 and r.json()["app"] == "proto_1"


def test_api_requires_token(client):
    assert client.get("/api/tasks", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/tasks").status_code == 200


def test_foreign_host_rejected(client):
    assert client.get("/api/tasks", headers={"Host": "evil.example.com"}).status_code == 400


# ---------- tasks ----------

def test_task_crud_and_filters(client):
    now = datetime.now(timezone.utc)
    a = client.post("/api/tasks", json={"title": "Study finance", "priority": "high",
                                        "due_at": iso(now + timedelta(days=1)), "estimated_minutes": 120}).json()
    b = client.post("/api/tasks", json={"title": "Old essay", "due_at": iso(now - timedelta(days=1))}).json()
    client.post("/api/tasks", json={"title": "Someday"})

    assert a["status"] == "not_started" and not a["is_overdue"]
    assert b["is_overdue"]

    titles = [t["title"] for t in client.get("/api/tasks").json()]
    assert titles == ["Old essay", "Study finance", "Someday"]  # by due date, undated last
    assert [t["title"] for t in client.get("/api/tasks?status=overdue").json()] == ["Old essay"]
    assert [t["title"] for t in client.get("/api/tasks?q=FINANCE").json()] == ["Study finance"]
    assert client.get("/api/tasks?sort=-priority").json()[0]["title"] == "Study finance"

    done = client.patch(f"/api/tasks/{b['id']}", json={"status": "completed"}).json()
    assert done["completed_at"] and not done["is_overdue"]
    assert client.get("/api/tasks?status=overdue").json() == []

    assert client.delete(f"/api/tasks/{a["id"]}").json()["restore_id"]
    assert client.get(f"/api/tasks/{a['id']}").status_code == 404


def test_task_validation(client):
    assert client.post("/api/tasks", json={"title": ""}).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "priority": "extreme"}).status_code == 422
    # naive datetime (no timezone) is rejected rather than silently guessed
    assert client.post("/api/tasks", json={"title": "x", "due_at": "2026-12-01T10:00:00"}).status_code == 422


def test_sql_injection_is_just_text(client):
    client.post("/api/tasks", json={"title": "real"})
    r = client.get("/api/tasks", params={"q": "' OR 1=1; DROP TABLE tasks; --"})
    assert r.status_code == 200 and r.json() == []
    assert len(client.get("/api/tasks").json()) == 1


# ---------- settings ----------

def test_settings_roundtrip_and_no_secrets(client):
    s = client.get("/api/settings").json()
    assert s["ai"]["model"] == "qwen3.5:9b" and s["notion"] == {"configured": False}
    assert client.patch("/api/settings/ai", json={"temperature": 0.2}).json()["temperature"] == 0.2
    assert client.patch("/api/settings/ai", json={"temperature": 9}).status_code == 422
    assert client.patch("/api/settings/general", json={"timezone": "Mars/Base"}).status_code == 422
    assert client.patch("/api/settings/general", json={"timezone": "America/New_York"}).json()["timezone"] == "America/New_York"



def test_timezone_follows_the_mac_until_picked_by_hand(client, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    g = client.get("/api/settings").json()["general"]
    assert g["auto_timezone"] is True and g["timezone"] == "Asia/Tokyo"
    monkeypatch.setenv("TZ", "Europe/Paris")                      # the Mac moved: follows without a save
    assert client.get("/api/settings").json()["general"]["timezone"] == "Europe/Paris"
    from app.services.common import user_tz
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        assert str(user_tz(db)) == "Europe/Paris"
    client.patch("/api/settings/general", json={"user_name": "Aru"})      # other changes keep it automatic
    assert client.get("/api/settings").json()["general"]["auto_timezone"] is True
    g = client.patch("/api/settings/general", json={"timezone": "America/Denver"}).json()
    assert g["auto_timezone"] is False and g["timezone"] == "America/Denver"
    monkeypatch.setenv("TZ", "Asia/Tokyo")                        # manual zone stays put
    assert client.get("/api/settings").json()["general"]["timezone"] == "America/Denver"
    g = client.patch("/api/settings/general", json={"auto_timezone": True}).json()
    assert g["auto_timezone"] is True and g["timezone"] == "Asia/Tokyo"
    g = client.patch("/api/settings/general", json={"timezone": "America/Denver", "auto_timezone": True}).json()
    assert g["timezone"] == "Asia/Tokyo"                          # automatic wins when both are sent

def test_ai_status(client):
    assert client.get("/api/ai/status").json()["model_available"] is True
    assert not hasattr(client.app.state.llm, "unloaded")
    client.patch("/api/settings/ai", json={"temperature": 0.3})          # same model: nothing unloaded
    assert not hasattr(client.app.state.llm, "unloaded")
    client.patch("/api/settings/ai", json={"model": "missing:1b"})
    assert client.app.state.llm.unloaded == "qwen3.5:9b"                 # the old model is freed
    st = client.get("/api/ai/status").json()
    assert st["reachable"] and not st["model_available"] and "isn't installed" in st["error"]
    client.app.state.llm.fail = "Ollama isn't reachable"
    assert client.get("/api/ai/status").json()["reachable"] is False


def test_models_read_from_disk_when_off(tmp_path):
    from app.api.ai import _installed_on_disk
    lib = tmp_path / "manifests" / "registry.ollama.ai" / "library"
    (lib / "qwen3.5").mkdir(parents=True)
    (lib / "nomic-embed-text").mkdir()
    (lib / "qwen3.5" / "4b").write_text('{"layers":[{"size":3},{"size":4}]}')
    (lib / "nomic-embed-text" / "latest").write_text('{"layers":[{"size":1}]}')
    got = _installed_on_disk("http://127.0.0.1:11434", tmp_path)
    assert {m["name"]: (m["size_bytes"], m["chat"]) for m in got} == {"qwen3.5:4b": (7, True),
                                                                       "nomic-embed-text:latest": (1, False)}
    assert _installed_on_disk("http://10.0.0.5:11434", tmp_path) == []   # another computer: not readable here


def test_model_list_while_off_and_load(client):
    llm = client.app.state.llm
    assert client.get("/api/ai/status").json()["loaded"] == []
    names = [m["name"] for m in client.get("/api/ai/models").json()]
    llm.fail = "Ollama isn't reachable"
    assert [m["name"] for m in client.get("/api/ai/models").json()] == names   # remembered while Ollama is off
    assert client.post("/api/ai/load").status_code == 503
    llm.fail = None
    st = client.post("/api/ai/load").json()
    assert st["loaded"] == ["qwen3.5:9b"] and st["model_available"]


# ---------- chat ----------

def _events(r):
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def test_chat_stream_and_history(client):
    conv = client.post("/api/conversations", json={}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "Plan my study day please"})
    first_sent = client.app.state.llm.last_messages[-1]["content"]
    ev = _events(r)
    assert [e["type"] for e in ev] == ["start", "delta", "delta", "done"]
    assert ev[0]["title"] == "Plan my study day please"

    detail = client.get(f"/api/conversations/{conv['id']}").json()
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [
        ("user", "Plan my study day please"), ("assistant", "Hello, world")]

    # system prompt carries the date and the honesty rule; history is sent on the next turn
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "next"})
    sent = client.app.state.llm.last_messages
    assert sent[0]["role"] == "system" and "Today:" in sent[0]["content"] and "tomorrow = " in sent[0]["content"]
    assert "it is now" in sent[-1]["content"]  # the time is in the note on the newest message (prompt stays reusable)
    assert "Never say something was done" in sent[0]["content"]
    # earlier messages are replayed exactly as they were first sent (note included), so the start of the prompt
    # repeats and Ollama can reuse it; people never see the note (the conversation above shows it without)
    assert [m["content"] for m in sent[1:-1]] == [first_sent, "Hello, world"]
    assert sent[-1]["content"].startswith("next\n\n[Note from the app")


def test_chat_error_is_reported_not_saved(client):
    conv = client.post("/api/conversations", json={}).json()
    client.app.state.llm.fail = "Ollama isn't reachable at http://127.0.0.1:11434."
    ev = _events(client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi"}))
    assert ev[-1] == {"type": "error", "message": "Ollama isn't reachable at http://127.0.0.1:11434."}
    roles = [m["role"] for m in client.get(f"/api/conversations/{conv['id']}").json()["messages"]]
    assert roles == ["user"]


def test_conversation_rename_delete(client):
    conv = client.post("/api/conversations", json={"title": "A"}).json()
    assert client.patch(f"/api/conversations/{conv['id']}", json={"title": "Finance"}).json()["title"] == "Finance"
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi"})
    assert client.delete(f"/api/conversations/{conv['id']}").status_code == 204
    assert client.get("/api/conversations").json() == []


def test_logs_never_contain_query_strings_or_content(client, tmp_path):
    client.get("/api/tasks", params={"q": "secret-search-term"})
    client.post("/api/tasks", json={"title": "private-title"})
    log = (tmp_path / "logs" / "backend.log").read_text()
    assert "/api/tasks" in log
    assert "secret-search-term" not in log and "private-title" not in log


def test_user_name_setting_and_prompt(client):
    assert client.get("/api/settings").json()["general"]["user_name"] is None
    conv = client.post("/api/conversations", json={}).json()["id"]
    client.post(f"/api/conversations/{conv}/messages", json={"content": "hi"})
    assert "don't guess one" in client.app.state.llm.last_messages[0]["content"]

    assert client.patch("/api/settings/general", json={"user_name": "  Aru   B  "}).json()["user_name"] == "Aru B"
    client.post(f"/api/conversations/{conv}/messages", json={"content": "hi again"})
    assert "Always call them Aru B" in client.app.state.llm.last_messages[0]["content"]

    # changing it applies to the very next message, even in the same conversation
    client.patch("/api/settings/general", json={"user_name": "Aru"})
    client.post(f"/api/conversations/{conv}/messages", json={"content": "and now?"})
    prompt = client.app.state.llm.last_messages[0]["content"]
    assert "Always call them Aru (" in prompt and "Aru B" not in prompt
    assert client.app.state.llm.last_messages[-1]["content"].endswith("address the user as Aru.]")
    # the note is never saved into the conversation
    saved = [m["content"] for m in client.get(f"/api/conversations/{conv}").json()["messages"] if m["role"] == "user"]
    assert saved == ["hi", "hi again", "and now?"]

    assert client.patch("/api/settings/general", json={"user_name": "x" * 51}).status_code == 422
    assert client.patch("/api/settings/general", json={"user_name": "   "}).json()["user_name"] is None  # cleared
    assert client.patch("/api/settings/general", json={"timezone": "UTC"}).json()["user_name"] is None
