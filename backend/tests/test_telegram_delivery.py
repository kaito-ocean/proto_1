"""Telegram delivery: every Push and Reply, through one module (app/channels/telegram/delivery.py).

The chat and the picture drawer are fakes. The rules under test, for every kind of message:
- cards always become text lines; charts and tables become text only when no picture went out;
- the picture is tried only where pictures are allowed and switched on, and is sent after the text;
- a message that can't be sent is dropped (it's still in the bell).
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.agent import notify
from app.channels.telegram import delivery
from app.channels.telegram.client import TelegramError
from app.db.models import Notification
from app.db.session import SessionLocal
from app.services import assistant as svc
from app.services.openui import library
from app.services.openui import text as ou_text

UTC = timezone.utc
PNG = b"\x89PNG\r\n\x1a\npicture"


class FakeChat:
    def __init__(self, fail: bool = False):
        self.sent, self.photos, self.fail = [], [], fail

    async def send(self, html, buttons=None, reply_to=None):
        if self.fail:
            raise TelegramError(403, "blocked")
        self.sent.append((html, buttons, reply_to))

    async def send_photo(self, png, reply_to=None):
        self.photos.append(png)

    def texts(self):
        return [t for t, *_ in self.sent]


class FakeBot:
    def __init__(self, chat: FakeChat | None):
        self.chat = chat

    def owner_chat(self):
        return self.chat

    async def aclose(self):
        pass


class Drawer:
    """Stands in for the Mac app: records what it was asked to draw; returns a picture, or None (failed)."""
    def __init__(self, works: bool = True):
        self.works, self.asked = works, []

    async def __call__(self, request):
        self.asked.append(request)
        return PNG if self.works else None


@pytest.fixture
def env(client, monkeypatch):
    client.patch("/api/settings/general", json={"timezone": "UTC"})
    delivery.OUTBOX.drain()
    client.draw = Drawer()
    monkeypatch.setattr(ou_text, "render_png", client.draw)
    client.chat = FakeChat()
    client.app.state.telegram = FakeBot(client.chat)
    return client


def flush(env):
    return asyncio.run(delivery.flush(env.app.state.telegram))


def week_reply(env) -> str:
    t = env.post("/api/tasks", json={"title": "Pay rent"}).json()
    return ("Your week:\n```openui-lang\nroot = Stack([h, b, t])\nh = TextContent(\"Week\", \"large\")\n"
            f"b = BarChart([\"Mon\", \"Tue\"], [Series(\"Done\", [2, 3])])\nt = TaskCard({t['id']})\n```\nNice!")


def reply(env, text, pictures=True, **kw):
    with SessionLocal() as db:
        out = delivery.prepare(db, text, pictures=pictures)
    return asyncio.run(delivery.send(env.chat, out, **kw))


# ---------- Replies ----------

def test_reply_with_a_picture_keeps_cards_as_text_and_charts_only_in_the_picture(env):
    assert reply(env, week_reply(env))
    assert env.chat.texts() == ["Your week:\n\n<b>Week</b>\n☐ <b>Pay rent</b>\n\nNice!"]
    assert env.chat.photos == [PNG]
    assert env.draw.asked[0]["tree"]["type"] == "Stack" and env.draw.asked[0]["timezone"] == "UTC"


def test_reply_when_drawing_fails_puts_the_chart_numbers_in_the_text(env):
    env.draw.works = False
    reply(env, week_reply(env))
    assert env.chat.texts() == ["Your week:\n\n<b>Week</b>\n📊 Done: Mon 2, Tue 3\n☐ <b>Pay rent</b>\n\nNice!"]
    assert env.chat.photos == []


def test_reply_where_pictures_are_not_allowed_never_draws(env):
    reply(env, week_reply(env), pictures=False)
    assert env.draw.asked == [] and env.chat.photos == []
    assert "📊 Done" in env.chat.texts()[0]


def test_reply_drops_broken_blocks_and_stray_tool_tags(env):
    reply(env, 'Here:\n```openui-lang\nroot = Stack([TaskCard(999)])\n```\n</parameter>\nBye')
    assert env.chat.texts() == ["Here:\n\nBye"] and env.draw.asked == []


def test_long_reply_is_split_with_prefix_reply_to_and_buttons_in_the_right_places(env):
    body = "\n".join(f"Line {i} " + "x" * 80 for i in range(100))
    with SessionLocal() as db:
        out = delivery.prepare(db, body, buttons=[[{"text": "OK", "callback_data": "ok"}]])
    asyncio.run(delivery.send(env.chat, out, reply_to=7, prefix="@ana "))
    assert len(env.chat.sent) == 3
    (first, b1, r1), (_, b2, r2), (_, b3, r3) = env.chat.sent
    assert first.startswith("@ana Line 0") and r1 == 7 and r2 is None and r3 is None
    assert b1 is None and b2 is None and b3 == [[{"text": "OK", "callback_data": "ok"}]]


def test_reply_in_the_bot_goes_through_delivery(env):
    """The owner asks on Telegram; the model answers with a card. (No Mac app here, so no picture.)"""
    from tests.test_telegram import GOOD, OWNER, FakeTelegram, msg
    import httpx
    from app.channels.telegram.bot import TelegramBot
    from app.channels.telegram.client import TelegramClient
    from app.security import rbac
    with SessionLocal() as db:
        rbac.set_owner_id(db, OWNER)
    t = env.post("/api/tasks", json={"title": "Pay rent"}).json()
    env.app.state.llm.reply = [f"Due soon:\n```openui-lang\nroot = Stack([TaskCard({t['id']})])\n```"]
    env.draw.works = False
    fake = FakeTelegram()
    transport = httpx.MockTransport(fake.handler)

    async def go():
        b = TelegramBot(env.app.state, transport=transport)
        b.client = TelegramClient(GOOD, transport)
        b.me = {"id": 1, "is_bot": True, "username": "sudo_test_bot"}
        await b.handle_update(msg(OWNER, "what's due?"))
        await b.client.aclose()
    asyncio.run(go())
    assert fake.texts(OWNER)[-1] == "Due soon:\n\n☐ <b>Pay rent</b>"
    assert len(env.draw.asked) == 1  # tried, failed: the card is still there as text


# ---------- Pushes ----------

def test_assistant_push_text_then_picture(env):
    now = datetime.now(UTC)
    env.post("/api/events", json={"title": "Gym", "start_at": (now + timedelta(minutes=30)).isoformat(),
                                  "end_at": (now + timedelta(minutes=90)).isoformat()})
    with SessionLocal() as db:
        pic = svc.briefing_picture(db, now.date(), evening=False)
        svc.deliver(db, "briefing_morning", "k1", "Good morning", "- Gym at 10:00", picture=pic)
    assert flush(env) == 1
    assert env.chat.texts() == ["<b>Good morning</b>\n• Gym at 10:00"]  # the extra picture never adds text
    assert env.chat.photos == [PNG] and env.draw.asked[0]["title"] == "Good morning"


def test_pictures_switched_off_in_settings(env):
    env.put("/api/assistant/settings", json={**env.get("/api/assistant/settings").json()["settings"],
                                             "telegram_pictures": False})
    with SessionLocal() as db:
        svc.deliver(db, "briefing_evening", "k2", "Good evening", week_reply(env))
    flush(env)
    assert env.draw.asked == [] and env.chat.photos == []
    assert "📊 Done" in env.chat.texts()[0] and "☐ <b>Pay rent</b>" in env.chat.texts()[0]


def test_agent_push_keeps_its_cards_as_text_and_the_bell_stays_plain(env, monkeypatch):
    """Seen before: a "Research finished" Push lost its task cards whenever no picture went out."""
    monkeypatch.setattr(notify, "in_quiet", lambda db, now=None: False)  # the Agent's quiet hours: pass at any hour
    env.draw.works = False
    with SessionLocal() as db:
        notify.send(db, "agent_done", "agent-done:1", "Research finished: Rent", week_reply(env))
        bell = db.query(Notification).filter_by(dedupe_key="agent-done:1").one()
    assert "openui" not in bell.body and bell.body.startswith("Your week:")
    flush(env)
    text = env.chat.texts()[0]
    assert text.startswith("🤖 <b>Research finished: Rent</b>\nYour week:")
    assert "☐ <b>Pay rent</b>" in text and "📊 Done" in text


def test_reminder_push_title_and_markdown(env):
    env.put("/api/assistant/settings", json={"quiet_start": "03:00", "quiet_end": "03:01"})
    svc.TelegramForward().deliver(Notification(kind="task_overdue", title="Pay <rent>", body="**Today**, 5 pm",
                                               dedupe_key="x"))
    flush(env)
    assert env.chat.texts() == ["🔔 <b>Pay &lt;rent&gt;</b>\n<b>Today</b>, 5 pm"]


def test_push_buttons_come_with_the_text(env):
    with SessionLocal() as db:
        delivery.queue(db, "Add this?", "Pay rent", buttons=[[{"text": "✅ Add", "callback_data": "a"}]])
    flush(env)
    assert env.chat.sent == [("<b>Add this?</b>\nPay rent", [[{"text": "✅ Add", "callback_data": "a"}]], None)]


def test_unreachable_owner_drops_the_push(env):
    with SessionLocal() as db:
        delivery.queue(db, "One", "a")
    env.app.state.telegram = FakeBot(None)  # bot not running, or no owner yet
    assert flush(env) == 0
    env.app.state.telegram = FakeBot(env.chat)
    assert flush(env) == 0 and env.chat.sent == []  # not kept for later


def test_telegram_refusing_a_push_drops_it_and_skips_its_picture(env):
    with SessionLocal() as db:
        delivery.queue(db, "Week", week_reply(env))
    chat = FakeChat(fail=True)
    assert asyncio.run(delivery.flush(FakeBot(chat))) == 0
    assert chat.photos == []


def test_the_picture_request_carries_the_users_settings(env):
    with SessionLocal() as db:
        tree = library.render(db, 'root = Stack([Checklist("Trip", ["Map"])])')["tree"]
        delivery.queue(db, "Trip", "", picture=tree)
    flush(env)
    req = env.draw.asked[0]
    assert set(req) >= {"tree", "title", "timezone", "week_start", "date_format", "dark"}
    assert env.chat.texts() == ["<b>Trip</b>"] and env.chat.photos == [PNG]
