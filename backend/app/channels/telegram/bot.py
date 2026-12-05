"""The Telegram bot: receives updates by long polling, answers through the assistant, enforces RBAC.

Identity = the numeric `from.id` Telegram attaches to each update (verified by Telegram). Usernames and names
are display-only. Every command and button press is authorized here; every tool call is authorized again in
app.ai.tools.execute. Group chats are ignored for now.
"""

import asyncio
import logging
import time
from collections import defaultdict, deque

from sqlalchemy import select

from app.ai.agent import resolve_action
from app.channels import guest_chat
from app.channels.telegram.client import TelegramClient, TelegramError
from app.channels.telegram import academic_commands, canvas_commands
from app.channels.telegram.format import esc, md_to_html, split
from app.db.models import AssistantUser, Conversation, Setting, UserApprovalRequest
from app.db.session import SessionLocal
from app.security import rbac
from app.security.rbac import CATEGORY_LABELS, Category, Perm, Principal, Role
from app.services import group_messages
from app.services import settings as settings_svc
from app.services.llm.base import ModelOptions

log = logging.getLogger(__name__)

GUEST_RATE = 1          # questions per GUEST_WINDOW seconds for everyone except the owner
GUEST_WINDOW = 30
OFFSET_KEY = "telegram_offset"
STATE_KEY = "telegram_state"

HELP_GUEST = ("I'm a private assistant. You can ask general questions{extra}. I can't change anything for you; "
              "only the owner can do that.")
HELP_OWNER = ("<b>Owner commands</b>\n/pending: people waiting for approval\n/users: everyone and their access\n"
              "/approve, /reject, /block, /unblock, /revoke &lt;id or @username&gt;\n"
              "/permissions &lt;id or @username&gt;: tap to change what they can see\n"
              "/settings: status · /pause · /resume (pause = only you get answers)\n"
              "/newchat: start a fresh conversation\nAnything else: talk to your assistant as usual. "
              "Changes come with Confirm / Cancel buttons.\n\n" + canvas_commands.OWNER_HELP_LINE)


def academic_help() -> str:
    return "<b>Academics</b>\n" + "\n".join(academic_commands.HELP)

COMMANDS: dict[str, Perm] = {
    "start": Perm.PUBLIC_READ, "help": Perm.PUBLIC_READ,
    "admin": Perm.OWNER_ADMIN, "pending": Perm.OWNER_ADMIN, "users": Perm.OWNER_ADMIN,
    "approve": Perm.OWNER_ADMIN, "reject": Perm.OWNER_ADMIN, "block": Perm.OWNER_ADMIN,
    "unblock": Perm.OWNER_ADMIN, "revoke": Perm.OWNER_ADMIN, "permissions": Perm.OWNER_ADMIN,
    "settings": Perm.OWNER_ADMIN, "pause": Perm.OWNER_ADMIN, "resume": Perm.OWNER_ADMIN,
    "newchat": Perm.OWNER_READ,
    # Canvas LMS (read-only). Read commands: the owner, or approved people granted the Academics category.
    **{c: Perm.AUTHORIZED_READ for c in canvas_commands.READ_COMMANDS},
    **{c: Perm.OWNER_ADMIN for c in canvas_commands.OWNER_COMMANDS},
}
COMMAND_CATEGORIES: dict[str, Category] = {c: Category.ACADEMICS for c in canvas_commands.READ_COMMANDS}
for _name, (_perm, _cat, _fn) in academic_commands.HANDLERS.items():
    if _name not in COMMANDS:  # never shadow an existing command
        COMMANDS[_name] = _perm
        if _cat is not None:
            COMMAND_CATEGORIES[_name] = _cat


def _get_state() -> dict:
    with SessionLocal() as db:
        row = db.get(Setting, STATE_KEY)
        return dict(row.value) if row and isinstance(row.value, dict) else {}


def _set_state(**kw) -> None:
    with SessionLocal() as db:
        row = db.get(Setting, STATE_KEY)
        value = {**(row.value if row and isinstance(row.value, dict) else {}), **kw}
        if row:
            row.value = value
        else:
            db.add(Setting(key=STATE_KEY, value=value))
        db.commit()


class TelegramBot:
    def __init__(self, app_state, transport=None):
        self.app = app_state
        self.transport = transport
        self.client: TelegramClient | None = None
        self.task: asyncio.Task | None = None
        self.me: dict | None = None
        self.error: str | None = None
        self._recent: dict[int, deque] = defaultdict(deque)
        self._sem = asyncio.Semaphore(4)

    # ---------- lifecycle ----------

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def status(self) -> dict:
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
        return {"configured": self.client is not None, "running": self.running,
                "enabled": not _get_state().get("disabled"),
                "bot_username": (self.me or {}).get("username"), "error": self.error,
                "paused": bool(_get_state().get("paused")), "owner_telegram_id": owner,
                "owner_only": bool(_get_state().get("owner_only"))}

    async def send_owner_photo(self, png: bytes, caption: str | None = None) -> bool:
        if not self.running or self.client is None:
            return False
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
        if owner is None:
            return False
        try:
            await self.client.send_photo(owner, png, caption)
            return True
        except TelegramError as e:
            log.info("Couldn't send the owner a picture (%s)", e.status)
            return False

    async def send_owner(self, text: str, buttons=None) -> bool:
        """Message the owner's private chat (background assistant). False if the bot isn't running or no owner."""
        if not self.running or self.client is None:
            return False
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
        if owner is None:
            return False
        try:
            for i, chunk in enumerate(split(text)):
                await self.client.send(owner, chunk, buttons=buttons if i == len(split(text)) - 1 else None)
            return True
        except TelegramError as e:
            log.info("Couldn't message the owner (%s)", e.status)
            return False

    async def set_token(self, token: str | None, validate: bool = True) -> dict:
        await self.stop()
        if self.client:
            await self.client.aclose()
        self.client, self.me, self.error = None, None, None
        if not token:
            return self.status()
        client = TelegramClient(token, self.transport)
        if validate:
            try:
                self.me = await client.get_me()
            except TelegramError:
                await client.aclose()
                raise
        self.client = client
        self.start()
        return self.status()

    def start(self) -> None:
        if self.client and not self.running and not _get_state().get("disabled"):
            self.task = asyncio.create_task(self._loop())

    async def set_enabled(self, on: bool) -> dict:
        """Disconnect the bot from the assistant (or reconnect it). The token stays saved, the app's own AI keeps
        working, and the choice survives restarts."""
        was_on = self.running
        _set_state(disabled=not on)
        if on:
            self.error = None
            self.start()
            if not was_on and self.running:
                await self._announce(f"🟢 I'm back online. Mention @{esc((self.me or {}).get('username') or 'me')} "
                                     "or reply to my message to ask something.")
        else:
            if was_on:
                await self._announce("🔴 I'm going offline for now and won't answer until my owner turns me back on.")
            await self.stop()
        return self.status()

    async def _announce(self, text: str) -> int:
        """Tell every allowed group about a change (the owner switching the bot on or off). Returns how many got it."""
        if not self.client:
            return 0
        sent = 0
        for gid, g in self._groups().items():
            if g.get("status") != "allowed":
                continue
            try:
                await self.client.send(int(gid), text)
                sent += 1
            except TelegramError as e:
                log.info("Couldn't notify a group (%s)", e.status)  # e.g. the bot was removed from it
        return sent

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
            self.task = None

    async def aclose(self) -> None:
        await self.stop()
        if self.client:
            await self.client.aclose()

    async def _loop(self) -> None:
        assert self.client
        backoff = 1.0
        try:
            if self.me is None:
                self.me = await self.client.get_me()
            await self.client.call("deleteWebhook")  # long polling and webhooks can't both be active
            await self.client.call("setMyCommands", commands=[
                {"command": "help", "description": "What I can do for you"},
                {"command": "start", "description": "Start"}])
        except TelegramError as e:
            self.error = str(e)
            if e.status == 401:
                return
        offset = _get_state().get("offset")
        while True:
            try:
                updates = await self.client.get_updates(offset)
                self.error, backoff = None, 1.0
            except asyncio.CancelledError:
                raise
            except TelegramError as e:
                self.error = str(e)
                if e.status == 401:
                    return  # bad token: stop until a new one is set
                await asyncio.sleep(min(backoff, 60))
                backoff *= 2
                continue
            for u in updates:
                offset = u["update_id"] + 1
                asyncio.create_task(self._guarded(u))
            if updates:
                _set_state(offset=offset)  # don't reprocess after a restart
            else:
                await asyncio.sleep(1)  # long polling normally waits ~25 s; never spin if it returns early

    async def _guarded(self, update: dict) -> None:
        async with self._sem:
            try:
                await self.handle_update(update)
            except Exception:
                log.exception("Telegram update failed")

    # ---------- dispatch ----------

    def _is_owner_id(self, tg_id) -> bool:
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
        return owner is not None and tg_id == owner

    async def set_owner_only(self, on: bool) -> dict:
        """Only-me mode: the bot talks only to the owner in a private chat. It leaves every group (and won't stay
        in new ones), ignores everyone else, and keeps sending the owner's briefings and check-ins."""
        _set_state(owner_only=on)
        if on:
            for gid in list(self._groups()):
                if self.client:
                    try:
                        await self.client.send(int(gid), "👋 I'm now a private assistant for my owner only, so I'm leaving this group.")
                        await self.client.call("leaveChat", chat_id=int(gid))
                    except TelegramError:
                        pass
                self._save_group(int(gid), None)  # also deletes messages kept from it
        return self.status()

    async def handle_update(self, update: dict) -> None:
        if _get_state().get("owner_only") and not await self._owner_only_gate(update):
            return
        if "callback_query" in update:
            await self._callback(update["callback_query"])
        elif "my_chat_member" in update:
            await self._membership(update["my_chat_member"])
        elif "message" in update:
            msg = update["message"]
            if msg.get("from", {}).get("is_bot"):
                return  # never talk to other bots
            kind = msg.get("chat", {}).get("type")
            if kind == "private":
                await self._message(msg)
            elif kind in ("group", "supergroup"):
                await self._group_message(msg)

    async def _owner_only_gate(self, update: dict) -> bool:
        """In only-me mode: True to handle the update normally, False to drop it (after leaving a group)."""
        if "my_chat_member" in update:
            m = update["my_chat_member"]
            chat = m.get("chat") or {}
            if chat.get("type") in ("group", "supergroup", "channel") and \
                    (m.get("new_chat_member") or {}).get("status") in ("member", "administrator"):
                try:
                    await self.client.call("leaveChat", chat_id=chat["id"])
                except TelegramError:
                    pass
            return False
        if "callback_query" in update:
            return self._is_owner_id((update["callback_query"].get("from") or {}).get("id"))
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") in ("group", "supergroup"):
            try:  # still in a group somehow: leave it without answering
                await self.client.call("leaveChat", chat_id=chat["id"])
            except TelegramError:
                pass
            return False
        return chat.get("type") == "private" and self._is_owner_id((msg.get("from") or {}).get("id"))

    def _principal(self, frm: dict, first_message: str | None = None) -> tuple[Principal, bool]:
        with SessionLocal() as db:
            existed = db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == frm["id"])) is not None
            name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or None
            rbac.register(db, frm["id"], username=frm.get("username"), display_name=name,
                          first_message=None if existed else first_message)
            return rbac.resolve(db, frm["id"]), not existed

    async def _message(self, msg: dict) -> None:
        frm, chat_id = msg["from"], msg["chat"]["id"]
        text = (msg.get("text") or "").strip()
        principal, is_new = self._principal(frm, text)
        if is_new and principal.role == Role.PENDING:
            await self._ask_owner_to_approve(principal)
        if any(msg.get(k) for k in academic_commands.MEDIA_KEYS):
            if principal.is_owner:
                await self._upload(principal, chat_id, msg)
            elif principal.role != Role.BLOCKED:
                await self.client.send(chat_id, "Only the owner can send files to the assistant.")
            return
        if not text:
            if principal.role != Role.BLOCKED:
                await self.client.send(chat_id, "I can only read text messages for now.")
            return
        if text.startswith("/"):
            await self._command(principal, chat_id, text)
            return
        if principal.role == Role.BLOCKED:
            return
        if not principal.is_owner:
            if _get_state().get("paused"):
                await self.client.send(chat_id, "The assistant is paused right now. Please try again later.")
                return
            if wait := self._rate_wait(principal.telegram_user_id):
                await self.client.send(chat_id, f"Please wait {wait} seconds before asking again "
                                                f"(one question every {GUEST_WINDOW} seconds).")
                return
        await self._chat(principal, chat_id, text)

    def _rate_wait(self, tg_id: int) -> int:
        """0 if this person may ask now (and counts the question), else seconds until they may."""
        q, now = self._recent[tg_id], time.monotonic()
        while q and now - q[0] >= GUEST_WINDOW:
            q.popleft()
        if len(q) >= GUEST_RATE:
            return max(1, int(GUEST_WINDOW - (now - q[0]) + 0.999))
        q.append(now)
        return 0

    # ---------- group chats ----------
    # The bot answers in a group only when addressed: @mentioned, replied to, or /command@bot. Other group messages
    # are ignored and not stored. Groups must be allowed by the owner (automatic when the owner adds the bot).

    def _addressed(self, msg: dict, text: str) -> tuple[bool, str]:
        me = self.me or {}
        name = (me.get("username") or "").lower()
        hit = False
        for e in msg.get("entities") or msg.get("caption_entities") or []:
            part = text[e["offset"]:e["offset"] + e["length"]]  # (offsets are UTF-16; fine for ASCII @names)
            if e["type"] == "mention" and name and part.lower() == f"@{name}":
                hit = True
            elif e["type"] == "text_mention" and (e.get("user") or {}).get("id") == me.get("id"):
                hit = True
            elif e["type"] == "bot_command" and name and part.lower().endswith(f"@{name}"):
                hit = True
        reply = msg.get("reply_to_message") or {}
        if (reply.get("from") or {}).get("id") == me.get("id") and me.get("id") is not None:
            hit = True
        clean = text
        if name:
            import re
            clean = re.sub(rf"@{re.escape(name)}\b", "", text, flags=re.IGNORECASE)
        return hit, " ".join(clean.split())

    async def _group_message(self, msg: dict) -> None:
        text = (msg.get("text") or msg.get("caption") or "").strip()
        addressed, clean = self._addressed(msg, text)
        g = self._groups().get(str(msg["chat"]["id"])) or {}
        if g.get("status") == "allowed" and g.get("record") and text and not addressed:
            frm = msg.get("from") or {}
            name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or frm.get("username")
            with SessionLocal() as db:  # kept 30 days, only for summaries the owner asks for
                group_messages.record(db, msg["chat"]["id"], msg.get("message_id") or 0, frm.get("id"), name, text)
        if not addressed:
            return  # not for us
        frm, chat_id, msg_id = msg["from"], msg["chat"]["id"], msg.get("message_id")
        principal, is_new = self._principal(frm, clean)
        if principal.role == Role.BLOCKED:
            return
        mention = f'<a href="tg://user?id={frm["id"]}">{esc(frm.get("first_name") or frm.get("username") or "there")}</a>, '
        status = self._group_status(msg["chat"])
        if status != "allowed":
            if status == "new" or (status == "pending" and principal.is_owner):
                await self._ask_owner_about_group(msg["chat"], frm)
            if principal.is_owner:
                await self.client.send(chat_id, mention + "I've sent you a private message to allow this group.",
                                       reply_to=msg_id)
            else:
                await self.client.send(chat_id, mention + "the owner hasn't allowed me in this group yet.",
                                       reply_to=msg_id)
            return
        if is_new and principal.role == Role.PENDING:
            await self._ask_owner_to_approve(principal)
        if clean.startswith("/"):
            await self.client.send(chat_id, mention + "commands only work in a private chat with me.", reply_to=msg_id)
            return
        if not clean:
            await self.client.send(chat_id, mention + "yes? Ask me something after the @mention.", reply_to=msg_id)
            return
        if not principal.is_owner:
            if _get_state().get("paused"):
                await self.client.send(chat_id, mention + "I'm paused right now.", reply_to=msg_id)
                return
            if wait := self._rate_wait(principal.telegram_user_id):
                await self.client.send(chat_id, mention + f"please wait {wait} seconds before asking again.",
                                       reply_to=msg_id)
                return
        await self._chat(rbac.in_group(principal, chat_id), chat_id, clean, reply_to=msg_id, prefix=mention)

    @staticmethod
    def _groups() -> dict:
        return dict(_get_state().get("groups") or {})

    def _group_status(self, chat: dict) -> str:
        g = self._groups().get(str(chat["id"]))
        return g["status"] if g else "new"

    def _save_group(self, chat: dict | int, status: str | None, title: str | None = None,
                    record: bool | None = None) -> None:
        groups = self._groups()
        key = str(chat["id"] if isinstance(chat, dict) else chat)
        if status is None:
            groups.pop(key, None)
            with SessionLocal() as db:
                group_messages.forget_group(db, int(key))  # leaving a group deletes what was kept from it
        else:
            old = groups.get(key, {})
            groups[key] = {"title": title or (chat.get("title") if isinstance(chat, dict) else None) or old.get("title")
                           or "Group", "status": status,
                           "record": bool(old.get("record")) if record is None else record}
        _set_state(groups=groups)

    async def _membership(self, upd: dict) -> None:
        """The bot was added to or removed from a group."""
        chat, frm = upd.get("chat") or {}, upd.get("from") or {}
        if chat.get("type") not in ("group", "supergroup"):
            return
        new = (upd.get("new_chat_member") or {}).get("status")
        if new in ("left", "kicked"):
            self._save_group(chat, None)
            return
        if new not in ("member", "administrator"):
            return
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
        if owner is not None and frm.get("id") == owner:
            self._save_group(chat, "allowed", record=True)
            await self.client.send(chat["id"], self._hello())
        else:
            await self._ask_owner_about_group(chat, frm)

    def _hello(self) -> str:
        return ("Hi! Mention me (@" + esc((self.me or {}).get("username") or "me") + ") or reply to my message and "
                "I'll answer. In groups I only use general knowledge and free/busy times, never private information.\n"
                f"Note: I keep this group's messages for {group_messages.RETENTION_DAYS} days so my owner can ask for "
                "summaries. My owner can turn this off.")

    async def _ask_owner_about_group(self, chat: dict, frm: dict) -> None:
        self._save_group(chat, "pending")
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
        if owner is None:
            return
        who = esc(" ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or frm.get("username") or "Someone")
        await self._notify_user(owner, f"👥 {who} wants me to answer in the group “{esc(chat.get('title') or 'Group')}”.\n"
                                       "In groups I only share general answers and free/busy times.",
                                buttons=[[{"text": "✅ Allow group", "callback_data": f"grp:{chat['id']}:allow"},
                                          {"text": "Leave group", "callback_data": f"grp:{chat['id']}:leave"}]])

    # ---------- conversation ----------

    async def _chat(self, principal: Principal, chat_id: int, text: str, reply_to: int | None = None,
                    prefix: str = "") -> None:
        with SessionLocal() as db:
            ai = settings_svc.get_ai(db, self.app.config)
        opts = ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=ai.temperature,
                            max_tokens=ai.max_tokens, context_length=ai.context_length, think=ai.think)
        typing = asyncio.create_task(self._keep_typing(chat_id))
        parts, actions, gate_text, error = [], [], None, None
        try:
            async for e in guest_chat.chat(principal, text, llm=self.app.llm, opts=opts,
                                           notion_client=self.app.notion.client if principal.is_owner else None,
                                           gcal=self.app.gcal, gsync=self.app.gsync):
                if e["type"] == "delta":
                    parts.append(e["content"])
                elif e["type"] == "action":
                    actions.append(e["action"])
                elif e["type"] == "gate":
                    gate_text = e["text"]
                elif e["type"] == "error":
                    error = e["message"]
        finally:
            typing.cancel()
        if gate_text is not None:
            if gate_text:
                await self.client.send(chat_id, prefix + esc(gate_text), reply_to=reply_to)
            return
        reply = "".join(parts).strip()
        if error:
            reply = (reply + "\n\n" if reply else "") + ("⚠️ " + error if principal.private else
                                                         "⚠️ The assistant isn't available right now.")
        png = None
        if reply and "```openui" in reply:  # cards → text lines here, and the same cards as a picture below
            from app.services import assistant
            from app.services.openui import text as openui_text
            with SessionLocal() as db:
                _, trees = openui_text.for_telegram(db, reply)
                req = assistant.picture_for(db, openui_text.merge(trees)) if principal.private else None
            png = await openui_text.render_png(req) if req else None
            with SessionLocal() as db:  # charts and tables only in the picture when there is one
                reply, _ = openui_text.for_telegram(db, reply, picture=png is not None)
        for i, chunk in enumerate(split(md_to_html(reply)) if reply else []):
            await self.client.send(chat_id, (prefix + chunk) if i == 0 else chunk, reply_to=reply_to if i == 0 else None)
        if png:
            await self.client.send_photo(chat_id, png)
        for a in actions if principal.group_chat_id is None else []:  # (none can exist in groups: writes are denied)
            await self._send_card(chat_id, a)
        if not reply and not actions:
            await self.client.send(chat_id, prefix + "…", reply_to=reply_to)

    async def _keep_typing(self, chat_id: int) -> None:
        while True:
            await self.client.typing(chat_id)
            await asyncio.sleep(4)

    async def _send_card(self, chat_id: int, a: dict) -> None:
        if a["status"] == "executed":
            await self.client.send(chat_id, "✅ " + esc(a["summary"]))
            return
        label = "🗑 Delete" if a["destructive"] else "✅ Confirm"
        await self.client.send(chat_id, ("⚠️ " if a["destructive"] else "📝 ") + esc(a["summary"]),
                               buttons=[[{"text": label, "callback_data": f"act:{a['id']}:c"},
                                         {"text": "Cancel", "callback_data": f"act:{a['id']}:x"}]])

    # ---------- commands ----------

    async def _command(self, principal: Principal, chat_id: int, text: str) -> None:
        name, *args = text[1:].split()
        name = name.split("@")[0].lower()  # /help@MyBot in some clients
        perm = COMMANDS.get(name)
        if perm is None:
            if principal.role != Role.BLOCKED:
                await self.client.send(chat_id, "Unknown command. Try /help.")
            return
        allowed = principal.is_owner or (perm == Perm.PUBLIC_READ and principal.role != Role.BLOCKED) or (
            perm == Perm.AUTHORIZED_READ and principal.role == Role.READ_ONLY
            and COMMAND_CATEGORIES.get(name) in principal.categories)
        with SessionLocal() as db:
            rbac.log_access(db, principal, f"command:/{name}", allowed, "owner" if principal.is_owner else
                            ("public" if allowed else "owner-only command"), perm)
        if not allowed:
            if principal.role != Role.BLOCKED:
                await self.client.send(chat_id, "Sorry, you don't have access to that." if perm == Perm.AUTHORIZED_READ
                                       else "Sorry, only the owner can use that command.")
            return
        if name in canvas_commands.READ_COMMANDS or name in canvas_commands.OWNER_COMMANDS:
            await self._cmd_canvas(name, principal, chat_id, args)
            return
        if name in academic_commands.HANDLERS:
            await self._cmd_academic(name, principal, chat_id, args)
            return
        handler = getattr(self, f"_cmd_{name}")
        await handler(principal, chat_id, args)

    async def _upload(self, p: Principal, chat_id: int, msg: dict) -> None:
        """Files from the owner: documents/photos → study materials; audio → lecture recordings."""
        with SessionLocal() as db:
            rbac.log_access(db, p, "upload", True, "owner", Perm.OWNER_WRITE)
        try:
            text = await academic_commands.handle_upload(self.app, p, msg, self.client)
        except TelegramError as e:
            text = esc(str(e))
        except Exception:
            log.exception("Upload failed")
            text = "⚠️ I couldn't save that file. Try again, or upload it in the sudoAI app."
        for chunk in split(text):
            await self.client.send(chat_id, chunk)

    async def _cmd_academic(self, name: str, p: Principal, chat_id: int, args) -> None:
        """Academic commands (already authorized). A failure never breaks the bot."""
        buttons = None
        try:
            text = await academic_commands.HANDLERS[name][2](self.app, p, list(args))
            if isinstance(text, dict) and "chat" in text:   # a shortcut for a question to the assistant
                await self._chat(p, chat_id, text["chat"])
                return
            if isinstance(text, tuple):
                text, buttons = text
        except Exception:
            log.exception("Academic command /%s failed", name)
            text = "⚠️ That isn't available right now. Try again later."
        chunks = split(text)
        for i, chunk in enumerate(chunks):
            await self.client.send(chat_id, chunk, buttons=buttons if i == len(chunks) - 1 else None)

    async def _cmd_canvas(self, name: str, p: Principal, chat_id: int, args) -> None:
        """Canvas commands (already authorized above). Never lets a Canvas problem break the bot."""
        try:
            if name == "canvas_sync":
                await self.client.send(chat_id, "Syncing with Canvas…")
                text = await canvas_commands.canvas_sync(self.app)
            elif name == "canvas_status":
                text = await canvas_commands.canvas_status(self.app)
            else:
                text = canvas_commands.render(name, list(args), p)
        except Exception:
            log.exception("Canvas command /%s failed", name)
            text = "⚠️ Canvas information isn't available right now. Try again later."
        for chunk in split(text):
            await self.client.send(chat_id, chunk)

    async def _cmd_start(self, p: Principal, chat_id: int, args) -> None:
        if p.is_owner:
            await self.client.send(chat_id, f"Hi! I'm your assistant. {HELP_OWNER}")
        elif p.role == Role.PENDING:
            await self.client.send(chat_id, esc(guest_chat.PENDING_TEXT))
        else:
            await self._cmd_help(p, chat_id, args)

    async def _cmd_help(self, p: Principal, chat_id: int, args) -> None:
        if p.is_owner:
            for chunk in split(HELP_OWNER + "\n\n" + academic_help()):
                await self.client.send(chat_id, chunk)
            return
        if p.role == Role.PENDING:
            await self.client.send(chat_id, esc(guest_chat.PENDING_TEXT))
            return
        extra = [CATEGORY_LABELS[c].lower() for c in p.categories if c != Category.GENERAL_AI]
        text = esc(HELP_GUEST.format(extra=(", and about: " + "; ".join(extra)) if extra else ""))
        if Category.ACADEMICS in p.categories and p.role == Role.READ_ONLY:
            text += "\n\n" + canvas_commands.HELP_LINE
        await self.client.send(chat_id, text)

    async def _cmd_admin(self, p, chat_id, args) -> None:
        await self._cmd_settings(p, chat_id, args)
        await self.client.send(chat_id, HELP_OWNER)

    async def _cmd_settings(self, p, chat_id, args) -> None:
        with SessionLocal() as db:
            ai = settings_svc.get_ai(db, self.app.config)
            users = list(db.scalars(select(AssistantUser)))
            prefs = settings_svc.get_scheduling(db)
        counts = defaultdict(int)
        for u in users:
            counts[u.role] += 1
        lines = [f"<b>Status</b>", f"AI model: {esc(ai.model)}",
                 f"Google Calendar: {'connected' if self.app.google.connected else 'not connected'}",
                 f"Bot: {'paused (only you get answers)' if _get_state().get('paused') else 'answering'}",
                 f"Create events without asking: {'no' if prefs.confirm_before_creating else 'yes'}",
                 f"Users: {counts['read_only']} approved, {counts['pending']} waiting, {counts['blocked']} blocked"]
        await self.client.send(chat_id, "\n".join(lines))

    async def _cmd_pause(self, p, chat_id, args) -> None:
        _set_state(paused=True)
        await self.client.send(chat_id, "Paused. Only you get answers until /resume.")

    async def _cmd_resume(self, p, chat_id, args) -> None:
        _set_state(paused=False)
        await self.client.send(chat_id, "Resumed. Approved users get answers again.")

    async def _cmd_newchat(self, p, chat_id, args) -> None:
        with SessionLocal() as db:
            db.add(Conversation(title=f"Telegram · {p.display}"[:200], assistant_user_id=p.user_id, channel="telegram"))
            db.commit()
        await self.client.send(chat_id, "Started a new conversation.")

    def _find(self, db, ref: str | None) -> AssistantUser | None:
        if not ref:
            return None
        if ref.lstrip("-").isdigit():
            return db.scalar(select(AssistantUser).where(AssistantUser.telegram_user_id == int(ref)))
        return db.scalar(select(AssistantUser).where(AssistantUser.username.ilike(ref.lstrip("@"))))

    def _who(self, u: AssistantUser) -> str:
        return esc(u.display_name or u.username or str(u.telegram_user_id)) + \
            (f" (@{esc(u.username)})" if u.username else "") + f" · id <code>{u.telegram_user_id}</code>"

    async def _cmd_pending(self, p, chat_id, args) -> None:
        with SessionLocal() as db:
            waiting = list(db.scalars(select(AssistantUser).where(AssistantUser.role == Role.PENDING.value)))
            owner = rbac.get_owner_id(db)
            waiting = [u for u in waiting if u.telegram_user_id != owner]
            if not waiting:
                await self.client.send(chat_id, "Nobody is waiting for approval.")
            for u in waiting:
                await self.client.send(chat_id, "⏳ " + self._who(u), buttons=self._approval_buttons(u.id))

    async def _cmd_users(self, p, chat_id, args) -> None:
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
            lines = []
            for u in db.scalars(select(AssistantUser).order_by(AssistantUser.role)):
                if u.telegram_user_id == owner:
                    continue
                cats = ", ".join(sorted(x.category for x in u.permissions)) or "nothing"
                lines.append(f"• {self._who(u)}\n   {u.role.replace('_', '-')}: {esc(cats)}")
        await self.client.send(chat_id, "\n".join(lines) if lines else "No other users yet.")

    async def _manage(self, chat_id: int, args, op) -> None:
        with SessionLocal() as db:
            u = self._find(db, args[0] if args else None)
            if u is None:
                await self.client.send(chat_id, "Who? Use their numeric id or @username (see /users).")
                return
            try:
                u = op(db, u.id)
            except Exception as e:  # e.g. trying to change the owner
                await self.client.send(chat_id, esc(str(e)))
                return
            rbac.log_access(db, Principal.local_owner(), f"admin:{op.__name__}:{u.telegram_user_id}", True,
                            "owner (Telegram)", Perm.OWNER_ADMIN)
            tg, line = u.telegram_user_id, f"{self._who(u)} → {u.role.replace('_', '-')}"
        await self.client.send(chat_id, line)
        return tg

    async def _cmd_approve(self, p, chat_id, args) -> None:
        tg = await self._manage(chat_id, args, rbac.approve)
        if tg:
            await self._notify_user(tg, "You've been approved. Send /help to see what I can do.")

    async def _cmd_reject(self, p, chat_id, args) -> None:
        await self._manage(chat_id, args, rbac.reject)

    async def _cmd_block(self, p, chat_id, args) -> None:
        await self._manage(chat_id, args, rbac.block)

    async def _cmd_unblock(self, p, chat_id, args) -> None:
        await self._manage(chat_id, args, rbac.unblock)

    async def _cmd_revoke(self, p, chat_id, args) -> None:
        await self._manage(chat_id, args, rbac.revoke)

    async def _cmd_permissions(self, p, chat_id, args) -> None:
        with SessionLocal() as db:
            u = self._find(db, args[0] if args else None)
            if u is None:
                await self.client.send(chat_id, "Whose permissions? /permissions &lt;id or @username&gt;")
                return
            if u.telegram_user_id == rbac.get_owner_id(db):
                await self.client.send(chat_id, "You're the owner: you have full access.")
                return
            text, buttons = self._permission_view(u)
        await self.client.send(chat_id, text, buttons=buttons)

    def _permission_view(self, u: AssistantUser) -> tuple[str, list]:
        have = {x.category for x in u.permissions}
        buttons = [[{"text": ("✅ " if c.value in have else "▫️ ") + CATEGORY_LABELS[c],
                     "callback_data": f"perm:{u.id}:{c.value}"}] for c in Category]
        note = "" if u.role == Role.READ_ONLY.value else "\n(Approve them first to grant access.)"
        return f"What can {self._who(u)} see? Tap to change.{note}", buttons

    # ---------- approvals & notifications ----------

    def _approval_buttons(self, user_id: int) -> list:
        return [[{"text": "✅ Approve", "callback_data": f"usr:{user_id}:approve"},
                 {"text": "Reject", "callback_data": f"usr:{user_id}:reject"},
                 {"text": "🚫 Block", "callback_data": f"usr:{user_id}:block"}]]

    async def _ask_owner_to_approve(self, principal: Principal) -> None:
        with SessionLocal() as db:
            owner = rbac.get_owner_id(db)
            u = db.get(AssistantUser, principal.user_id)
            req = db.scalar(select(UserApprovalRequest).where(UserApprovalRequest.user_id == u.id)
                            .order_by(UserApprovalRequest.id.desc()))
            first, who = (req.first_message if req else None), self._who(u)
        if owner is None:
            return  # no owner configured yet: they'll appear in the Mac app
        text = f"👤 New person wants to use your assistant:\n{who}"
        if first:
            text += f"\nThey wrote: “{esc(first[:200])}”"
        text += "\nApproving lets them chat; you choose what else they can see afterwards."
        await self._notify_user(owner, text, buttons=self._approval_buttons(principal.user_id))

    async def _notify_user(self, telegram_user_id: int, text: str, buttons=None) -> None:
        try:
            await self.client.send(telegram_user_id, text, buttons=buttons)
        except TelegramError as e:
            log.info("Couldn't message a user (%s)", e.status)  # e.g. they never started the bot

    # ---------- button presses ----------

    async def _callback(self, cq: dict) -> None:
        principal, _ = self._principal(cq["from"])
        data = cq.get("data") or ""
        kind = data.split(":", 1)[0]
        allowed = principal.is_owner
        with SessionLocal() as db:
            rbac.log_access(db, principal, f"button:{kind}", allowed, "owner" if allowed else "owner-only button",
                            Perm.OWNER_WRITE if kind == "act" else Perm.OWNER_ADMIN)
        if not allowed:
            await self.client.answer_callback(cq["id"], "Only the owner can do that.")
            return
        msg = cq.get("message") or {}
        chat_id, message_id = msg.get("chat", {}).get("id"), msg.get("message_id")
        try:
            if kind == "act":
                _, aid, choice = data.split(":")
                r = await resolve_action(int(aid), choice == "c", self.app.notion.client, self.app.gcal,
                                         self.app.gsync, principal=principal)
                status = {"executed": "✅ Done", "rejected": "✖️ Cancelled — nothing changed"}.get(
                    r["status"], f"⚠️ Failed: {esc(r.get('error') or 'unknown error')}")
                await self.client.edit(chat_id, message_id, f"{esc(r['summary'])}\n<b>{status}</b>")
                await self.client.answer_callback(cq["id"])
            elif kind == "usr":
                _, uid, op = data.split(":")
                func = {"approve": rbac.approve, "reject": rbac.reject, "block": rbac.block}[op]
                with SessionLocal() as db:
                    u = func(db, int(uid))
                    rbac.log_access(db, principal, f"admin:{op}:{u.telegram_user_id}", True, "owner (Telegram)",
                                    Perm.OWNER_ADMIN)
                    who, tg = self._who(u), u.telegram_user_id
                    text, buttons = self._permission_view(u) if op == "approve" else (None, None)
                await self.client.edit(chat_id, message_id, f"{who}\n<b>{ {'approve': '✅ Approved', 'reject': 'Rejected', 'block': '🚫 Blocked'}[op] }</b>")
                if op == "approve":
                    await self._notify_user(tg, "You've been approved. Send /help to see what I can do.")
                    await self.client.send(chat_id, text, buttons=buttons)
                await self.client.answer_callback(cq["id"])
            elif kind == "agt":  # agent approval (owner only, checked above)
                _, aid, choice = data.split(":")
                from app.agent.runner import resolve_approval
                try:
                    a = await resolve_approval(self.app, int(aid), choice == "a", via="telegram")
                    label = {"approved": "✅ Approved — done", "rejected": "✖️ Rejected — nothing was done"}.get(
                        a.status, a.status)
                    if a.status == "approved" and (a.result or "").startswith("Error"):
                        label = f"⚠️ Approved, but it failed: {esc(a.result[:200])}"
                    text = f"{esc(a.summary)}\n<b>{label}</b>"
                except (LookupError, ValueError) as e:
                    text = f"<b>{esc(str(e))}</b>"
                await self.client.edit(chat_id, message_id, text)
                await self.client.answer_callback(cq["id"])
            elif kind == "fc":  # flashcard review: show answer / grade
                text, buttons = academic_commands.flashcard_callback(data)
                await self.client.edit(chat_id, message_id, text, buttons)
                await self.client.answer_callback(cq["id"])
            elif kind == "grp":
                _, gid, op = data.split(":")
                title = self._groups().get(gid, {}).get("title", "the group")
                if op == "allow":
                    self._save_group(int(gid), "allowed", record=True)
                    await self.client.send(int(gid), self._hello())
                else:
                    self._save_group(int(gid), None)
                    try:
                        await self.client.call("leaveChat", chat_id=int(gid))
                    except TelegramError:
                        pass
                with SessionLocal() as db:
                    rbac.log_access(db, principal, f"admin:group_{op}:{gid}", True, "owner (Telegram)", Perm.OWNER_ADMIN)
                await self.client.edit(chat_id, message_id, f"{esc(title)}: <b>{'✅ allowed' if op == 'allow' else 'left'}</b>")
                await self.client.answer_callback(cq["id"])
            elif kind == "perm":
                _, uid, cat = data.split(":")
                with SessionLocal() as db:
                    u = db.get(AssistantUser, int(uid))
                    have = [Category(x.category) for x in u.permissions]
                    c = Category(cat)
                    new = [x for x in have if x != c] if c in have else have + [c]
                    u = rbac.set_categories(db, u.id, new)
                    rbac.log_access(db, principal, f"admin:permissions:{u.telegram_user_id}", True, "owner (Telegram)",
                                    Perm.OWNER_ADMIN, c)
                    text, buttons = self._permission_view(u)
                await self.client.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text,
                                       parse_mode="HTML", reply_markup={"inline_keyboard": buttons})
                await self.client.answer_callback(cq["id"], "Updated")
            else:
                await self.client.answer_callback(cq["id"])
        except Exception as e:
            log.warning("Button failed: %s", type(e).__name__)
            await self.client.answer_callback(cq["id"], str(e)[:180] or "That didn't work")
