"""OpenUI pages and AI dashboards: live data tools, page-only actions, and dashboards the model writes once."""

import json
from pathlib import Path

from app.services.openui import dashboards, page_data

WEB_TOOLS = Path(__file__).parents[2] / "web" / "src" / "lib" / "data-tools.json"


def data(c, name, **args):
    return c.post(f"/api/openui-web/data/{name}", json=args)


def test_tool_lists_match_the_web_app():
    listed = {t["name"]: t for t in json.loads(WEB_TOOLS.read_text())}
    assert set(listed) == set(page_data.READS) | set(page_data.WRITES)
    assert set(dashboards.tools()) == set(listed)
    for name in page_data.READS:
        assert listed[name]["annotations"]["readOnlyHint"] is True
    assert not set(page_data.PAGE_ACTIONS) & set(listed)  # edit/delete never reach AI dashboards
    assert not any("delete" in n for n in listed)


def test_reads_return_the_documented_fields(client):
    client.post("/api/habits", json={"name": "Read", "frequency": "daily"})
    client.post("/api/goals", json={"title": "Run 5k", "progress": 0.4})
    client.post("/api/tasks", json={"title": "Essay"})
    listed = {t["name"]: t for t in json.loads(WEB_TOOLS.read_text())}
    for name in page_data.READS:
        r = data(client, name)
        assert r.status_code == 200, (name, r.text)
        assert set(r.json()) == set(listed[name]["outputSchema"]["example"]), name
    assert data(client, "open_tasks", view="all", limit="x").json()["tasks"][0]["title"] == "Essay"  # lenient args


def test_writes_tick_habits_progress_goals_and_tasks(client):
    h = client.post("/api/habits", json={"name": "Read", "frequency": "daily"}).json()
    g = client.post("/api/goals", json={"title": "Run 5k"}).json()
    t = client.post("/api/tasks", json={"title": "Essay"}).json()
    assert data(client, "toggle_habit", id=h["id"]).json()["ok"]
    assert data(client, "habits_today").json()["done"] == 1
    data(client, "toggle_habit", id=h["id"])
    assert data(client, "habits_today").json()["done"] == 0
    assert data(client, "set_goal_progress", id=g["id"], percent=150).json()["percent"] == 100
    assert data(client, "goals").json()["completed_count"] == 1
    data(client, "complete_task", id=t["id"])
    assert data(client, "tasks_overview").json()["open_total"] == 0
    assert data(client, "add_goal", title="Read 20 books", target_date="2027-01-01").json()["ok"]
    assert data(client, "add_goal", title="x", target_date="soon").status_code == 422
    assert data(client, "toggle_habit", id=999).status_code == 422
    assert data(client, "no_such_tool").status_code == 404


def test_page_actions_edit_and_delete_goals_only_on_their_own_route(client):
    g = client.post("/api/goals", json={"title": "Run 5k"}).json()
    assert client.post("/api/openui-web/data/delete_goal", json={"id": g["id"]}).status_code == 404
    r = client.post("/api/openui-web/page-actions/update_goal",
                    json={"id": g["id"], "title": "Run 10k", "description": "", "target_date": "2027-03-01"})
    assert r.json()["title"] == "Run 10k"
    assert client.post("/api/openui-web/page-actions/delete_goal", json={"id": g["id"]}).status_code == 200
    assert client.post("/api/openui-web/page-actions/delete_goal", json={"id": g["id"]}).status_code == 404
    assert client.get("/api/goals").json() == []


def test_check_loads_missing_data_and_reports_the_rest():
    program = ('root = Stack([c, l])\nc = BarChart(tasks_done_by_day.labels, [Series("Done", tasks_done_by_day.done)])\n'
               'l = TextContent("" + habits.rows)\nx = TextContent("" + goals.rows)\ngoals = Query("goals", {}, {})')
    fixed, errors = dashboards.check(program)
    assert 'tasks_done_by_day = Query("tasks_done_by_day"' in fixed
    assert any("`habits` is used but never defined" in e for e in errors)
    assert any("`goals.rows` doesn't exist" in e for e in errors)
    ok, none = dashboards.check('root = Stack([t])\nt = TextContent("" + tasksOverview.overdue)')
    assert none == [] and 'tasksOverview = Query("tasks_overview"' in ok


def test_dashboard_is_written_repaired_and_saved(client):
    llm = client.app.state.llm
    llm.script = ['```openui-lang\nroot = Stack([t])\nt = TextContent("" + habits.done)\n```',
                  'root = Stack([t])\nhabitsToday = Query("habits_today", {}, {done: 0})\nt = TextContent("" + habitsToday.done)']
    r = client.post("/api/openui-web/dashboards", json={"title": "Habits", "request": "how many habits I did today"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["title"] == "Habits" and "habitsToday.done" in d["program"] and "```" not in d["program"]
    assert [x["id"] for x in client.get("/api/openui-web/dashboards").json()["dashboards"]] == [d["id"]]
    assert client.get(f"/api/openui-web/dashboards/{d['id']}").json()["program"] == d["program"]
    assert client.patch(f"/api/openui-web/dashboards/{d['id']}", json={"title": "Mine"}).json()["title"] == "Mine"
    assert client.delete(f"/api/openui-web/dashboards/{d['id']}").status_code == 204
    assert client.get(f"/api/openui-web/dashboards/{d['id']}").status_code == 404


def test_dashboard_refuses_when_the_model_writes_no_program(client):
    client.app.state.llm.script = ["Sorry, I can't help with that."]
    r = client.post("/api/openui-web/dashboards", json={"request": "my week"})
    assert r.status_code == 422 and "didn't write a dashboard" in r.json()["detail"]
    assert client.get("/api/openui-web/dashboards").json()["dashboards"] == []
