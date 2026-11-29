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
            b.me = {"id": 1, "is_bot": True, "username": "sudo_test_bot"}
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
    assert (bot_mod.GUEST_RATE, bot_mod.GUEST_WINDOW) == (1, 30)
    monkeypatch.setattr(bot_mod, "GUEST_RATE", 2)
    tg.client.app.state.llm.script = None
    tg.run(msg(GUEST, "a"), msg(GUEST, "b"), msg(GUEST, "c"))
    assert "wait" in tg.texts(GUEST)[-1] and "seconds" in tg.texts(GUEST)[-1]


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


# ---------- group chats ----------

GROUP = -100777


def gmsg(frm, text, mention=True, reply_to_bot=False, name=None):
    body = f"@sudo_test_bot {text}" if mention else text
    m = {"message_id": 42, "text": body, "chat": {"id": GROUP, "type": "supergroup", "title": "Study group"},
         "from": {"id": frm, "is_bot": False, "first_name": name or f"N{frm}"}}
    if mention:
        m["entities"] = [{"type": "mention", "offset": 0, "length": len("@sudo_test_bot")}]
    if reply_to_bot:
        m["reply_to_message"] = {"message_id": 7, "from": {"id": 1, "is_bot": True}}
    return {"update_id": 9, "message": m}


def added_by(frm):
    return {"update_id": 8, "my_chat_member": {"chat": {"id": GROUP, "type": "supergroup", "title": "Study group"},
                                               "from": {"id": frm}, "new_chat_member": {"status": "member"}}}


def test_owner_adding_bot_allows_group_and_others_need_approval(tg):
    tg.run(added_by(GUEST))
    note = tg.sent(OWNER)[-1]
    assert "Study group" in note["text"] and "grp:" in note["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    tg.run(gmsg(OWNER, "hi"))
    assert "allow this group" in tg.texts(GROUP)[-1]
    tg.run(press(GUEST, f"grp:{GROUP}:allow", chat_id=OWNER))  # not the owner: refused
    assert bot_mod.TelegramBot._groups()[str(GROUP)]["status"] == "pending"
    tg.run(press(OWNER, f"grp:{GROUP}:allow"))
    assert bot_mod.TelegramBot._groups()[str(GROUP)]["status"] == "allowed"
    tg.run(added_by(OWNER))
    assert bot_mod.TelegramBot._groups()[str(GROUP)]["status"] == "allowed"


def test_group_answers_only_when_addressed_and_by_name(tg):
    tg.run(added_by(OWNER))
    llm = tg.client.app.state.llm
    llm.script = ["Paris.", "Yes."]
    tg.run(gmsg(OWNER, "just chatting", mention=False))
    assert llm.calls == 0 and len(tg.sent(GROUP)) == 1  # only the hello on joining
    tg.run(gmsg(OWNER, "capital of France?", name="Sudo"))
    reply = tg.sent(GROUP)[-1]
    assert reply["text"] == f'<a href="tg://user?id={OWNER}">Sudo</a>, Paris.'
    assert reply["reply_parameters"]["message_id"] == 42
    assert llm.last_messages[-1]["content"].startswith("capital of France?\n\n[Note from the app")  # @mention removed
    assert "snapshot" not in llm.last_messages[-1]["content"]                     # nothing private in a group
    tg.run(gmsg(OWNER, "sure?", mention=False, reply_to_bot=True))  # replying to the bot counts too
    assert tg.sent(GROUP)[-1]["text"].endswith("Yes.")


def test_owner_in_group_gets_no_private_data_or_changes(tg):
    tg.run(added_by(OWNER))
    tg.client.post("/api/tasks", json={"title": "Secret task"})
    tg.client.post("/api/memories", json={"content": "Owner's private memory"})
    llm = tg.client.app.state.llm
    llm.script = [[("get_tasks", {}), ("create_task", {"title": "x"})], "Ask me privately."]
    tg.run(gmsg(OWNER, "what are my tasks? also add x"))
    system = llm.last_messages[0]["content"]
    assert "private memory" not in system and "Secret task" not in system and "GROUP chat" in system
    names = {t["function"]["name"] for t in llm.last_tools or []}
    assert "get_tasks" not in names and "create_task" not in names
    results = [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"]
    assert all("group chats" in r["error"] for r in results)
    with SessionLocal() as db:
        assert db.query(Task).filter_by(title="x").count() == 0 and db.query(PendingAction).count() == 0
    assert "Secret task" not in json.dumps(tg.sent(GROUP))


def test_group_guests_follow_their_own_permissions(tg):
    tg.run(added_by(OWNER))
    tg.run(gmsg(GUEST, "hello?"))
    assert "asked its owner" in tg.texts(GROUP)[-1] and tg.client.app.state.llm.calls == 0  # pending
    with SessionLocal() as db:
        uid = db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == GUEST))
        rbac.approve(db, uid, [Category.GENERAL_AI, Category.TASKS, Category.CALENDAR_AVAILABILITY])
    tg.client.app.state.llm.script = ["ok"]
    tg.run(gmsg(GUEST, "when is sudo free tomorrow? any tasks?"))
    names = {t["function"]["name"] for t in tg.client.app.state.llm.last_tools or []}
    assert "get_tasks" not in names  # TASKS granted, but not shown in a group
    assert "find_available_slots" in names or "get_free_time" in names
    with SessionLocal() as db:
        rbac.block(db, uid)
    before = len(tg.sent(GROUP))
    tg.run(gmsg(GUEST, "hi again"))
    assert len(tg.sent(GROUP)) == before


def test_group_and_private_histories_are_separate(tg):
    tg.run(added_by(OWNER))
    llm = tg.client.app.state.llm
    llm.script = ["private answer", "group answer"]
    tg.run(msg(OWNER, "my private question"), gmsg(OWNER, "group question"))
    assert all("my private question" not in m["content"] for m in llm.last_messages)


def test_groups_api(client):
    client.app.state.telegram._save_group({"id": GROUP, "title": "Study group"}, "pending")
    assert client.get("/api/telegram/groups").json() == [
        {"chat_id": GROUP, "title": "Study group", "status": "pending", "record": False, "stored_messages": 0}]
    assert client.post(f"/api/telegram/groups/{GROUP}/allow").json()[0]["status"] == "allowed"
    assert client.delete(f"/api/telegram/groups/{GROUP}").json() == []
    assert client.post("/api/telegram/groups/5/allow").status_code == 404


def test_one_question_per_30_seconds_for_others_not_owner(tg, monkeypatch):
    tg.run(msg(GUEST, "hi"))
    with SessionLocal() as db:
        rbac.approve(db, db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == GUEST)))
    clock = [1000.0]
    monkeypatch.setattr(bot_mod.time, "monotonic", lambda: clock[0])
    llm = tg.client.app.state.llm
    llm.script = None

    def burst(*steps):  # one bot for all steps so the limiter remembers
        async def go():
            b = TelegramBot(tg.client.app.state, transport=httpx.MockTransport(tg.handler))
            b.client = TelegramClient(GOOD, httpx.MockTransport(tg.handler))
            b.me = {"id": 1, "is_bot": True, "username": "sudo_test_bot"}
            for advance, update in steps:
                clock[0] += advance
                await b.handle_update(update)
            await b.client.aclose()
        asyncio.run(go())

    burst((0, msg(GUEST, "q1")), (10, msg(GUEST, "q2")), (0, msg(OWNER, "o1")), (0, msg(OWNER, "o2")),
          (20, msg(GUEST, "q3")))
    guest = tg.texts(GUEST)
    assert guest[-3] == "Hello, world" and "wait 20 seconds" in guest[-2] and guest[-1] == "Hello, world"
    assert tg.texts(OWNER)[-2:] == ["Hello, world", "Hello, world"]  # the owner is never limited


def test_disconnect_bot_keeps_token_and_app_ai(client):
    fake = FakeTelegram()
    client.app.state.telegram.transport = httpx.MockTransport(fake.handler)
    assert client.put("/api/telegram/token", json={"token": GOOD}).json()["running"] is True
    off = client.put("/api/telegram/enabled", json={"enabled": False}).json()
    assert off["running"] is False and off["enabled"] is False and off["configured"] is True
    # the token arriving again at the next app start doesn't reconnect it
    st = client.put("/api/telegram/token", json={"token": GOOD, "validate_token": False}).json()
    assert st["running"] is False and st["enabled"] is False
    conv = client.post("/api/conversations", json={}).json()["id"]  # the app's own assistant still works
    r = client.post(f"/api/conversations/{conv}/messages", json={"content": "hi"})
    assert '"done"' in r.text
    on = client.put("/api/telegram/enabled", json={"enabled": True}).json()
    assert on["running"] is True and on["enabled"] is True
    client.delete("/api/telegram/token")


def test_groups_are_told_when_the_bot_is_switched_off_and_on(client):
    fake = FakeTelegram()
    bot = client.app.state.telegram
    bot.transport = httpx.MockTransport(fake.handler)
    client.put("/api/telegram/token", json={"token": GOOD})
    bot._save_group({"id": GROUP, "title": "Study group"}, "allowed")
    bot._save_group({"id": -100999, "title": "Not allowed"}, "pending")
    client.put("/api/telegram/enabled", json={"enabled": False})
    client.put("/api/telegram/enabled", json={"enabled": False})  # already off: no second message
    client.put("/api/telegram/enabled", json={"enabled": True})
    texts = fake.texts(GROUP)
    assert len(texts) == 2 and "offline" in texts[0] and "back online" in texts[1] and "@sudo_test_bot" in texts[1]
    assert fake.texts(-100999) == []  # only allowed groups
    client.delete("/api/telegram/token")


def test_owner_only_mode_ignores_others_and_leaves_groups(tg):
    tg.run(added_by(OWNER))  # a group from before
    bot = tg.client.app.state.telegram
    bot.transport = httpx.MockTransport(tg.handler)
    asyncio.run(_owner_only(bot))
    assert bot_mod.TelegramBot._groups() == {}
    assert ("leaveChat", {"chat_id": GROUP}) in tg.calls
    before = len(tg.calls)
    tg.run(msg(GUEST, "hello?"), gmsg(OWNER, "hi in a group"), press(GUEST, "usr:1:approve"), added_by(OWNER))
    sent_after = [b for m, b in tg.calls[before:] if m == "sendMessage"]
    assert sent_after == []  # nobody else gets an answer; no approval requests; no group replies
    assert ("leaveChat", {"chat_id": GROUP}) in tg.calls[before:]  # re-added to a group: leaves again
    with SessionLocal() as db:
        assert db.scalar(select(AssistantUser).where(AssistantUser.telegram_user_id == GUEST)) is None
    tg.client.app.state.llm.script = ["hi owner"]
    tg.run(msg(OWNER, "hello"))
    assert tg.texts(OWNER)[-1] == "hi owner"
    assert tg.client.get("/api/telegram/status").json()["owner_only"] is True


async def _owner_only(bot):
    bot.client = TelegramClient(GOOD, bot.transport)
    await bot.set_owner_only(True)
    await bot.client.aclose()
    bot.client = None
