"""Interactive replies on Telegram (phase 4): text versions of cards, pictures drawn by the Mac app, delivery."""

import asyncio
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.db.session import SessionLocal
from app.services import assistant as svc
from app.services.openui import library
from app.services.openui import text as ou_text

UTC = timezone.utc
PNG = b"\x89PNG\r\n\x1a\n"


class FakeBot:
    def __init__(self):
        self.sent, self.photos = [], []

    async def send_owner(self, text, buttons=None):
        self.sent.append(text)
        return True

    async def send_owner_photo(self, png, caption=None):
        self.photos.append(png)
        return True

    async def aclose(self):
        pass


@pytest.fixture
def c(client):
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    svc.OUTBOX.drain()
    client.app.state.telegram = client.bot = FakeBot()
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


def test_chat_reply_for_telegram_keeps_text_and_collects_trees(c):
    reply = ('Here you go:\n```openui-lang\nroot = Stack([l])\nl = Checklist("Trip", ["Map"])\n```\nEnjoy!\n'
             '```openui-lang\nroot = Stack([TaskCard(999)])\n```')
    with SessionLocal() as db:
        text, trees = ou_text.for_telegram(db, reply)
    assert text == "Here you go:\n\n**Trip**\n☐ Map\n\nEnjoy!"  # the block that can't be drawn is left out
    assert len(trees) == 1 and ou_text.merge(trees)["children"][0]["type"] == "Checklist"


def test_no_renderer_means_no_picture(monkeypatch):
    monkeypatch.delenv("SUDOAI_RENDERER", raising=False)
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
    monkeypatch.setenv("SUDOAI_RENDERER", str(exe))
    t = tree(c, 'root = Stack([Checklist("Trip", ["Map", "Water"]), BarChart(["a", "b"], [1, 2])])')
    with SessionLocal() as db:
        req = ou_text.picture_request(db, t, "Your day")
    png = asyncio.run(ou_text.render_png(req))
    assert png and png.startswith(PNG) and len(png) > 5000


def test_briefing_and_report_pictures_are_sent_after_the_text(c, monkeypatch):
    async def fake_png(request):
        assert request["tree"]["type"] == "Stack" and request["timezone"] == "UTC"
        return PNG + b"picture"
    monkeypatch.setattr(ou_text, "render_png", fake_png)
    now = datetime.now(UTC)
    c.post("/api/tasks", json={"title": "Pay rent", "due_at": (now - timedelta(hours=1)).isoformat()})
    c.post("/api/events", json={"title": "Gym", "start_at": (now + timedelta(minutes=30)).isoformat(),
                                "end_at": (now + timedelta(minutes=90)).isoformat()})
    with SessionLocal() as db:
        pic = svc.briefing_picture(db, now.date(), evening=False)
    types = [n["type"] for n in pic["children"]]
    assert "EventCard" in types and "TaskCard" in types
    with SessionLocal() as db:
        svc.deliver(db, "briefing_morning", "k1", "Good morning", "Your day.\n```openui-lang\nroot = Stack([])\n```",
                    picture=pic)
    assert asyncio.run(svc.flush_telegram(c.app.state)) == 1
    assert c.bot.sent == ["<b>Good morning</b>\nYour day."]  # never the card code
    assert c.bot.photos == [PNG + b"picture"]
    # switched off in Settings → Daily Assistant: text only
    c.put("/api/assistant/settings", json={**c.get("/api/assistant/settings").json()["settings"],
                                           "telegram_pictures": False})
    with SessionLocal() as db:
        svc.deliver(db, "briefing_evening", "k2", "Good evening", "Done.", picture=pic)
    asyncio.run(svc.flush_telegram(c.app.state))
    assert len(c.bot.photos) == 1 and c.bot.sent[-1] == "<b>Good evening</b>\nDone."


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


def test_with_a_picture_the_text_skips_charts_and_tables(c):
    t = c.post("/api/tasks", json={"title": "Pay rent"}).json()
    reply = (f'Your week:\n```openui-lang\nroot = Stack([h, b, tb, t])\nh = TextContent("Week", "large")\n'
             f'b = BarChart(["Mon"], [1])\ntb = Table([Col("Day", ["Mon"])])\nt = TaskCard({t["id"]})\n```\nNice!')
    with SessionLocal() as db:
        full, _ = ou_text.for_telegram(db, reply)
        short, trees = ou_text.for_telegram(db, reply, picture=True)
    assert "📊" in full and "| Day |" in full
    assert short == "Your week:\n\n**Week**\n☐ **Pay rent**\n\nNice!" and len(trees) == 1
    only_charts = 'Here:\n```openui-lang\nroot = Stack([TextContent("Week", "large"), BarChart(["Mon"], [1])])\n```'
    with SessionLocal() as db:
        assert ou_text.for_telegram(db, only_charts, picture=True)[0] == "Here:"


def test_a_broken_chart_block_still_gets_the_real_charts(c):
    llm = c.app.state.llm
    llm.script = [[("get_weekly_report", {})],
                  'Here:\n```openui-lang\nroot = Stack([x])\nx = BarChart(["Mon"], [Series("A", ["oops"])])\n```']
    conv = c.post("/api/conversations", json={}).json()
    with c.stream("POST", f"/api/conversations/{conv['id']}/messages", json={"content": "chart of my week"}) as r:
        "".join(r.iter_text())
    saved = c.get(f"/api/conversations/{conv['id']}").json()["messages"][-1]["content"]
    assert saved.count("```openui-lang") == 2 and "Tasks done" in saved
