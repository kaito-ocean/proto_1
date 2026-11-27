"""Conversations and streaming chat (Server-Sent Events)."""

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.agent import action_out, resolve_action, run_turn
from app.db.models import Conversation, Memory, Message, PendingAction, utcnow
from app.db.session import get_db
from app.schemas.chat import ConversationCreate, ConversationDetail, ConversationOut, ConversationUpdate, SendMessage
from app.services import settings as settings_svc
from app.services.llm.base import ModelOptions

router = APIRouter(tags=["chat"])
log = logging.getLogger(__name__)

DEFAULT_TITLE = "New conversation"


def _get_conv(db: Session, conv_id: int) -> Conversation:
    conv = db.get(Conversation, conv_id)
    if conv is None:
        raise HTTPException(404, f"Conversation {conv_id} not found")
    return conv


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(db: Session = Depends(get_db)):
    """The owner's own conversations (Telegram users' chats are shown under Users & Permissions)."""
    return db.scalars(select(Conversation).where(Conversation.assistant_user_id.is_(None))
                      .order_by(Conversation.updated_at.desc()))


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(data: ConversationCreate, db: Session = Depends(get_db)):
    conv = Conversation(title=data.title or DEFAULT_TITLE)
    db.add(conv)
    db.commit()
    return conv


@router.get("/conversations/{conv_id}", response_model=ConversationDetail)
def get_conversation(conv_id: int, db: Session = Depends(get_db)):
    conv = _get_conv(db, conv_id)
    # Show user messages and assistant text; tool calls/results are internal (actions are listed separately).
    conv_messages = [m for m in conv.messages if m.role == "user" or (m.role == "assistant" and m.content)]
    actions = db.scalars(select(PendingAction).where(PendingAction.conversation_id == conv.id).order_by(PendingAction.id))
    return ConversationDetail.model_validate({**ConversationOut.model_validate(conv).model_dump(),
                                              "messages": conv_messages, "actions": [action_out(a) for a in actions]})


@router.patch("/conversations/{conv_id}", response_model=ConversationOut)
def rename_conversation(conv_id: int, data: ConversationUpdate, db: Session = Depends(get_db)):
    conv = _get_conv(db, conv_id)
    conv.title = data.title
    db.commit()
    return conv


@router.delete("/conversations/{conv_id}", status_code=204)
def delete_conversation(conv_id: int, db: Session = Depends(get_db)):
    db.delete(_get_conv(db, conv_id))
    db.commit()
    return Response(status_code=204)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@router.post("/conversations/{conv_id}/messages")
async def send_message(conv_id: int, data: SendMessage, request: Request, db: Session = Depends(get_db)):
    """Saves the user's message, then streams the reply as SSE events:
    start -> delta* -> done   (or start -> error)."""
    conv = _get_conv(db, conv_id)
    config = request.app.state.config
    ai = settings_svc.get_ai(db, config)

    user_msg = Message(conversation_id=conv.id, role="user", content=data.content)
    db.add(user_msg)
    if conv.title == DEFAULT_TITLE:
        first_line = data.content.strip().splitlines()[0]
        conv.title = first_line[:60] + ("…" if len(first_line) > 60 else "")
    conv.updated_at = utcnow()
    conv.model = ai.model
    db.commit()

    opts = ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=ai.temperature,
                        max_tokens=ai.max_tokens, context_length=ai.context_length, think=ai.think)
    llm = request.app.state.llm
    notion_client = request.app.state.notion.client
    gcal, gsync = request.app.state.gcal, request.app.state.gsync
    conv_id, user_msg_id, title = conv.id, user_msg.id, conv.title

    async def stream():
        yield _sse({"type": "start", "user_message_id": user_msg_id, "title": title})
        async for event in run_turn(conv_id=conv_id, user_msg_id=user_msg_id, llm=llm, opts=opts,
                                    notion_client=notion_client, gcal=gcal, gsync=gsync):
            yield _sse(event)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- confirm / cancel proposed actions ----------

@router.post("/actions/{action_id}/confirm")
async def confirm_action(action_id: int, request: Request):
    try:
        return await resolve_action(action_id, True, request.app.state.notion.client,
                                    request.app.state.gcal, request.app.state.gsync)
    except LookupError:
        raise HTTPException(404, "Action not found")


@router.post("/actions/{action_id}/reject")
async def reject_action(action_id: int, request: Request):
    try:
        return await resolve_action(action_id, False, request.app.state.notion.client,
                                    request.app.state.gcal, request.app.state.gsync)
    except LookupError:
        raise HTTPException(404, "Action not found")


# ---------- memories (review, edit, delete) ----------

class MemoryIn(BaseModel):
    content: str = Field(min_length=3, max_length=500)
    category: str = Field(default="general", max_length=50)


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    content: str
    category: str
    created_at: datetime


@router.get("/memories", response_model=list[MemoryOut])
def list_memories(db: Session = Depends(get_db)):
    return db.scalars(select(Memory).order_by(Memory.id))


@router.post("/memories", response_model=MemoryOut, status_code=201)
def add_memory(data: MemoryIn, db: Session = Depends(get_db)):
    m = Memory(**data.model_dump())
    db.add(m)
    db.commit()
    return m


@router.patch("/memories/{memory_id}", response_model=MemoryOut)
def edit_memory(memory_id: int, data: MemoryIn, db: Session = Depends(get_db)):
    m = db.get(Memory, memory_id)
    if m is None:
        raise HTTPException(404, "Memory not found")
    m.content, m.category = data.content, data.category
    db.commit()
    return m


@router.delete("/memories/{memory_id}", status_code=204)
def delete_memory(memory_id: int, db: Session = Depends(get_db)):
    m = db.get(Memory, memory_id)
    if m is None:
        raise HTTPException(404, "Memory not found")
    db.delete(m)
    db.commit()
    return Response(status_code=204)
