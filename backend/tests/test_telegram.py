"""The Telegram bot against a fake Telegram API: identity by numeric id, approvals, owner-only commands and
buttons, confirm cards, blocking, pausing, rate limits, and token handling."""

import asyncio
import json

import httpx
import pytest
from sqlalchemy import select

from app.channels.telegram import bot as bot_mod
from app.channels.telegram.bot import TelegramBot
from app.channels.telegram.client import TelegramClient, TelegramError
from app.db.models import AssistantUser, PendingAction, Task, UserAccessLog
from app.db.session import SessionLocal
from app.security import rbac
from app.security.rbac import Category, Role

OWNER, GUEST, OTHER = 111111111, 5_000_000_001, 333333333  # GUEST > 32-bit on purpose
GOOD = "123456:ABCdef_ghi-JKL"


class FakeTelegram:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.next_id = 100

    def handler(self, request: httpx.Request) -> httpx.Response:
        token, method = request.url.path.split("/")[1][3:], request.url.path.split("/")[2]
        if token != GOOD:
            return httpx.Response(401, json={"ok": False, "error_code": 401, "description": "Unauthorized"})
        body = json.loads(request.content or b"{}")
        self.calls.append((method, body))
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"id": 1, "is_bot": True, "username": "sudo_test_bot"}})
        if method == "sendMessage":
            self.next_id += 1
            return httpx.Response(200, json={"ok": True, "result": {"message_id": self.next_id,
                                                                    "chat": {"id": body["chat_id"]}}})
        if method == "getUpdates":
            return httpx.Response(200, json={"ok": True, "result": []})
        return httpx.Response(200, json={"ok": True, "result": True})

    def sent(self, chat_id=None) -> list[dict]:
        return [b for m, b in self.calls if m == "sendMessage" and (chat_id is None or b["chat_id"] == chat_id)]

    def texts(self, chat_id) -> list[str]:
        return [b["text"] for b in self.sent(chat_id)]


@pytest.fixture
def tg(client):
    with SessionLocal() as db:
        rbac.set_owner_id(db, OWNER)
    fake = FakeTelegram()
    transport = httpx.MockTransport(fake.handler)

    def run(*updates):
        async def go():
            b = TelegramBot(client.app.state, transport=transport)
            b.client = TelegramClient(GOOD, transport)
            for u in updates:
                await b.handle_update(u)
            await b.client.aclose()
        asyncio.run(go())
    fake.run = run
    fake.client = client
    return fake


def msg(frm, text, chat_type="private", username=None):
    return {"update_id": 1, "message": {"message_id": 1, "text": text, "chat": {"id": frm, "type": chat_type},
                                        "from": {"id": frm, "is_bot": False, "first_name": f"N{frm}",
                                                 "username": username}}}


def press(frm, data, chat_id=None):
    return {"update_id": 2, "callback_query": {"id": "cb", "data": data, "from": {"id": frm, "first_name": "X"},
                                               "message": {"message_id": 55, "chat": {"id": chat_id or frm}}}}


def access(tg_id):
    with SessionLocal() as db:
        return [(l.operation, l.allowed) for l in db.scalars(select(UserAccessLog)
                                                             .where(UserAccessLog.telegram_user_id == tg_id))]


def test_new_user_waits_and_owner_gets_approval_buttons(tg):
    tg.run(msg(GUEST, "hello, can I use this?", username="owner"))  # claiming a name means nothing
    assert "asked its owner to approve" in tg.texts(GUEST)[0]
    note = tg.sent(OWNER)[0]
    assert "hello, can I use this?" in note["text"]
    assert [b["text"] for b in note["reply_markup"]["inline_keyboard"][0]] == ["✅ Approve", "Reject", "🚫 Block"]
    with SessionLocal() as db:
        assert rbac.resolve(db, GUEST).role == Role.PENDING
    assert tg.client.app.state.llm.calls == 0  # pending users never reach the model


def test_owner_approves_with_button_and_grants_categories(tg):
    tg.run(msg(GUEST, "hi"))
    with SessionLocal() as db:
        uid = db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == GUEST))
    tg.run(press(OWNER, f"usr:{uid}:approve"), press(OWNER, f"perm:{uid}:tasks"))
    with SessionLocal() as db:
        p = rbac.resolve(db, GUEST)
    assert p.role == Role.READ_ONLY and set(p.categories) == {Category.GENERAL_AI, Category.TASKS}
    assert any("approved" in t for t in tg.texts(GUEST))


def test_non_owner_cannot_press_owner_buttons_or_use_admin_commands(tg):
    tg.run(msg(GUEST, "hi"), msg(OTHER, "hi"))
    with SessionLocal() as db:
        other_id = db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == OTHER))
    tg.run(press(GUEST, f"usr:{other_id}:approve"), msg(GUEST, f"/approve {OTHER}"), msg(GUEST, "/users"))
    with SessionLocal() as db:
        assert rbac.resolve(db, OTHER).role == Role.PENDING
    assert ("answerCallbackQuery", {"callback_query_id": "cb", "text": "Only the owner can do that."}) in tg.calls
    assert sum("only the owner" in t for t in tg.texts(GUEST)) == 2
    log = access(GUEST)
    assert ("button:usr", False) in log and ("command:/approve", False) in log and ("command:/users", False) in log


def test_owner_commands_manage_users(tg):
    tg.run(msg(GUEST, "hi", username="guesty"))
    tg.run(msg(OWNER, "/pending"), msg(OWNER, "/approve @guesty"), msg(OWNER, "/users"), msg(OWNER, f"/block {GUEST}"))
    owner_texts = "\n".join(tg.texts(OWNER))
    assert "guesty" in owner_texts and "read-only" in owner_texts and "→ blocked" in owner_texts
    with SessionLocal() as db:
        assert rbac.resolve(db, GUEST).role == Role.BLOCKED
    tg.run(msg(OWNER, f"/block {OWNER}"))
    assert "owner" in tg.texts(OWNER)[-1].lower()  # the owner can't be changed


def test_blocked_user_is_ignored(tg):
    tg.run(msg(GUEST, "hi"))
    with SessionLocal() as db:
        rbac.block(db, db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == GUEST)))
    before = len(tg.sent(GUEST))
    tg.run(msg(GUEST, "hello?"), msg(GUEST, "/help"), msg(GUEST, "/admin"))
    assert len(tg.sent(GUEST)) == before and tg.client.app.state.llm.calls == 0


def test_approved_guest_chats_but_cannot_change_anything(tg):
    tg.run(msg(GUEST, "hi"))
    with SessionLocal() as db:
        rbac.approve(db, db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == GUEST)))
    llm = tg.client.app.state.llm
    llm.script = [[("create_task", {"title": "pwned"})], "I can't do that."]
    tg.run(msg(GUEST, "create a task called pwned"))
    assert tg.texts(GUEST)[-1] == "I can't do that."
    assert not any(b.get("reply_markup") for b in tg.sent(GUEST))  # no confirm card
    with SessionLocal() as db:
        assert db.query(PendingAction).count() == 0 and db.query(Task).filter_by(title="pwned").count() == 0
    assert all(t["function"]["name"] != "create_task" for t in llm.last_tools or [])


def test_owner_write_needs_confirm_button_from_the_owner(tg):
    llm = tg.client.app.state.llm
    llm.script = [[("create_task", {"title": "Buy milk"})], "Confirm below."]
    tg.run(msg(OWNER, "add a task: buy milk"))
    card = tg.sent(OWNER)[-1]
    confirm = card["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert confirm.startswith("act:") and confirm.endswith(":c")
    tg.run(press(GUEST, confirm, chat_id=OWNER))  # someone else pressing it does nothing
    with SessionLocal() as db:
        assert db.query(Task).filter_by(title="Buy milk").count() == 0
    tg.run(press(OWNER, confirm))
    with SessionLocal() as db:
        assert db.query(Task).filter_by(title="Buy milk").count() == 1
    edits = [b for m, b in tg.calls if m == "editMessageText"]
    assert "Done" in edits[-1]["text"]


def test_pause_and_rate_limit_apply_to_guests_only(tg, monkeypatch):
    tg.run(msg(GUEST, "hi"))
    with SessionLocal() as db:
        rbac.approve(db, db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == GUEST)))
    tg.run(msg(OWNER, "/pause"), msg(GUEST, "hello"))
    assert "paused" in tg.texts(GUEST)[-1]
    tg.client.app.state.llm.script = ["hi owner"]
    tg.run(msg(OWNER, "hello"))
    assert tg.texts(OWNER)[-1] == "hi owner"
    tg.run(msg(OWNER, "/resume"))
    monkeypatch.setattr(bot_mod, "GUEST_RATE", 2)
    tg.client.app.state.llm.script = None
    tg.run(msg(GUEST, "a"), msg(GUEST, "b"), msg(GUEST, "c"))
    assert "quickly" in tg.texts(GUEST)[-1]


def test_groups_and_other_bots_are_ignored(tg):
    tg.run(msg(GUEST, "hi", chat_type="group"),
           {"update_id": 3, "message": {"text": "hi", "chat": {"id": 9, "type": "private"}, "from": {"id": 9, "is_bot": True}}})
    assert tg.sent() == []
    with SessionLocal() as db:
        assert db.query(AssistantUser).count() == 0


def test_token_api_validates_and_never_returns_the_token(client, monkeypatch):
    fake = FakeTelegram()
    client.app.state.telegram.transport = httpx.MockTransport(fake.handler)
    r = client.put("/api/telegram/token", json={"token": "999:wrongtokenwrongtoken"})
    assert r.status_code == 422 and "BotFather" in r.json()["detail"] and "999" not in r.text
    assert client.put("/api/telegram/token", json={"token": "not a token"}).status_code == 422
    r = client.put("/api/telegram/token", json={"token": GOOD})
    assert r.status_code == 200 and r.json()["bot_username"] == "sudo_test_bot" and GOOD not in r.text
    assert client.get("/api/telegram/status").json()["configured"] is True
    assert client.put("/api/telegram/pause", json={"paused": True}).json()["paused"] is True
    assert client.delete("/api/telegram/token").json()["configured"] is False


def test_client_errors_hide_the_token():
    async def go():
        c = TelegramClient("777:secretsecretsecret", httpx.MockTransport(
            lambda r: httpx.Response(401, json={"ok": False, "description": "Unauthorized"})))
        with pytest.raises(TelegramError) as e:
            await c.get_me()
        await c.aclose()
        return str(e.value)
    assert "secret" not in asyncio.run(go())
