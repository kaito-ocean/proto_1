"""Conversations and streaming chat (Server-Sent Events)."""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.prompts import system_prompt
from app.db.models import Conversation, Message, utcnow
from app.db.session import SessionLocal, get_db
from app.schemas.chat import ConversationCreate, ConversationDetail, ConversationOut, ConversationUpdate, SendMessage
from app.services import settings as settings_svc
from app.services.llm.base import LLMError, ModelOptions

router = APIRouter(tags=["chat"])
log = logging.getLogger(__name__)

DEFAULT_TITLE = "New conversation"
HISTORY_LIMIT = 30  # most recent messages sent to the model; keeps prompts within the context window


def _get_conv(db: Session, conv_id: int) -> Conversation:
    conv = db.get(Conversation, conv_id)
    if conv is None:
        raise HTTPException(404, f"Conversation {conv_id} not found")
    return conv


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(db: Session = Depends(get_db)):
    return db.scalars(select(Conversation).order_by(Conversation.updated_at.desc()))


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(data: ConversationCreate, db: Session = Depends(get_db)):
    conv = Conversation(title=data.title or DEFAULT_TITLE)
    db.add(conv)
    db.commit()
    return conv


@router.get("/conversations/{conv_id}", response_model=ConversationDetail)
def get_conversation(conv_id: int, db: Session = Depends(get_db)):
    conv = _get_conv(db, conv_id)
    # Only show user/assistant turns in the UI; tool messages are internal.
    conv_messages = [m for m in conv.messages if m.role in ("user", "assistant")]
    return ConversationDetail.model_validate({**ConversationOut.model_validate(conv).model_dump(),
                                              "messages": conv_messages})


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
    tz = settings_svc.get_general(db).timezone

    user_msg = Message(conversation_id=conv.id, role="user", content=data.content)
    db.add(user_msg)
    if conv.title == DEFAULT_TITLE:
        first_line = data.content.strip().splitlines()[0]
        conv.title = first_line[:60] + ("…" if len(first_line) > 60 else "")
    conv.updated_at = utcnow()
    conv.model = ai.model
    db.commit()

    history = list(db.scalars(
        select(Message).where(Message.conversation_id == conv.id, Message.role.in_(("user", "assistant")))
        .order_by(Message.id.desc()).limit(HISTORY_LIMIT)))[::-1]
    messages = [{"role": "system", "content": system_prompt(tz)}] + [
        {"role": m.role, "content": m.content} for m in history]
    opts = ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=ai.temperature,
                        max_tokens=ai.max_tokens, context_length=ai.context_length, think=ai.think)
    llm = request.app.state.llm
    conv_id, user_msg_id, title = conv.id, user_msg.id, conv.title

    async def stream():
        yield _sse({"type": "start", "user_message_id": user_msg_id, "title": title})
        parts: list[str] = []
        finished = False
        try:
            async for chunk in llm.stream_chat(messages, opts):
                if chunk.thinking:
                    yield _sse({"type": "thinking", "content": chunk.thinking})
                if chunk.content:
                    parts.append(chunk.content)
                    yield _sse({"type": "delta", "content": chunk.content})
            finished = True
        except LLMError as e:
            yield _sse({"type": "error", "message": str(e)})
            return
        finally:
            # Runs on success, error, and when the client disconnects mid-stream:
            # whatever was generated is saved so history matches what the user saw.
            text = "".join(parts)
            if text:
                with SessionLocal() as s:
                    msg = Message(conversation_id=conv_id, role="assistant", content=text)
                    s.add(msg)
                    c = s.get(Conversation, conv_id)
                    if c:
                        c.updated_at = utcnow()
                    s.commit()
                    saved_id = msg.id
            else:
                saved_id = None
        if finished:
            yield _sse({"type": "done", "assistant_message_id": saved_id})

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
