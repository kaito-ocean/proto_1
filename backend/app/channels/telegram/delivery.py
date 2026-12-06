"""Telegram delivery: every Push and Reply proto_1 sends on Telegram goes through here (terms: GLOSSARY.md).

A message is Markdown that may contain OpenUI blocks (```openui-lang), plus optionally an extra picture tree.
`prepare` looks the cards up (so a Push shows things as they were when it was written); `send` tries the picture
first and only then chooses the text:
- cards (tasks, events, checklists) always become text lines;
- charts and tables become text only when no picture went out;
- the extra picture tree is picture-only (its sender's text already says what it shows).

Whether a Push goes out at all (quiet hours, daily caps, duplicates, the Telegram switch) is the sender's call.
A message that can't be sent is dropped: every Push is also in the bell.

Two adapters sit at the seam: the chat (`TelegramChat`, or a fake in tests) and the picture drawer
(`openui.text.render_png`: the Mac app, or a fake in tests).
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.channels.telegram.client import TelegramClient, TelegramError
from app.channels.telegram.format import esc, md_to_html, split
from app.services.common import user_tz
from app.services.openui import lang, library
from app.services.openui import text as openui_text

log = logging.getLogger(__name__)

TITLE_MARK = {"assistant": "", "agent": "🤖 ", "reminder": "🔔 "}


class Chat(Protocol):
    """Where a message goes. Raises TelegramError when Telegram refuses."""

    async def send(self, html: str, buttons: list | None = None, reply_to: int | None = None) -> None: ...

    async def send_photo(self, png: bytes, reply_to: int | None = None) -> None: ...


class TelegramChat:
    def __init__(self, client: TelegramClient, chat_id: int):
        self.client, self.chat_id = client, chat_id

    async def send(self, html: str, buttons: list | None = None, reply_to: int | None = None) -> None:
        await self.client.send(self.chat_id, html, buttons=buttons, reply_to=reply_to)

    async def send_photo(self, png: bytes, reply_to: int | None = None) -> None:
        await self.client.send_photo(self.chat_id, png, reply_to=reply_to)


@dataclass
class Outgoing:
    """A message ready to send: its parts with the cards already looked up, and the picture to try."""
    head: str                        # the title line (Telegram HTML), or ""
    parts: list[tuple[str, Any]]     # ("text", Markdown) or ("ui", tree)
    tz: Any
    picture: dict | None = None      # a render request (openui.text.picture_request)
    buttons: list | None = None


def prepare(db: Session, body: str | None, *, title: str | None = None, source: str = "assistant",
            picture: dict | None = None, buttons: list | None = None, pictures: bool = True) -> Outgoing:
    """body: Markdown, maybe with UI blocks (a block that can't be drawn is left out). picture: an extra tree, drawn
    with the body's own blocks. pictures: False where pictures aren't allowed (the Settings switch is checked too).
    source: who is talking ("assistant", "agent" or "reminder"), which sets the title's look."""
    parts: list[tuple[str, Any]] = []
    trees: list[dict] = []
    for kind, chunk in lang.split_reply(lang.tidy_reply(body or "")):
        if kind == "text":
            if chunk.strip():
                parts.append(("text", chunk.strip()))
            continue
        r = library.render(db, chunk)
        if r["ok"]:
            parts.append(("ui", r["tree"]))
            trees.append(r["tree"])
    if picture:
        trees.append(picture)
    request = None
    if trees and pictures and _pictures_on(db):
        request = openui_text.picture_request(db, openui_text.merge(trees), title)
    head = f"{TITLE_MARK.get(source, '')}<b>{esc(title)}</b>" if title else ""
    return Outgoing(head, parts, user_tz(db), request, buttons)


def _pictures_on(db: Session) -> bool:
    from app.services import assistant
    return assistant.get_settings(db).telegram_pictures


def _text(out: Outgoing, drawn: bool) -> str:
    md = "\n\n".join(p for p in (c if kind == "text" else openui_text.to_markdown(c, out.tz, skip_visual=drawn)
                                 for kind, c in out.parts) if p)
    return "\n".join(x for x in (out.head, md_to_html(md) if md else "") if x)


async def send(chat: Chat, out: Outgoing, *, reply_to: int | None = None, prefix: str = "") -> bool:
    """Text first (split to Telegram's size; buttons on the last piece), then the picture. False if nothing went
    out (empty, or Telegram refused: the message is dropped)."""
    png = await openui_text.render_png(out.picture) if out.picture else None
    chunks = split(_text(out, drawn=png is not None)) if out.head or out.parts else []
    if not chunks and not png:
        return False
    try:
        for i, chunk in enumerate(chunks):
            await chat.send(prefix + chunk if i == 0 else chunk,
                            buttons=out.buttons if i == len(chunks) - 1 else None,
                            reply_to=reply_to if i == 0 else None)
        if png:
            await chat.send_photo(png, reply_to=None if chunks else reply_to)
    except TelegramError as e:
        log.info("Couldn't send a Telegram message (%s); dropped", e.status)
        return False
    return True


# ---------- Pushes: queued by senders (often in worker threads), sent by the async loop ----------

class Outbox:
    def __init__(self):
        self._q: deque[Outgoing] = deque(maxlen=50)
        self._lock = threading.Lock()

    def put(self, out: Outgoing) -> None:
        with self._lock:
            self._q.append(out)

    def drain(self) -> list[Outgoing]:
        with self._lock:
            items = list(self._q)
            self._q.clear()
        return items


OUTBOX = Outbox()


def queue(db: Session, title: str, body: str | None, *, source: str = "assistant", picture: dict | None = None,
          buttons: list | None = None) -> None:
    """A Push for the Owner's private chat, sent at the next flush."""
    OUTBOX.put(prepare(db, body, title=title, source=source, picture=picture, buttons=buttons))


async def flush(bot) -> int:
    """Send the queued Pushes. `bot.owner_chat()` is None when the bot isn't running or there's no Owner yet: the
    Pushes are dropped. Returns how many went out."""
    items = OUTBOX.drain()
    chat = bot.owner_chat() if items and bot is not None else None
    if chat is None:
        return 0
    sent = 0
    for out in items:
        sent += await send(chat, out)
    return sent
