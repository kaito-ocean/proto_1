"""Interactive replies on Telegram (phase 4): text versions of cards, pictures drawn by the Mac app.
How they are combined and sent: test_telegram_delivery.py."""

import asyncio
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.db.session import SessionLocal
from app.services.openui import library
from app.services.openui import text as ou_text

UTC = timezone.utc
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    return client


def tree(c, source):
    with SessionLocal() as db:
        r = library.render(db, source)
    assert r["ok"], r["errors"]
    return r["tree"]


def test_cards_tables_and_charts_as_telegram_text(c):
    due = (datetime.now(UTC) + timedelta(hours=2)).replace(microsecond=0)
    t = c.post("/api/tasks", json={"title": "Pay rent", "priority": "urgent", "due_at": due.isoformat()}).json()
    md = ou_text.to_markdown(tree(c, f'''root = Stack([h, t, l, tb, b, p, btn])
h = TextContent("Today", "large")
t = TaskCard({t["id"]})
l = Checklist("Packing", ["Shoes", "Towel"])
tb = Table([Col("Option", ["Bus", "Bike"]), Col("Minutes", [35, 20], "number")])
b = BarChart(["Mon", "Tue"], [Series("Hours", [2, 3.5])])
p = PieChart(["Study", "Gym"], [3, 1], "Hours")
btn = Buttons([Button("Plan", @ToAssistant("plan"))])'''), ZoneInfo("UTC"))
    lines = md.split("\n")
    assert lines[0] == "**Today**"
    assert lines[1].startswith("☐ **Pay rent** — ") and lines[1].endswith(" · Urgent") and due.strftime("%H:%M") in lines[1]
    assert lines[2:5] == ["**Packing**", "☐ Shoes", "☐ Towel"]
    assert lines[5:8] == ["| Option | Minutes |", "| Bus | 35 |", "| Bike | 20 |"]
    assert lines[8] == "📊 Hours: Mon 2, Tue 3.5"
    assert lines[9:] == ["**Hours**", "• Study: 3 (75%)", "• Gym: 1 (25%)"]  # the button isn't there


def test_no_renderer_means_no_picture(monkeypatch):
    monkeypatch.delenv("PROTO_1_RENDERER", raising=False)
    assert asyncio.run(ou_text.render_png({"tree": {}})) is None


def _built_app() -> Path | None:
    macos = Path(__file__).resolve().parents[2] / "macos"
    try:
        out = subprocess.run(["swift", "build", "--show-bin-path"], cwd=macos, capture_output=True, text=True,
                             timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    exe = Path(out) / "PersonalAssistant"
    return exe if out and exe.exists() else None


def test_the_mac_app_draws_the_picture(c, monkeypatch):
    exe = _built_app()
    if exe is None:
        pytest.skip("the Mac app isn't built (swift build)")
    monkeypatch.setenv("PROTO_1_RENDERER", str(exe))
    t = tree(c, 'root = Stack([Checklist("Trip", ["Map", "Water"]), BarChart(["a", "b"], [1, 2])])')
    with SessionLocal() as db:
        req = ou_text.picture_request(db, t, "Your day")
    png = asyncio.run(ou_text.render_png(req))
    assert png and png.startswith(PNG) and len(png) > 5000


def test_telegram_tables_are_aligned():
    from app.channels.telegram.format import md_to_html
    out = md_to_html("Week:\n| Day | **Tasks** |\n|---|---|\n| Mon | 2 |\n| Tue | 13 |\n```\nx\n```")
    assert out == ("Week:\n<pre>Day  Tasks\n───  ─────\nMon      2\nTue     13</pre>\n<pre>x</pre>")


def test_asked_for_a_chart_gets_the_real_charts(c):
    """Seen on Telegram: "Show me chart of my week" answered with a text table and no picture."""
    llm = c.app.state.llm
    llm.script = [[("get_weekly_report", {})], "Here's your week:\n| Day | Done |\n|---|---|\n| Mon | 2 |"]
    conv = c.post("/api/conversations", json={}).json()
    with c.stream("POST", f"/api/conversations/{conv['id']}/messages", json={"content": "Show me chart of my week"}) as r:
        body = "".join(r.iter_text())
    assert "```openui-lang" in body and "BarChart" in body
    saved = c.get(f"/api/conversations/{conv['id']}").json()["messages"][-1]["content"]
    from app.services.openui import lang
    ui = [s for k, s in lang.split_reply(saved) if k == "ui"]
    assert len(ui) == 1 and render_ok(c, ui[0])
    # not asked for a chart: left as the model wrote it
    llm.script = [[("get_weekly_report", {})], "7 tasks done."]
    conv = c.post("/api/conversations", json={}).json()
    with c.stream("POST", f"/api/conversations/{conv['id']}/messages", json={"content": "How was my week?"}) as r:
        assert "openui" not in "".join(r.iter_text())


def render_ok(c, src):
    return c.post("/api/openui/render", json={"source": src}).json()["ok"]


def test_a_broken_chart_block_still_gets_the_real_charts(c):
    llm = c.app.state.llm
    llm.script = [[("get_weekly_report", {})],
                  'Here:\n```openui-lang\nroot = Stack([x])\nx = BarChart(["Mon"], [Series("A", ["oops"])])\n```']
    conv = c.post("/api/conversations", json={}).json()
    with c.stream("POST", f"/api/conversations/{conv['id']}/messages", json={"content": "chart of my week"}) as r:
        "".join(r.iter_text())
    saved = c.get(f"/api/conversations/{conv['id']}").json()["messages"][-1]["content"]
    assert saved.count("```openui-lang") == 2 and "Tasks done" in saved
