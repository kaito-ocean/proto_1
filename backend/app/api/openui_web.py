"""The React web app's chat (web/, OpenUI Agent Interface).

Same conversations, tools, confirmations and permissions as the native chat (ai/agent.run_turn), with two
differences: the reply is one OpenUI Lang program for OpenUI's React library (ui="web"), and the wire formats are the
ones OpenUI's browser adapters expect:
- POST /openui-web/chat streams OpenAI Chat Completions chunks (`openAIAdapter`).
- /openui-web/threads/... follow `restStorage`'s conventions, with messages in `openAIMessageFormat`.
"""

import json
import logging
import time
import uuid

from fastapi.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.agent import NOTE_PREFIX, action_out, run_turn
from app.api.chat import DEFAULT_TITLE
from app.db.models import ActionStatus, Conversation, Message, PendingAction, utcnow
from app.db.session import get_db
from app.services import settings as settings_svc
from app.services.llm.base import ModelOptions
from app.services.openui import web as web_ui

router = APIRouter(prefix="/openui-web", tags=["openui-web"])
log = logging.getLogger(__name__)
WEB_MAX_TOKENS = 6144  # a page of cards and lists needs more room than a chat answer


# ---------- helpers ----------

def _text(content) -> str:
    """A message's text: OpenAI content is a string or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _conv(db: Session, thread_id: str) -> Conversation:
    try:
        conv = db.get(Conversation, int(thread_id))
    except ValueError:
        conv = None
    if conv is None or conv.assistant_user_id is not None:  # only the owner's own conversations
        raise HTTPException(404, "Conversation not found")
    return conv


def _thread(conv: Conversation) -> dict:
    return {"id": str(conv.id), "title": conv.title, "createdAt": conv.created_at.isoformat()}


def _title(text: str) -> str:
    first = (text.strip().splitlines() or [""])[0]
    return (first[:60] + ("…" if len(first) > 60 else "")) or DEFAULT_TITLE


def _messages(conv: Conversation) -> list[dict]:
    """The conversation as the web app shows it: each user message, then one assistant reply per turn (a turn's
    text before and after tool calls is merged; the last OpenUI program wins)."""
    out: list[dict] = []
    replies: list[str] = []

    def flush():
        if not replies:
            return
        programs = [r for r in replies if web_ui.is_program(r)]
        content = web_ui.clean(programs[-1]) if programs else web_ui.as_program("\n\n".join(replies))
        out.append({"id": f"a{len(out)}", "role": "assistant", "content": content})
        replies.clear()

    for m in conv.messages:
        if m.role == "user":
            flush()
            out.append({"id": f"u{m.id}", "role": "user", "content": m.content.split(NOTE_PREFIX)[0].rstrip()})  # without the app's note
        elif m.role == "assistant" and m.content and m.content.strip():
            replies.append(m.content)
    flush()
    return out


# ---------- threads (restStorage) ----------

class ThreadCreate(BaseModel):
    messages: list[dict] = []


class ThreadUpdate(BaseModel):
    title: str


@router.get("/threads/get")
def list_threads(db: Session = Depends(get_db)):
    convs = db.scalars(select(Conversation).where(Conversation.assistant_user_id.is_(None))
                       .order_by(Conversation.updated_at.desc()).limit(200))
    return {"threads": [_thread(c) for c in convs]}


@router.post("/threads/create")
def create_thread(data: ThreadCreate, db: Session = Depends(get_db)):
    first = next((_text(m.get("content")) for m in data.messages if m.get("role") == "user"), "")
    conv = Conversation(title=_title(first) if first else DEFAULT_TITLE)
    db.add(conv)
    db.commit()
    return _thread(conv)


@router.get("/threads/get/{thread_id}")
def get_thread(thread_id: str, db: Session = Depends(get_db)):
    return _messages(_conv(db, thread_id))


@router.patch("/threads/update/{thread_id}")
def rename_thread(thread_id: str, data: ThreadUpdate, db: Session = Depends(get_db)):
    conv = _conv(db, thread_id)
    conv.title = data.title.strip()[:200] or conv.title
    db.commit()
    return _thread(conv)


@router.delete("/threads/delete/{thread_id}", status_code=204)
def delete_thread(thread_id: str, db: Session = Depends(get_db)):
    db.delete(_conv(db, thread_id))
    db.commit()
    return Response(status_code=204)


# ---------- chat (fetchLLM + openAIAdapter) ----------

class ChatRequest(BaseModel):
    threadId: str
    messages: list[dict]


def _chunk(cid: str, delta: dict, finish: str | None = None) -> str:
    body = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": "sudoai",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(body)}\n\n"


@router.post("/chat")
async def chat(data: ChatRequest, request: Request, db: Session = Depends(get_db)):
    """Saves the newest user message to the thread, then streams the reply as Chat Completions SSE."""
    conv = _conv(db, data.threadId)
    last = next((m for m in reversed(data.messages) if m.get("role") == "user"), None)
    content = _text(last.get("content")) if last else ""
    if not content.strip():
        raise HTTPException(422, "The message is empty.")
    if len(content) > 20000:
        raise HTTPException(422, "The message is too long (20,000 characters at most).")

    config = request.app.state.config
    ai = settings_svc.get_ai(db, config)
    user_msg = Message(conversation_id=conv.id, role="user", content=content)
    db.add(user_msg)
    if conv.title == DEFAULT_TITLE:
        conv.title = _title(content)
    conv.updated_at = utcnow()
    conv.model = ai.model
    db.commit()

    # Room for the OpenUI prompt (about 9k tokens) on top of the tools and history.
    opts = ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=ai.temperature,
                        max_tokens=max(ai.max_tokens, WEB_MAX_TOKENS), context_length=max(ai.context_length, 24576), think=ai.think)
    app = request.app
    conv_id, user_msg_id = conv.id, user_msg.id
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"

    def error_chunk(detail: str) -> str:
        err = {"message": f"Couldn’t get a reply from the local AI. Check that it’s running (Dashboard › Local AI), "
                          f"then try again. ({detail})", "type": "local_ai_error", "code": 502}
        return f"data: {json.dumps({'error': err})}\n\n"

    async def stream():
        yield _chunk(cid, {"role": "assistant", "content": ""})
        try:
            async for chunk in _relay():
                yield chunk
        except Exception as e:  # the model's connection dropped mid-reply: end the stream with a readable error
            log.warning("Web chat stream failed: %s", e)
            yield error_chunk(type(e).__name__)

    async def _relay():
        """Streams the reply as it comes when it's an OpenUI program. Anything else (plain text from a model that
        ignored the format, or only the "stopped" note) is held and sent at the end as a Markdown block, so the
        web app always has something it can draw."""
        held, mode, notices = "", None, []
        cleaner = web_ui.Cleaner()
        async for event in _events():
            kind = event.get("type")
            if kind == "delta" and event.get("content"):
                piece = event["content"]
                if mode == "program":
                    if out := cleaner.feed(piece):
                        yield _chunk(cid, {"content": out})
                    continue
                held += piece
                start = held.lstrip()
                if start.startswith("```") and "\n" not in start:
                    continue  # wait for the whole fence line before deciding
                body = start.split("\n", 1)[1] if start.startswith("```") else start
                if mode is None and len(body.lstrip()) >= 8:
                    mode = "program" if web_ui.starts_program(body) else "text"
                    if mode == "program" and (out := cleaner.feed(held)):
                        yield _chunk(cid, {"content": out})
            elif kind == "notice":
                notices.append(event["content"])
            elif kind == "error":
                yield error_chunk(event.get("message", ""))
                return
        if mode == "program":
            if out := cleaner.finish():
                yield _chunk(cid, {"content": out})
        else:
            text = "\n\n".join(t for t in [held.strip(), *notices] if t) or (
                "I couldn’t put an answer together. Try asking in smaller parts.")
            yield _chunk(cid, {"content": web_ui.as_program(text)})
        yield _chunk(cid, {}, "stop")
        yield "data: [DONE]\n\n"

    async def _events():
        async for event in run_turn(conv_id=conv_id, user_msg_id=user_msg_id, llm=app.state.llm, opts=opts,
                                    notion_client=app.state.notion.client, gcal=app.state.gcal,
                                    gsync=app.state.gsync, ui="web"):
            yield event

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- live data for OpenUI pages and dashboards (Query / Mutation) ----------

@router.post("/data/{name}")
def page_data(name: str, args: dict | None = None, db: Session = Depends(get_db)):
    """Runs one data tool for an OpenUI page. Reads, plus small reversible writes the user clicked; never deletes."""
    from app.services.common import Invalid, NotFound
    from app.services.openui import page_data as data
    try:
        return data.run(db, name, args or {})
    except KeyError:
        raise HTTPException(404, f"Unknown data tool “{name}”.")
    except (data.DataError, Invalid, NotFound, ValueError) as e:
        db.rollback()
        raise HTTPException(422, str(e))


@router.post("/page-actions/{name}")
async def page_action(name: str, request: Request, args: dict | None = None, db: Session = Depends(get_db)):
    """Edits, deletes and other actions for sudoAI's own pages (never offered to AI dashboards)."""
    from app.services.common import Invalid, NotFound
    from app.services.openui import dashboard3
    from app.services.openui import page_data as data
    fn = data.PAGE_ACTIONS.get(name)
    afn = dashboard3.ASYNC_ACTIONS.get(name)
    if fn is None and afn is None:
        raise HTTPException(404, f"Unknown page action “{name}”.")
    try:
        if afn is not None:
            return await afn(request, db, args or {})
        return await run_in_threadpool(fn, db, args or {})
    except (data.DataError, Invalid, NotFound, ValueError) as e:
        db.rollback()
        raise HTTPException(404 if isinstance(e, NotFound) else 422, str(e))


@router.post("/page-reads/{name}")
async def page_read(name: str, request: Request, args: dict | None = None, db: Session = Depends(get_db)):
    """Reads for sudoAI's own pages that need more than the data tools (the OpenUI copy of the Dashboard)."""
    from app.services.openui import dashboard3, home
    async_reads = {**home.ASYNC_READS, **dashboard3.ASYNC_READS}
    reads = {**home.READS, **dashboard3.READS}
    if name in async_reads:
        return await async_reads[name](request, db, args or {})
    if name in reads:
        return await run_in_threadpool(reads[name], db, args or {})
    raise HTTPException(404, f"Unknown page read “{name}”.")


# ---------- AI dashboards (written once by the model, live data after that) ----------

class DashboardCreate(BaseModel):
    title: str = Field(default="", max_length=120)
    request: str = Field(min_length=3, max_length=2000)


class DashboardEdit(BaseModel):
    change: str = Field(min_length=3, max_length=2000)


class DashboardRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


def _dash_opts(request: Request, db: Session) -> ModelOptions:
    ai = settings_svc.get_ai(db, request.app.state.config)
    return ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=min(ai.temperature, 0.4),
                        max_tokens=max(ai.max_tokens, WEB_MAX_TOKENS), context_length=max(ai.context_length, 24576),
                        think=False)


def _dash_call(fn):
    from app.services.llm.base import LLMError
    from app.services.openui.dashboards import DashboardError
    try:
        return fn()
    except DashboardError as e:
        raise HTTPException(404 if "exist" in str(e) else 422, str(e))
    except LLMError as e:
        raise HTTPException(502, str(e))


@router.get("/dashboards")
def list_dashboards(db: Session = Depends(get_db)):
    from app.services.openui import dashboards
    return {"dashboards": dashboards.list_all(db)}


@router.get("/dashboards/{did}")
def get_dashboard(did: str, db: Session = Depends(get_db)):
    from app.services.openui import dashboards
    return _dash_call(lambda: dashboards.get(db, did))


@router.post("/dashboards")
async def create_dashboard(data: DashboardCreate, request: Request, db: Session = Depends(get_db)):
    """The local model writes the dashboard (can take a minute or two)."""
    from app.services.llm.base import LLMError
    from app.services.openui import dashboards
    try:
        return await dashboards.create(db, request.app.state.llm, _dash_opts(request, db), data.title, data.request)
    except dashboards.DashboardError as e:
        raise HTTPException(422, str(e))
    except LLMError as e:
        raise HTTPException(502, str(e))


@router.post("/dashboards/{did}/edit")
async def edit_dashboard(did: str, data: DashboardEdit, request: Request, db: Session = Depends(get_db)):
    from app.services.llm.base import LLMError
    from app.services.openui import dashboards
    try:
        return await dashboards.edit(db, request.app.state.llm, _dash_opts(request, db), did, data.change)
    except dashboards.DashboardError as e:
        raise HTTPException(404 if "exist" in str(e) else 422, str(e))
    except LLMError as e:
        raise HTTPException(502, str(e))


@router.patch("/dashboards/{did}")
def rename_dashboard(did: str, data: DashboardRename, db: Session = Depends(get_db)):
    from app.services.openui import dashboards
    return _dash_call(lambda: dashboards.rename(db, did, data.title))


@router.delete("/dashboards/{did}", status_code=204)
def delete_dashboard(did: str, db: Session = Depends(get_db)):
    from app.services.openui import dashboards
    _dash_call(lambda: dashboards.delete(db, did))


# ---------- changes waiting for the user's OK ----------

@router.get("/actions/pending")
def pending_actions(db: Session = Depends(get_db)):
    """Changes the AI proposed that still need Confirm or Reject (newest first). The web app shows them in a bar
    and answers with POST /api/actions/{id}/confirm or /reject (the same checks as the native chat)."""
    rows = db.scalars(select(PendingAction).join(Conversation, PendingAction.conversation_id == Conversation.id)
                      .where(PendingAction.status == ActionStatus.pending, Conversation.assistant_user_id.is_(None))
                      .order_by(PendingAction.id.desc()).limit(20))
    return [{**action_out(a), "conversation_id": a.conversation_id} for a in rows]
