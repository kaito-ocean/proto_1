"""Interactive replies outside the Mac app: OpenUI trees as plain Markdown (Telegram text) and as pictures.

Text: task and event cards become one line each, checklists ☐ lines, tables a monospace table, charts their numbers.
Pictures: the Mac app draws the same tree it shows on screen (`sudoAI --render-openui`, see macos/App/Main.swift);
the backend gets the app's path from SUDOAI_RENDERER. Without it (tests, a backend started on its own) there are
simply no pictures, and the text still says everything.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.services import settings as settings_svc
from app.services.common import user_tz
from app.services.openui import lang, library

log = logging.getLogger(__name__)

RENDER_TIMEOUT = 20


# ---------- text ----------

def _when(iso: str | None, tz, with_time: bool = True) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(tz)
    except ValueError:
        return ""
    today = datetime.now(tz).date()
    day = ("today" if dt.date() == today else "tomorrow" if (dt.date() - today).days == 1
           else dt.strftime("%a %b %-d"))
    return f"{day} {dt:%H:%M}" if with_time else day


def _num(v: float | None) -> str:
    if v is None:
        return "–"
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}"


VISUAL = ("Table", "BarChart", "LineChart", "PieChart")


def to_markdown(tree: dict | None, tz, skip_visual: bool = False) -> str:
    """One OpenUI tree as Markdown lines (buttons are left out: nothing to tap in a text message).
    skip_visual: a picture follows, so tables and charts (and their headings) aren't repeated as text."""
    if not tree:
        return ""
    out: list[str] = []

    def walk(n: dict) -> None:
        t, p = n.get("type"), n.get("props") or {}
        if skip_visual and t in VISUAL:
            return
        if t in ("Stack", "Card"):
            kids = n.get("children") or []
            if skip_visual and kids and all(k.get("type") in VISUAL + ("TextContent", "Buttons") for k in kids):
                return  # only charts/tables and their titles: all in the picture
            for c in kids:
                walk(c)
        elif t == "TextContent":
            text = p.get("text") or ""
            out.append(f"**{text}**" if p.get("size") in ("large", "large-heavy") else text)
        elif t == "TaskCard":
            task = p.get("task") or {}
            done = task.get("status") == "completed"
            bits = [_when(task.get("due_at"), tz, task.get("due_has_time") is not False)]
            if task.get("priority") in ("urgent", "high"):
                bits.append(task["priority"].capitalize())
            meta = " · ".join(b for b in bits if b)
            out.append(f"{'☑' if done else '☐'} **{task.get('title', '')}**" + (f" — {meta}" if meta else ""))
        elif t == "EventCard":
            e = p.get("event") or {}
            when = "all day" if e.get("all_day") else (
                f"{_when(e.get('start_at'), tz)}–{_when(e.get('end_at'), tz).split(' ')[-1]}")
            out.append(f"📅 **{e.get('title', '')}** — {when}" + (f" · {e['location']}" if e.get("location") else ""))
        elif t == "Checklist":
            out.append(f"**{p.get('title', 'Checklist')}**")
            out.extend(f"☐ {i}" for i in p.get("items") or [])
        elif t == "Table":
            cols = [c["label"] for c in p.get("columns") or []]
            out.append("| " + " | ".join(cols) + " |")
            out.extend("| " + " | ".join(r) + " |" for r in p.get("rows") or [])
        elif t in ("BarChart", "LineChart"):
            labels = p.get("labels") or []
            for s in p.get("series") or []:
                vals = ", ".join(f"{lab} {_num(v)}" for lab, v in zip(labels, s.get("values") or []))
                out.append(f"📊 {s.get('name', '')}: {vals}")
        elif t == "PieChart":
            vals, labels = p.get("values") or [], p.get("labels") or []
            total = sum(vals) or 1
            if p.get("title"):
                out.append(f"**{p['title']}**")
            out.extend(f"• {lab}: {_num(v)} ({round(v / total * 100)}%)" for lab, v in zip(labels, vals))

    walk(tree)
    return "\n".join(out)


def for_telegram(db: Session, reply: str, picture: bool = False) -> tuple[str, list[dict]]:
    """A chat reply for Telegram: each UI block replaced by its text version, plus the drawn trees (for a picture).
    A block that can't be drawn is just dropped (the text around it still answers). picture: one will be sent,
    so charts and tables stay out of the text."""
    tz = user_tz(db)
    parts, trees = [], []
    for kind, chunk in lang.split_reply(lang.tidy_reply(reply or "")):
        if kind == "text":
            parts.append(chunk.strip())
            continue
        r = library.render(db, chunk)
        if r["ok"]:
            trees.append(r["tree"])
            parts.append(to_markdown(r["tree"], tz, skip_visual=picture))
    return "\n\n".join(p for p in parts if p), trees


def merge(trees: list[dict]) -> dict | None:
    if not trees:
        return None
    if len(trees) == 1:
        return trees[0]
    return {"type": "Stack", "props": {"direction": "column"}, "children": trees}


# ---------- pictures ----------

def renderer() -> str | None:
    exe = os.environ.get("SUDOAI_RENDERER")
    return exe if exe and os.path.exists(exe) else None


def picture_request(db: Session, tree: dict, title: str | None = None) -> dict:
    g = settings_svc.get_general(db)
    return {"tree": tree, "title": title, "timezone": str(user_tz(db)), "week_start": g.week_start,
            "date_format": g.date_format, "dark": True}


async def render_png(request: dict[str, Any]) -> bytes | None:
    """The picture, drawn by the Mac app. None when it isn't available or fails (callers send text only)."""
    exe = renderer()
    if exe is None:
        return None
    with tempfile.TemporaryDirectory() as d:
        req, out = Path(d) / "request.json", Path(d) / "picture.png"
        req.write_text(json.dumps(request, default=str))
        try:
            proc = await asyncio.create_subprocess_exec(exe, "--render-openui", str(req), str(out),
                                                        stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.DEVNULL)
            code = await asyncio.wait_for(proc.wait(), RENDER_TIMEOUT)
        except (OSError, asyncio.TimeoutError):
            log.warning("Couldn't draw a picture for Telegram (renderer didn't run)")
            try:
                proc.kill()
            except Exception:
                pass
            return None
        if code != 0 or not out.exists():
            log.warning("Couldn't draw a picture for Telegram (renderer exit %s)", code)
            return None
        return out.read_bytes()
