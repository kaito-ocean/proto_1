"""Messages from Telegram users go through here (the Telegram transport, added next, calls it).

Gate first, AI second: blocked, pending or no-access users never reach the model at all.
Each user has their own private conversation (no mixing of histories).
"""

from collections.abc import AsyncIterator

from sqlalchemy import select

from app.ai.agent import run_turn
from app.db.models import Conversation, Message, utcnow
from app.db.session import SessionLocal
from app.security.rbac import Category, Perm, Principal, Role, log_access

PENDING_TEXT = ("Hi! This is a private assistant. I've asked its owner to approve you; you'll get a message "
                "here once they do.")
NO_ACCESS_TEXT = "Sorry, you don't have access to this assistant."


def gate(principal: Principal) -> str | None:
    """A reply to send instead of using the AI, or None if this person may chat."""
    if principal.role == Role.SUPER_USER:
        return None
    if principal.role == Role.BLOCKED:
        return ""  # silently ignored
    if principal.role == Role.PENDING:
        return PENDING_TEXT
    if Category.GENERAL_AI not in principal.categories:
        return NO_ACCESS_TEXT
    return None


def conversation_for(principal: Principal) -> int:
    with SessionLocal() as db:
        if principal.user_id is None:
            raise ValueError("Telegram users must be registered before chatting")
        # Private chat and each group get separate histories, so nothing private carries over into a group.
        channel = "telegram" if principal.group_chat_id is None else f"telegram_group:{principal.group_chat_id}"
        conv = db.scalar(select(Conversation).where(Conversation.assistant_user_id == principal.user_id,
                                                    Conversation.channel == channel)
                         .order_by(Conversation.id.desc()))
        if conv is None:
            title = f"Telegram · {principal.display}" + (" (group)" if principal.group_chat_id is not None else "")
            conv = Conversation(title=title[:200], assistant_user_id=principal.user_id, channel=channel)
            db.add(conv)
            db.commit()
        return conv.id


async def chat(principal: Principal, text: str, *, llm, opts, notion_client=None, gcal=None,
               gsync=None) -> AsyncIterator[dict]:
    """Same events as the app's chat stream (delta, tool, action, done, error) plus 'gate'."""
    blocked = gate(principal)
    with SessionLocal() as db:
        log_access(db, principal, "chat", blocked is None, "ok" if blocked is None else "gated",
                   Perm.PUBLIC_READ, Category.GENERAL_AI)
    if blocked is not None:
        yield {"type": "gate", "text": blocked}
        return
    conv_id = conversation_for(principal)
    with SessionLocal() as db:
        msg = Message(conversation_id=conv_id, role="user", content=text[:20_000])
        db.add(msg)
        conv = db.get(Conversation, conv_id)
        conv.updated_at = utcnow()
        db.commit()
        msg_id = msg.id
    async for event in run_turn(conv_id=conv_id, user_msg_id=msg_id, llm=llm, opts=opts, notion_client=notion_client,
                                gcal=gcal, gsync=gsync, principal=principal):
        yield event
