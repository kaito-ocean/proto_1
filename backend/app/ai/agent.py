"""The chat agent loop: stream the model's reply, run read tools, turn write tools into confirm cards."""

import json
import logging
import re
from datetime import datetime
from collections.abc import AsyncIterator
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from app.ai.prompts import guest_system_prompt, system_prompt
from app.ai.routing import rule_topics, select_tools
from app.ai.tools import TOOLS, ToolContext, ToolError, describe, execute, parse_args, tool_schemas
from app.db.models import ActionStatus, Conversation, Memory, Message, PendingAction, utcnow
from app.db.session import SessionLocal
from app.security.rbac import Principal
from app.services import settings as settings_svc
from app.services.common import user_tz
from app.services.dashboard import today_summary
from app.services.llm.base import LLMError, ModelOptions
from app.services.openui import lang as openui_lang
from app.services.openui import library as openui_library
from app.services.openui import web as openui_web

log = logging.getLogger(__name__)

MAX_ROUNDS = 6  # model calls per user message (each tool round is one)
HISTORY_LIMIT = 40
TOOL_RESULT_LIMIT = 6000  # characters of a tool result sent to the model


# Phrases that only make sense if a change was proposed (or made) in this turn.
_PROMISE = re.compile(r"confirm (it |them |these |this |the [a-z ]+)?below|i(?:'ve| have) proposed|i'?ll propose|"
                      r"proposing:|press confirm|\bi propose|\bi proposed|please confirm|"
                      r"do you (want to )?confirm|would you like to confirm|confirm (to add|to delete|this addition)",
                      re.I)
_CLAIM = re.compile(r"\b(i(?:'ve| have)|i) (added|created|logged|scheduled|deleted|saved|updated|marked)\b", re.I)

NUDGE = ("[Automatic check by the app, not the user] Your last reply mentions proposing or making changes, "
         "but you did not call any tool, so nothing was proposed and nothing changed. If changes are needed, "
         "call the tools now. Otherwise reply with one short sentence correcting what you said.")


_UI_WORDS = re.compile(r"[^.!?\n]*\b(checklist|card|cards|overview|summary)\b[^.!?\n]*", re.I)
_UI_BLOCK = re.compile(r"```openui.*?(?:```|\Z)", re.S)


CHARTS_HINT = "Charts in an openui-lang block"
WEB_TOOL_ROUNDS = 3  # web app: rounds that may call tools before the model must answer
WEB_ANSWER_NOW = ("[Automatic note from the app, not the user] You have enough data. Do not call any more tools. "
                  "Write the reply now as one openui-lang program (root = Stack([...]) first), using only the tool "
                  "results above and any ready-made chart lines they offered.")
ASKS_FOR_CHART = re.compile(r"\b(charts?|graphs?|plots?|visual(?:i[sz]e)?|pictures?|diagrams?|donut|pie)\b", re.I)


def charts_block(chunks: list[str]) -> str:
    """Ready-made chart lines from tool results as one OpenUI block (names kept unique)."""
    lines, names = [], []
    for n, chunk in enumerate(chunks[:2]):
        for line in chunk.strip().splitlines():
            if " = " not in line:
                continue
            name, expr = line.split(" = ", 1)
            name = f"{name.strip()}{n or ''}"
            names.append(name)
            lines.append(f"{name} = {expr}")
    return openui_lang.block(f"root = Stack([{', '.join(names)}])\n" + "\n".join(lines))


CHART_TYPES = {"BarChart", "LineChart", "PieChart"}


def _draws_chart(db, text: str) -> bool:
    """Whether the reply has a UI block that really draws a chart (a block the model broke doesn't count)."""
    def has(n: dict) -> bool:
        return n.get("type") in CHART_TYPES or any(has(c) for c in n.get("children") or [])
    for kind, src in openui_lang.split_reply(text):
        if kind == "ui":
            r = openui_library.render(db, src)
            if r["ok"] and has(r["tree"]):
                return True
    return False


def needs_nudge(text: str, proposed_any: bool) -> bool:
    # "I've created a checklist" (an interactive reply) is not a claimed data change.
    text = _UI_WORDS.sub("", _UI_BLOCK.sub("", text))
    return not proposed_any and bool(_PROMISE.search(text) or _CLAIM.search(text))


def action_out(pa: PendingAction) -> dict:
    tool = TOOLS.get(pa.tool_name)
    result = pa.result or {}
    return {"id": pa.id, "tool": pa.tool_name, "summary": pa.summary, "status": pa.status.value,
            "destructive": bool(tool and tool.destructive), "message_id": pa.message_id,
            "error": result.get("error")}


def _snapshot(db, tz) -> str:
    try:
        s = today_summary(db)
    except Exception:  # never let the snapshot break chat
        log.exception("snapshot failed")
        return ""
    lines = [f"Tasks: {s.task_counts.open} open, {s.task_counts.overdue} overdue, {s.task_counts.due_today} due today."]
    if s.schedule:
        lines.append("Today: " + "; ".join(f"{i.start_at.astimezone(tz):%H:%M} {i.title}" for i in s.schedule[:8]))
    else:
        lines.append("Today: nothing scheduled.")
    if s.habits:
        done = sum(1 for h in s.habits if h.stats.done_today)
        lines.append(f"Habits: {done}/{len(s.habits)} done today.")
    if s.assignments:
        lines.append(f"Assignments due in 14 days: {len(s.assignments)}.")
    return "\n".join(lines)


NOTE_PREFIX = "[Note from the app, not the user: "
_NOTE = re.compile(r"\n\n\[Note from the app, not the user: .*\]\s*$", re.S)


def strip_note(text: str) -> str:
    """The app's note (time, snapshot) is saved with each message for the model; people never see it."""
    return _NOTE.sub("", text or "")


OLD_TURNS_FULL = 2          # tool results of the last N user turns are kept in full
OLD_TOOL_RESULT_LIMIT = 700  # older ones are shortened (deterministically, so the prompt stays reusable)


def _recent_turn_start(rows, turns: int) -> int:
    seen = 0
    for i in range(len(rows) - 1, -1, -1):
        if rows[i].role == "user":
            seen += 1
            if seen == turns:
                return i
    return 0


def _history(db, conv_id: int) -> list[dict]:
    rows = list(db.scalars(select(Message).where(Message.conversation_id == conv_id)
                           .order_by(Message.id.desc()).limit(HISTORY_LIMIT)))[::-1]
    while rows and rows[0].role != "user":  # never start mid tool-exchange
        rows.pop(0)
    out = []
    recent_from = _recent_turn_start(rows, OLD_TURNS_FULL)
    for i, m in enumerate(rows):
        if m.role == "tool":
            content = m.content[:TOOL_RESULT_LIMIT]
            if i < recent_from and len(content) > OLD_TOOL_RESULT_LIMIT:
                # older result: shortened, but still valid JSON (and the same every time, so it stays reusable)
                content = json.dumps({"earlier_result_shortened": m.content[:OLD_TOOL_RESULT_LIMIT] + " …"})
            out.append({"role": "tool", "tool_name": m.tool_name or "", "content": content})
        elif m.role == "assistant" and m.tool_calls:
            out.append({"role": "assistant", "content": m.content, "tool_calls": m.tool_calls})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def _call_label(name: str, result: dict | None, error: str | None) -> str:
    if error:
        return f"{name}: {error}"
    counts = [f"{len(v)} {k.replace('_', ' ')}" for k, v in (result or {}).items() if isinstance(v, list)]
    return name.replace("_", " ") + (f" ({', '.join(counts)})" if counts else "")


async def _video_command(conv_id: int, user_msg_id: int, llm, opts, principal: Principal) -> str | None:
    """Saving videos ("save this video for later: <link>") and "undo" are handled here, reliably and without waiting
    for the model to pick a tool. Only for the owner in a private chat; a bare link without a request isn't saved."""
    from datetime import timedelta
    from app.db.models import SavedVideo
    from app.services import videos
    with SessionLocal() as db:
        msg = db.get(Message, user_msg_id)
        text = (msg.content if msg else "").split(NOTE_PREFIX)[0]
        if videos.wants_undo(text):
            last = db.scalar(select(Message).where(Message.conversation_id == conv_id, Message.role == "assistant")
                             .order_by(Message.id.desc()))
            recent = db.scalar(select(SavedVideo).where(SavedVideo.added_via.in_(("chat", "telegram")),
                                                        SavedVideo.created_at >= utcnow() - timedelta(minutes=15))
                               .order_by(SavedVideo.id.desc()))
            if last and last.content.startswith("Saved to your Video library") and recent:
                title = recent.title
                videos.remove(db, recent)
                return f"Removed “{title}” from your Video library."
            return None
        if not videos.wants_to_save(text):
            return None
        urls = videos.find_urls(text)
        if not urls:  # "save this video" right after sending a link
            for m in db.scalars(select(Message).where(Message.conversation_id == conv_id, Message.role == "user",
                                                      Message.id < user_msg_id).order_by(Message.id.desc()).limit(4)):
                urls = videos.find_urls(m.content.split(NOTE_PREFIX)[0])
                if urls:
                    break
        if not urls:
            return "Send me the YouTube link and I'll save it to your Video library."
        replies = []
        via = "telegram" if principal.telegram_user_id is not None else "chat"
        for url in dict.fromkeys(urls[:5]):
            try:
                r = await videos.save(db, url, llm=llm, opts=opts, via=via, hint=text)
                replies.append(videos.reply_for(r))
            except videos.VideoError as e:
                replies.append(f"{e} ({url})")
        return "\n\n".join(replies)


async def run_turn(*, conv_id: int, user_msg_id: int, llm, opts: ModelOptions, notion_client,
                   gcal=None, gsync=None, principal: Principal | None = None,
                   ui: str = "native") -> AsyncIterator[dict]:
    """Yields SSE events: delta, thinking, tool, action, done, error.

    ui="web": the reply is a whole OpenUI Lang program for the web app (React renderer, built-in library), so
    the native app's chart helpers (ready-made chart lines in tool results, the chart fallback) are left out."""
    web = ui == "web"
    principal = principal or Principal.local_owner()
    if principal.is_owner and principal.group_chat_id is None:
        reply = await _video_command(conv_id, user_msg_id, llm, opts, principal)
        if reply is not None:
            with SessionLocal() as db:
                m = Message(conversation_id=conv_id, role="assistant", content=reply)
                db.add(m)
                conv = db.get(Conversation, conv_id)
                if conv:
                    conv.updated_at = utcnow()
                db.commit()
                mid = m.id
            yield {"type": "tool", "name": "save_video", "status": "ok", "label": "Video library"}
            yield {"type": "delta", "content": reply}
            yield {"type": "done", "assistant_message_id": mid}
            return
    with SessionLocal() as db:
        tz = user_tz(db)
        principal = principal or Principal.local_owner()
        general = settings_svc.get_general(db)
        memories = [m.content for m in db.scalars(select(Memory).order_by(Memory.id))] if principal.private else []
        # Rebuilt for every message, so a name change in Settings applies from the next message on.
        history = _history(db, conv_id)
        offered = select_tools(history)  # only the tools this message is about: much less for the model to read
        if principal.private:
            prompt = system_prompt(general.timezone, memories=memories, user_name=general.user_name,
                                   topics=rule_topics(offered),
                                   google_calendar=bool(gcal is not None and gcal.auth.connected),
                                   openui="web" if web else openui_library.enabled_for(principal))
        else:  # guests and group chats: no memories, no snapshot of the owner's day, nothing personal in the prompt
            prompt = guest_system_prompt(general.timezone, principal, owner_name=general.user_name)
        messages = [{"role": "system", "content": prompt}] + history
        if messages[-1]["role"] == "user":
            # Things that change from message to message (time, today's snapshot) go in a note on the newest message
            # (sent to the model only, never saved). Everything before it stays the same between messages, so
            # Ollama reuses its earlier work instead of re-reading the whole prompt. Small models also copy names
            # from earlier replies; the name instruction here makes a change in Settings stick immediately.
            note = [f"it is now {datetime.now(tz):%A %H:%M}"]
            if principal.private:
                snap = _snapshot(db, tz)
                if snap:
                    note.append("snapshot of today (use tools for details): " + snap.replace("\n", " "))
                if general.user_name:
                    note.append(f"address the user as {general.user_name}")
            text = "\n\n" + NOTE_PREFIX + "; ".join(note) + ".]"
            messages[-1] = {**messages[-1], "content": messages[-1]["content"] + text}
            # Saved with the message (hidden wherever messages are shown), so the next turn replays exactly the same
            # history and Ollama can reuse it instead of re-reading everything after this message.
            saved = db.get(Message, user_msg_id)
            if saved is not None and NOTE_PREFIX not in saved.content:
                saved.content += text
                db.commit()
        google_on = bool(gcal is not None and gcal.auth.connected)
        if google_on and gsync is not None:
            await gsync.ensure_fresh()  # so cards and answers describe current calendar data
        tools = tool_schemas(notion_client is not None, google_on, principal, only=offered)
        ctx = ToolContext(db=db, tz=tz, notion=notion_client, gcal=gcal, gsync=gsync, principal=principal)
        proposed: dict[str, int] = {}  # dedupe identical proposals within one turn
        ready_charts: list[str] = []  # OpenUI lines tools offered ("show_as"), added if a chart was asked for
        turn_text: list[str] = []
        last_text_id = None
        wrote_text = False  # separates text from different rounds with a blank line
        nudged = False

        for _round in range(MAX_ROUNDS):
            text, calls = [], []
            round_tools = tools
            if web and _round >= WEB_TOOL_ROUNDS:
                # Small models with the long OpenUI prompt tend to keep looking things up (week after week) and
                # never answer. After a few lookups: no more tools, write the reply from what's there.
                round_tools = None
                if _round == WEB_TOOL_ROUNDS:
                    messages.append({"role": "user", "content": WEB_ANSWER_NOW})
            try:
                async for chunk in llm.stream_chat(messages, opts, tools=round_tools):
                    if chunk.thinking:
                        yield {"type": "thinking", "content": chunk.thinking}
                    if chunk.content:
                        piece = chunk.content
                        if not text and wrote_text:
                            piece = "\n\n" + piece.lstrip()
                        text.append(piece)
                        yield {"type": "delta", "content": piece}
                    calls += chunk.tool_calls
            except LLMError as e:
                yield {"type": "error", "message": str(e)}
                return
            finally:
                content = openui_lang.tidy_reply("".join(text))
                wrote_text = wrote_text or bool(content.strip())
                turn_text.append(content)
                if content or calls:
                    msg = Message(conversation_id=conv_id, role="assistant", content=content,
                                  tool_calls=[{"function": c["function"]} for c in calls] or None)
                    db.add(msg)
                    db.commit()
                    if content:
                        last_text_id = msg.id

            if not calls:
                if not nudged and needs_nudge(content, bool(proposed)):
                    # The model said it proposed/did something without calling a tool. Ask it once to fix that.
                    nudged = True
                    log.info("Nudging model: promised changes without tool calls")
                    messages.append({"role": "assistant", "content": content})
                    messages.append({"role": "user", "content": NUDGE})
                    continue
                break
            messages.append({"role": "assistant", "content": content,
                             "tool_calls": [{"function": c["function"]} for c in calls]})

            for call in calls:
                fn = call.get("function", {})
                name, raw = fn.get("name", ""), fn.get("arguments", {})
                tool = TOOLS.get(name)
                if tool is not None and name not in offered:
                    # The model knew a tool we didn't show this time: still allowed (checked like any other);
                    # show its whole group from now on.
                    offered |= select_tools([{"role": "assistant", "tool_calls": [call]}])
                    tools = tool_schemas(notion_client is not None, google_on, principal, only=offered)
                result: dict[str, Any]
                if tool is None:
                    result = {"error": f"Unknown tool '{name}'"}
                    yield {"type": "tool", "name": name, "status": "error", "label": result["error"]}
                else:
                    try:
                        args = parse_args(tool, raw, tz)
                        if tool.kind == "read":
                            result = await execute(tool, ctx, args)
                            yield {"type": "tool", "name": name, "status": "done", "label": _call_label(name, result, None)}
                        else:
                            key = name + json.dumps(args.model_dump(mode="json"), sort_keys=True)
                            if key not in proposed and tool.auto_execute and tool.auto_execute(ctx):
                                # The user turned confirmation off for this kind of change: do it now,
                                # and still show a card (already done) so nothing happens silently.
                                summary = describe(tool, ctx, args)
                                result = await execute(tool, ctx, args)
                                pa = PendingAction(conversation_id=conv_id, message_id=user_msg_id, tool_name=name,
                                                   arguments=args.model_dump(mode="json", exclude_unset=True),
                                                   summary=summary[:500], status=ActionStatus.executed, result=result)
                                db.add(pa)
                                db.commit()
                                proposed[key] = pa.id
                                yield {"type": "action", "action": action_out(pa)}
                            elif key in proposed:
                                pa = db.get(PendingAction, proposed[key])
                            else:
                                summary = describe(tool, ctx, args)
                                pa = PendingAction(conversation_id=conv_id, message_id=user_msg_id, tool_name=name,
                                                   arguments=args.model_dump(mode="json", exclude_unset=True),
                                                   summary=summary[:500])
                                db.add(pa)
                                db.commit()
                                proposed[key] = pa.id
                                yield {"type": "action", "action": action_out(pa)}
                            # Tell the model the real state of this action.
                            if pa.status == ActionStatus.executed:
                                result = {"status": "executed", "summary": pa.summary, **(pa.result or {})}
                            else:
                                result = {"status": "proposed_awaiting_user_confirmation", "action_id": pa.id,
                                          "summary": pa.summary, "note": "Not done yet. The user must press Confirm."}
                    except ValidationError as e:
                        errs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
                        result = {"error": f"Invalid arguments: {errs}"}
                        yield {"type": "tool", "name": name, "status": "error", "label": f"{name}: invalid arguments"}
                    except (ToolError, json.JSONDecodeError) as e:
                        result = {"error": str(e)}
                        yield {"type": "tool", "name": name, "status": "error", "label": _call_label(name, None, str(e))}
                    except Exception:  # never let one tool break the whole reply
                        log.exception("Tool %s failed unexpectedly", name)
                        db.rollback()
                        result = {"error": "That step failed unexpectedly. Tell the user it didn't work; don't retry it."}
                        yield {"type": "tool", "name": name, "status": "error", "label": f"{name}: failed"}
                show_as = result.get("show_as") if isinstance(result, dict) else None
                if web and isinstance(show_as, str):
                    # The web library draws charts with the same BarChart/LineChart/Series lines; card hints
                    # (TaskCard, EventCard) are native-only, so they are dropped.
                    web_charts = openui_web.web_charts(show_as) if show_as.startswith(CHARTS_HINT) else None
                    if web_charts:
                        result["show_as"] = web_charts
                    else:
                        result.pop("show_as", None)
                    show_as = None
                if isinstance(show_as, str) and show_as.startswith(CHARTS_HINT):
                    ready_charts.append(show_as.split("\n", 1)[1])
                payload = json.dumps(result, default=str)
                db.add(Message(conversation_id=conv_id, role="tool", tool_name=name, content=payload))
                db.commit()
                messages.append({"role": "tool", "tool_name": name, "content": payload[:TOOL_RESULT_LIMIT]})
        else:
            note = "\n\n*(Stopped: too many tool steps for one message. Try asking in smaller parts.)*"
            db.add(Message(conversation_id=conv_id, role="assistant", content=note))
            # The web app draws only OpenUI programs: it gets the note separately and shows it if nothing was drawn.
            yield {"type": "notice", "content": note.strip()} if web else {"type": "delta", "content": note}

        if not web and ready_charts and openui_library.enabled_for(principal) and not _draws_chart(db, "\n".join(turn_text)):
            asked = db.get(Message, user_msg_id)
            if asked is not None and ASKS_FOR_CHART.search(asked.content.split(NOTE_PREFIX)[0]):
                # Asked for a chart, the tools had one ready, but the model wrote text: add the real charts.
                piece = "\n\n" + charts_block(ready_charts)
                target = db.get(Message, last_text_id) if last_text_id else None
                if target is not None:
                    target.content += piece
                else:
                    target = Message(conversation_id=conv_id, role="assistant", content=piece.strip())
                    db.add(target)
                    db.flush()
                    last_text_id = target.id
                yield {"type": "delta", "content": piece}

        conv = db.get(Conversation, conv_id)
        if conv:
            conv.updated_at = utcnow()
        db.commit()
        yield {"type": "done", "assistant_message_id": last_text_id}


async def resolve_action(action_id: int, confirm: bool, notion_client, gcal=None, gsync=None,
                         principal: Principal | None = None) -> dict:
    """Run (or cancel) a proposed action and record the real outcome in the conversation."""
    with SessionLocal() as db:
        pa = db.get(PendingAction, action_id)
        if pa is None:
            raise LookupError("Action not found")
        if pa.status != ActionStatus.pending:
            return action_out(pa)  # already handled: confirming twice never runs it twice
        tool = TOOLS[pa.tool_name]
        tz = user_tz(db)
        if not confirm:
            pa.status = ActionStatus.rejected
            note = {"status": "cancelled_by_user", "summary": pa.summary}
        else:
            try:
                args = parse_args(tool, pa.arguments, tz)
                ctx = ToolContext(db=db, tz=tz, notion=notion_client, gcal=gcal, gsync=gsync,
                                  principal=principal or Principal.local_owner())
                result = await execute(tool, ctx, args)  # permission checked again here, by the confirmer
                pa.status, pa.result = ActionStatus.executed, result
                note = {"status": "confirmed_and_executed", "summary": pa.summary, "result": result}
            except (ToolError, ValidationError) as e:
                db.rollback()
                pa = db.get(PendingAction, action_id)
                pa.status, pa.result = ActionStatus.failed, {"error": str(e)}
                note = {"status": "failed", "summary": pa.summary, "error": str(e)}
        db.add(Message(conversation_id=pa.conversation_id, role="tool", tool_name=pa.tool_name,
                       content=json.dumps(note, default=str)))
        db.commit()
        return action_out(pa)
