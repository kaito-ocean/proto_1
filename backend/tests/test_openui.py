"""OpenUI Lang (interactive replies): parsing, checking against proto_1's library, real data, and actions."""

from datetime import datetime, timedelta, timezone

import pytest

from app.ai.prompts import system_prompt
from app.db.models import Message
from app.db.session import SessionLocal
from app.services.openui import lang, library

UTC = timezone.utc


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    return client


def render(c, source):
    r = c.post("/api/openui/render", json={"source": source})
    assert r.status_code == 200
    return r.json()


def test_reply_is_split_into_text_and_ui():
    text = "Here you go:\n```openui-lang\nroot = Stack([a])\na = TextContent(\"Hi\")\n```\nAnything else?"
    assert [k for k, _ in lang.split_reply(text)] == ["text", "ui", "text"]
    # still streaming: an unclosed block is UI too (the app shows a placeholder until it closes)
    parts = lang.split_reply("Plan:\n```openui-lang\nroot = Stack([a])")
    assert parts[-1] == ("ui", "root = Stack([a])")
    assert lang.split_reply("No UI here.") == [("text", "No UI here.")]


def test_parser_handles_the_spec_examples():
    p = lang.parse('root = Stack([title, btns])  // comment\n'
                   'title = TextContent("Sign \\"up\\"", "large-heavy")\n'
                   'btns = Buttons([Button("Go", Action([@ToAssistant("go"), @OpenUrl("https://x.y")]), "primary")],\n'
                   '  "row")\n'
                   'n = Card([x], null)\n')
    assert p.order == ["root", "title", "btns", "n"] and not p.errors
    assert p.statements["title"].args == ['Sign "up"', "large-heavy"]


def test_unsupported_features_are_errors_not_guesses():
    p = lang.parse('$days = "7"\nq = Query("x", {}, {})\nt = TextContent(data.rows)\nok = TextContent("fine")')
    assert list(p.statements) == ["ok"] and len(p.errors) == 3


def test_task_cards_use_real_data_and_drop_unknown_ids(c):
    t = c.post("/api/tasks", json={"title": "Pay rent", "priority": "high"}).json()
    r = render(c, f'root = Stack([h, a, b])\nh = TextContent("Due", "large-heavy")\na = TaskCard({t["id"]})\n'
                  'b = TaskCard(999)')
    assert r["ok"] and [n["type"] for n in r["tree"]["children"]] == ["TextContent", "TaskCard"]
    task = r["tree"]["children"][1]["props"]["task"]
    assert task["title"] == "Pay rent" and task["priority"] == "high"
    assert any("no task with id 999" in e for e in r["errors"])


def test_event_cards_and_checklists(c):
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=2)
    ev = c.post("/api/events", json={"title": "Gym", "start_at": start.isoformat(),
                                     "end_at": (start + timedelta(hours=1)).isoformat()}).json()
    r = render(c, f'root = Stack([e, plan])\ne = EventCard("event-{ev["id"]}")\n'
                  'plan = Checklist("Evening", ["Read", "Stretch", {text: "Pack bag"}])')
    assert r["ok"], r["errors"]
    e, plan = r["tree"]["children"]
    assert e["props"]["event"]["title"] == "Gym"
    assert plan["props"] == {"title": "Evening", "items": ["Read", "Stretch", "Pack bag"]}


def test_actions_are_checked_and_data_changes_ask_first(c):
    t = c.post("/api/tasks", json={"title": "Pay rent"}).json()
    r = render(c, f'root = Stack([b])\nb = Buttons([done, ask, link, bad, add])\n'
                  f'done = Button("Done", @CompleteTask({t["id"]}), "primary")\n'
                  'ask = Button("Plan", @ToAssistant("Plan my evening"))\n'
                  'link = Button("Docs", @OpenUrl("javascript:alert(1)"))\n'
                  'bad = Button("Hack", @DeleteEverything())\n'
                  'add = Button("Add", @AddTask("Call mom", "2026-12-06T18:00"))')
    labels = {b["props"]["label"]: b["props"]["action"] for b in r["tree"]["children"][0]["children"]}
    assert set(labels) == {"Done", "Plan", "Add"}
    assert labels["Done"][0]["confirm"] == "Mark “Pay rent” as done?" and labels["Done"][0]["changes_data"]
    assert labels["Plan"][0] == {"name": "ToAssistant", "args": {"message": "Plan my evening"}, "changes_data": False}
    assert "Call mom" in labels["Add"][0]["confirm"]
    assert any("http(s)" in e for e in r["errors"]) and any("DeleteEverything" in e for e in r["errors"])


def test_nothing_valid_means_not_ok(c):
    r = render(c, 'root = Stack([x])\nx = Spaceship("zoom")')
    assert r["ok"] is False and r["tree"] is None and any("Spaceship" in e for e in r["errors"])
    assert render(c, "")["ok"] is False
    assert render(c, "root = Stack([root])")["ok"] is False          # refers to itself: no infinite loop


def test_running_actions(c):
    conv = c.post("/api/conversations", json={}).json()
    t = c.post("/api/tasks", json={"title": "Pay rent"}).json()
    r = c.post("/api/openui/action", json={"name": "CompleteTask", "args": {"taskId": t["id"]},
                                           "conversation_id": conv["id"]}).json()
    assert r["ok"] and r["task"]["status"] == "completed"
    with SessionLocal() as db:
        logged = db.query(Message).filter(Message.conversation_id == conv["id"], Message.tool_name == "ui_action").one()
        assert "Pay rent" in logged.content                          # the AI will know it happened
    r = c.post("/api/openui/action", json={"name": "AddTask", "args": {"title": "Call mom",
                                                                         "due": "2026-12-06T18:00"}}).json()
    assert r["task"]["title"] == "Call mom" and r["task"]["due_at"].startswith("2026-12-06T18:00")
    r = c.post("/api/openui/action", json={"name": "AddTasks", "args": {"titles": ["A", "B", " "]}}).json()
    assert [x["title"] for x in r["tasks"]] == ["A", "B"]
    assert c.post("/api/openui/action", json={"name": "DeleteEverything"}).status_code == 422
    assert c.post("/api/openui/action", json={"name": "CompleteTask", "args": {"taskId": 999}}).status_code == 404
    assert c.post("/api/openui/action", json={"name": "AddTask", "args": {}}).status_code == 422


def test_prompt_only_in_the_mac_app():
    assert "openui-lang" in system_prompt("UTC", openui=True)
    assert "openui-lang" not in system_prompt("UTC")
    assert "TaskCard(taskId)" in library.PROMPT


def test_small_model_slips_are_tolerated(c):
    """Named arguments (not in the spec) are accepted; a Card around task cards doesn't nest boxes."""
    t = c.post("/api/tasks", json={"title": "Pay rent"}).json()
    r = render(c, f'root = Stack([box, note])\nbox = Card(children=[TaskCard({t["id"]})])\n'
                  'note = Card([TextContent(text="Later", size="small")])')
    assert r["ok"] and not r["errors"]
    box, note = r["tree"]["children"]
    assert box["type"] == "Stack" and box["children"][0]["type"] == "TaskCard"
    assert note["type"] == "Card" and note["children"][0]["props"] == {"text": "Later", "size": "small"}
    assert any("no argument 'colour'" in e for e in render(c, 'root = Stack([TextContent("x", colour="red")])')["errors"])


def test_checklist_wording_does_not_trigger_the_change_check():
    from app.ai.agent import needs_nudge
    assert not needs_nudge("I've created a step-by-step plan checklist for you.\n```openui-lang\nroot = Stack([])\n```",
                           proposed_any=False)
    assert needs_nudge("I've added the task to your list.", proposed_any=False)


def test_task_and_schedule_tools_suggest_cards_only_where_they_are_drawn(c):
    import asyncio
    from zoneinfo import ZoneInfo
    from app.ai.tools import GetScheduleArgs, GetTasksArgs, ToolContext, get_schedule, get_tasks
    from app.security.rbac import Principal, Role
    t = c.post("/api/tasks", json={"title": "Pay rent"}).json()
    now = datetime.now(UTC)
    c.post("/api/events", json={"title": "Gym", "start_at": now.isoformat(),
                                "end_at": (now + timedelta(minutes=30)).isoformat()})
    with SessionLocal() as db:
        mac = ToolContext(db=db, tz=ZoneInfo("UTC"))
        assert f'TaskCard({t["id"]})' in asyncio.run(get_tasks(mac, GetTasksArgs()))["show_as"]
        assert 'EventCard("event-' in asyncio.run(get_schedule(mac, GetScheduleArgs()))["show_as"]
        owner_tg = ToolContext(db=db, tz=ZoneInfo("UTC"), principal=Principal(role=Role.SUPER_USER, telegram_user_id=5))
        assert "show_as" in asyncio.run(get_tasks(owner_tg, GetTasksArgs()))  # private chat: text + picture
        group = ToolContext(db=db, tz=ZoneInfo("UTC"),
                            principal=Principal(role=Role.SUPER_USER, telegram_user_id=5, group_chat_id=-100))
        guest = ToolContext(db=db, tz=ZoneInfo("UTC"), principal=Principal(role=Role.READ_ONLY, telegram_user_id=6))
        assert not library.enabled_for(group.principal) and not library.enabled_for(guest.principal)
        assert "show_as" not in asyncio.run(get_tasks(group, GetTasksArgs()))


def test_tables_follow_openui_columns(c):
    r = render(c, 'root = Stack([t])\n'
                  't = Table([Col("Option", ["Bus", "Bike"]), Col("Minutes", [35, 20.0], "number"), '
                  'Col("Cost", ["$2", null])])')
    assert r["ok"] and not r["errors"]
    t = r["tree"]["children"][0]["props"]
    assert t["columns"] == [{"label": "Option", "type": "text"}, {"label": "Minutes", "type": "number"},
                            {"label": "Cost", "type": "text"}]
    assert t["rows"] == [["Bus", "35", "$2"], ["Bike", "20", ""]]
    # uneven columns are padded and reported; a table without Col() is an error
    r = render(c, 'root = Stack([Table([Col("A", [1, 2]), Col("B", [1])])])')
    assert r["ok"] and r["tree"]["children"][0]["props"]["rows"][1] == ["2", ""] and r["errors"]
    assert not render(c, 'root = Stack([Table(["a", "b"])])')["ok"]


def test_charts_check_their_numbers(c):
    r = render(c, 'root = Stack([b, l, p])\n'
                  'b = BarChart(["Mon", "Tue"], [Series("Focus", [2, "3.5"]), {name: "Breaks", values: [1]}], '
                  '"stacked", "Day", "Hours")\n'
                  'l = LineChart(["W1", "W2", "W3"], [4, 5, 6])\n'
                  'p = PieChart(["Study", "Gym"], [6, 2], "Hours")')
    b, l, p = r["tree"]["children"]
    assert b["props"] == {"labels": ["Mon", "Tue"], "variant": "stacked", "xLabel": "Day", "yLabel": "Hours",
                          "series": [{"name": "Focus", "values": [2.0, 3.5]},
                                     {"name": "Breaks", "values": [1.0, None]}]}
    assert any("1 values for 2 labels" in e for e in r["errors"])
    assert l["type"] == "LineChart" and l["props"]["series"] == [{"name": "Value", "values": [4.0, 5.0, 6.0]}]
    assert p["props"] == {"labels": ["Study", "Gym"], "values": [6.0, 2.0], "title": "Hours"}
    bad = render(c, 'root = Stack([PieChart(["a"], [-1]), BarChart(["a"], [Series("x", ["n/a"])])])')
    assert not bad["ok"] and len(bad["errors"]) == 2


def test_weekly_report_offers_ready_charts_with_real_numbers(c):
    import asyncio
    from zoneinfo import ZoneInfo
    from app.ai.tools import ToolContext, WeekArgs, get_weekly_report
    t = c.post("/api/tasks", json={"title": "Pay rent"}).json()
    c.post(f"/api/tasks/{t['id']}/complete", json={})
    with SessionLocal() as db:
        out = asyncio.run(get_weekly_report(ToolContext(db=db, tz=ZoneInfo("UTC")), WeekArgs()))
    src = out["show_as"].split("\n", 1)[1]
    r = render(c, f"root = Stack([tasks])\n{src}")
    assert r["ok"] and not r["errors"]
    series = r["tree"]["children"][0]["props"]["series"][0]
    assert series["name"] == "Tasks done" and sum(series["values"]) == out["tasks_completed"] == 1


def test_plain_text_drops_ui_blocks():
    assert lang.plain_text("Found 3 things.\n```openui-lang\nroot = Stack([])\n```\nMore text") == \
        "Found 3 things.\n\nMore text"
    assert lang.plain_text(None) == ""


def test_weekly_agent_report_has_charts_and_due_task_cards(c):
    from app.agent import daily, scheduler
    soon = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    t = c.post("/api/tasks", json={"title": "Pay rent", "due_at": soon}).json()
    with SessionLocal() as db:
        src = scheduler.weekly_ui(db, daily.analyze(db, 7))
        parts = lang.split_reply(src)
        assert [k for k, _ in parts] == ["ui"]
        r = library.render(db, parts[0][1])
    assert r["ok"] and not r["errors"]
    types = [n["type"] for n in r["tree"]["children"]]
    assert types[0] == "BarChart" and "TextContent" in types and types[-1] == "TaskCard"
    assert r["tree"]["children"][-1]["props"]["task"]["id"] == t["id"]


def test_agent_prompt_explains_report_ui():
    from app.agent import runner
    assert "finish.findings" in library.AGENT_PROMPT and "show_as" in library.AGENT_PROMPT
    assert "openui_library.AGENT_PROMPT" in open(runner.__file__).read()


def test_inline_card_mentions_become_a_block():
    text = ('Open tasks: TaskCard(3) "Book dentist" (overdue), TaskCard(2) "Renew passport".\n'
            'Gym: EventCard("event-4"). Again TaskCard(3).')
    fixed = lang.repair_inline_cards(text)
    parts = lang.split_reply(fixed)
    assert [k for k, _ in parts] == ["text", "ui"]
    assert "TaskCard" not in parts[0][1] and '"Book dentist"' in parts[0][1]
    prog = lang.parse(parts[1][1])
    assert [c.name for n, c in prog.statements.items() if n != "root"] == ["TaskCard", "TaskCard", "EventCard"]
    only = lang.split_reply(lang.repair_inline_cards("TaskCard(3), TaskCard(2), TaskCard(1)"))
    assert [k for k, _ in only] == ["ui"]
    assert lang.repair_inline_cards("No cards here.") == "No cards here."
    done = "Text\n```openui-lang\nroot = Stack([TaskCard(1)])\n```"
    assert lang.repair_inline_cards(done) == done  # cards already inside a block are left alone


# Seen with qwen3.5 4B: a pie written like a bar chart, the block never closed, tool-call tags after it.
PIE_REPLY = ('Here\'s the donut chart:\n\n```openui-lang\nroot = Stack([pie])\n'
             'pie = PieChart(["Sleep", "Gym"], [Series("Hours", [9.5, 3]), "grouped", "Activity", "Hours"])\n'
             '</parameter>\n</function>\n</tool_call>')


def test_finished_replies_are_tidied():
    tidy = lang.tidy_reply(PIE_REPLY)
    assert "</" not in tidy and tidy.endswith("\n```")
    assert lang.tidy_reply("Plain answer.") == "Plain answer."
    assert lang.tidy_reply("```python\nx = 1\n```") == "```python\nx = 1\n```"


def test_pie_written_like_a_bar_chart_still_draws(c):
    src = lang.split_reply(lang.tidy_reply(PIE_REPLY))[1][1]
    r = render(c, src)
    assert r["ok"] and r["tree"]["children"][0]["props"]["values"] == [9.5, 3.0]


def test_a_forgotten_closing_bracket_loses_nothing(c):
    """Seen on Telegram (qwen3.5): the BarChart line misses its ")" and has its settings inside the series list."""
    src = ('root = Stack([tasks_chart, time_chart])\n\n'
           'tasks_chart = BarChart(["Mon", "Tue"], [Series("Tasks done", [2, 3]), "grouped", "Day", "Tasks"]\n'
           'time_chart = PieChart(["Calendar"], [67.0], "Hours by category")')
    r = render(c, src)
    assert r["ok"] and not r["errors"]
    bar, pie = r["tree"]["children"]
    assert bar["props"]["series"] == [{"name": "Tasks done", "values": [2.0, 3.0]}]
    assert (bar["props"]["variant"], bar["props"]["xLabel"], bar["props"]["yLabel"]) == ("grouped", "Day", "Tasks")
    assert pie["type"] == "PieChart"
    # a call wrapped over lines with named arguments is still one statement
    ok = render(c, 'root = Stack([t])\nt = TextContent(\n  text="Hi",\n  size="large")')
    assert ok["ok"] and ok["tree"]["children"][0]["props"] == {"text": "Hi", "size": "large"}


def test_email_named_calendars_are_labelled_calendar():
    from app.ai.tools import _by_category
    assert _by_category({"someone@example.com": 60, "work@example.org": 30, "workout": 45}) == \
        {"Calendar": 90, "workout": 45}
