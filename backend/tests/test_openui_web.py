"""The React web app's chat API (/api/openui-web): restStorage threads, Chat Completions streaming, pending actions."""

import json

PROGRAM = 'root = Stack([t])\nt = TextContent("Hi", "large-heavy")'


def chunks(r):
    out = []
    for line in r.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            out.append(json.loads(line[6:]))
    return out


def text_of(r):
    return "".join(c["choices"][0]["delta"].get("content", "") for c in chunks(r) if "choices" in c)


def new_thread(c, first="Hello there"):
    r = c.post("/api/openui-web/threads/create", json={"messages": [{"role": "user", "content": first}]})
    assert r.status_code == 200
    return r.json()


def test_needs_token(client):
    from fastapi.testclient import TestClient
    bare = TestClient(client.app)
    assert bare.get("/api/openui-web/threads/get").status_code == 401


def test_thread_lifecycle(client):
    t = new_thread(client, "Plan my week please")
    assert t["title"] == "Plan my week please" and t["id"].isdigit() and t["createdAt"]
    assert [x["id"] for x in client.get("/api/openui-web/threads/get").json()["threads"]] == [t["id"]]
    assert client.patch(f"/api/openui-web/threads/update/{t['id']}", json={"title": "Week"}).json()["title"] == "Week"
    assert client.delete(f"/api/openui-web/threads/delete/{t['id']}").status_code == 204
    assert client.get(f"/api/openui-web/threads/get/{t['id']}").status_code == 404


def test_chat_streams_openai_chunks_and_saves_turn(client):
    t = new_thread(client)
    client.app.state.llm.reply = [PROGRAM[:10], PROGRAM[10:]]
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.text.rstrip().endswith("data: [DONE]")
    assert text_of(r).rstrip("\n") == PROGRAM
    msgs = client.get(f"/api/openui-web/threads/get/{t['id']}").json()
    assert [(m["role"], m["content"]) for m in msgs] == [("user", "Hi"), ("assistant", PROGRAM)]


def test_web_prompt_replaces_native_dialect(client):
    t = new_thread(client)
    client.app.state.llm.reply = [PROGRAM]
    client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    system = client.app.state.llm.last_messages[0]["content"]
    assert "openui-lang" in system and "Never invent tasks" in system
    assert "realistic/plausible" not in system


def test_old_markdown_replies_are_shown_as_markdown(client):
    conv = client.post("/api/conversations", json={}).json()["id"]
    client.app.state.llm.reply = ["**Done.** You have 2 tasks."]
    client.post(f"/api/conversations/{conv}/messages", json={"content": "Hi"})
    msgs = client.get(f"/api/openui-web/threads/get/{conv}").json()
    assert msgs[1]["content"].startswith("root = Stack([md])\nmd = MarkDownRenderer(")
    assert "You have 2 tasks." in msgs[1]["content"]


def test_model_error_is_an_error_chunk(client):
    t = new_thread(client)
    client.app.state.llm.fail = "connection refused"
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    errors = [c["error"] for c in chunks(r) if "error" in c]
    assert errors and "connection refused" in errors[0]["message"] and "try again" in errors[0]["message"]


def test_empty_message_rejected(client):
    t = new_thread(client)
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": " "}]})
    assert r.status_code == 422


def test_pending_actions_listed_until_confirmed(client):
    t = new_thread(client)
    client.app.state.llm.script = [[("create_task", {"title": "Buy milk"})], PROGRAM]
    client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Add buy milk"}]})
    pending = client.get("/api/openui-web/actions/pending").json()
    assert len(pending) == 1 and pending[0]["tool"] == "create_task" and pending[0]["conversation_id"] == int(t["id"])
    assert client.post(f"/api/actions/{pending[0]['id']}/confirm").status_code == 200
    assert client.get("/api/openui-web/actions/pending").json() == []
    assert any(x["title"] == "Buy milk" for x in client.get("/api/tasks").json())


def test_dropped_model_connection_ends_with_error_chunk(client):
    t = new_thread(client)

    async def broken(messages, opts, tools=None):
        raise RuntimeError("Server disconnected")
        yield  # pragma: no cover  (makes this an async generator)

    client.app.state.llm.stream_chat = broken
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    errors = [c["error"] for c in chunks(r) if "error" in c]
    assert errors and errors[0]["type"] == "local_ai_error"


def test_plain_text_reply_is_sent_as_a_drawable_program(client):
    t = new_thread(client)
    client.app.state.llm.reply = ["You have ", "no habits yet."]
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    assert text_of(r) == 'root = Stack([md])\nmd = MarkDownRenderer("You have no habits yet.")'


def test_too_many_tool_steps_still_shows_a_message(client):
    t = new_thread(client)
    client.app.state.llm.script = [[("get_tasks", {})]] * 10
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    text = text_of(r)
    assert text.startswith("root = Stack([md])") and "too many tool steps" in text


def test_ready_made_charts_are_made_web_safe():
    from app.services.openui.web import web_charts
    native = ('Charts in an openui-lang block (copy these lines, add them to root = Stack([...])):\n'
              'tasks = BarChart(["Mon"], [Series("Tasks done", [2])], "grouped", "Day", "Tasks")\n'
              'time = PieChart(["Study"], [1.5], "Hours by category")')
    out = web_charts(native)
    assert 'tasks = BarChart(["Mon"], [Series("Tasks done", [2])], "grouped", "Day", "Tasks")' in out
    assert 'time = PieChart(["Study"], [1.5])' in out and "Hours by category" not in out


def test_habit_tool_offers_a_chart_to_the_web_model(client):
    client.post("/api/habits", json={"name": "Read", "frequency": "daily"})
    t = new_thread(client)
    client.app.state.llm.script = [[("get_habit_progress", {})], PROGRAM]
    client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Habits?"}]})
    tool_msg = next(m for m in client.app.state.llm.last_messages if m["role"] == "tool")
    assert 'habits = BarChart(["Read"], [Series("Done in the last 30 days (%)"' in json.loads(tool_msg["content"])["show_as"]


def test_web_model_must_answer_after_a_few_lookups(client):
    t = new_thread(client)
    client.app.state.llm.script = [[("get_tasks", {})], [("get_tasks", {})], [("get_tasks", {})], PROGRAM]
    tools_seen = []
    real = client.app.state.llm.stream_chat

    async def spy(messages, opts, tools=None):
        tools_seen.append(tools is not None)
        async for c in real(messages, opts, tools):
            yield c

    client.app.state.llm.stream_chat = spy
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    assert tools_seen == [True, True, True, False]
    assert text_of(r).rstrip("\n") == PROGRAM
    assert "Do not call any more tools" in client.app.state.llm.last_messages[-1]["content"]


FENCED = ('```openui-lang\nroot = Stack([t, l], direction: "column", gap: "m")\nt = TextContent("Today")\n'
          'l = ListBlock(items: [ListItem("Call: Sam", subtitle: "9:00", action: @ToAssistant("Call"))])\n'
          'h = InlineHeader("Habits", "4')


def test_fenced_named_and_cut_off_reply_is_tidied(client):
    t = new_thread(client)
    client.app.state.llm.reply = [FENCED[i:i + 7] for i in range(0, len(FENCED), 7)]
    r = client.post("/api/openui-web/chat", json={"threadId": t["id"], "messages": [{"role": "user", "content": "Hi"}]})
    want = ('root = Stack([t, l], "column", "m")\nt = TextContent("Today")\n'
            'l = ListBlock([ListItem("Call: Sam", "9:00", null, null, @ToAssistant("Call"))])\n')
    assert text_of(r) == want
    msgs = client.get(f"/api/openui-web/threads/get/{t['id']}").json()
    assert msgs[-1]["content"] == want.rstrip("\n")


def test_positional_leaves_valid_programs_alone():
    from app.services.openui.web import clean
    prog = 'root = Stack([a])\na = $x == "" ? Card([Tag("a: b", null, "sm")]) : null\n$x = ""'
    assert clean(prog) == prog


def test_web_chat_has_room_for_a_full_page():
    from app.api.openui_web import WEB_MAX_TOKENS
    assert WEB_MAX_TOKENS >= 4096
