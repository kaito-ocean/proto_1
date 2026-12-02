"""To-Do helpers. Everything here is a suggestion the user accepts or ignores; nothing changes on its own.

Break into subtasks and Suggest priority use the local model (Ollama) with a plain fallback;
What next and Plan my day are deterministic, built from real deadlines, priorities and free time.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Priority, Task, TaskStatus, utcnow
from app.services.common import day_bounds, local_today, user_tz

RANK = {Priority.low: 0, Priority.medium: 1, Priority.high: 2, Priority.urgent: 3}
LABEL = {"low": "Low", "medium": "Normal", "high": "High", "urgent": "Urgent"}


class AIUnavailable(Exception):
    pass


async def _ask(llm, opts, system: str, user: str) -> dict:
    parts: list[str] = []

    async def run():
        async for ch in llm.stream_chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                        opts):
            if ch.content:
                parts.append(ch.content)
    try:
        await asyncio.wait_for(run(), 90)
    except Exception as e:  # Ollama off, model missing, timeout
        raise AIUnavailable(str(e) or "The local AI didn't answer") from e
    m = re.search(r"\{.*\}", "".join(parts), re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except ValueError:
        return {}


def _facts(t: Task, tz) -> str:
    lines = [f"Task: {t.title}"]
    if t.description:
        lines.append(f"Notes: {t.description[:1500]}")
    if t.due_at:
        lines.append(f"Due: {t.due_at.astimezone(tz):%A %d %B %Y %H:%M}")
    if t.project:
        lines.append(f"Project: {t.project.name}")
    if t.estimated_minutes:
        lines.append(f"Estimate: {t.estimated_minutes} min")
    return "\n".join(lines)


SUBTASKS_PROMPT = """You break a to-do item into small, concrete next steps.
Reply with JSON only: {"steps": ["...", "..."]}. 3 to 7 steps, each under 10 words, starting with a verb,
in the order they'd be done. Don't repeat the task title as a step. Use the task's language."""


async def suggest_subtasks(db: Session, task: Task, llm, opts) -> list[str]:
    existing = {s.title.lower() for s in task.subtasks}
    data = await _ask(llm, opts, SUBTASKS_PROMPT, _facts(task, user_tz(db)))
    steps = data.get("steps") if isinstance(data, dict) else None
    out = []
    for s in steps if isinstance(steps, list) else []:
        s = " ".join(str(s).split()).strip(" -•.")[:120]
        if s and s.lower() not in existing and s.lower() != task.title.lower() and s not in out:
            out.append(s)
    if not out:
        raise AIUnavailable("The AI didn't suggest any steps. Try again, or add them yourself.")
    return out[:7]


PRIORITY_PROMPT = """You suggest a priority for a to-do item: low, normal, high or urgent.
Urgent = must happen today or very serious consequences. High = important with a near deadline.
Normal = ordinary. Low = nice to have. Consider the deadline relative to now.
Reply with JSON only: {"priority": "high", "reason": "one short sentence"}"""


def _rule_priority(t: Task, now: datetime) -> tuple[str, str]:
    if t.due_at is None:
        return "medium", "No deadline, so Normal is a good default."
    hours = (t.due_at - now).total_seconds() / 3600
    if hours < 0:
        return "urgent", "It's already overdue."
    if hours < 24:
        return "high", "It's due within a day."
    if hours < 72:
        return "high", "It's due in the next few days."
    return "medium", "The deadline is more than three days away."


async def suggest_priority(db: Session, task: Task, llm, opts) -> dict:
    tz = user_tz(db)
    now = utcnow()
    try:
        data = await _ask(llm, opts, PRIORITY_PROMPT, f"Now: {now.astimezone(tz):%A %d %B %Y %H:%M}\n"
                                                      + _facts(task, tz))
        p = str(data.get("priority", "")).lower().strip()
        p = {"normal": "medium"}.get(p, p)
        if p in LABEL:
            return {"priority": p, "label": LABEL[p], "reason": str(data.get("reason") or "")[:200], "source": "ai"}
    except AIUnavailable:
        pass
    p, why = _rule_priority(task, now)
    return {"priority": p, "label": LABEL[p], "reason": why, "source": "rules"}


def _score(t: Task, now: datetime, end_today: datetime) -> tuple:
    overdue = t.due_at is not None and t.due_at < now and t.due_has_time is not False
    today = t.due_at is not None and t.due_at < end_today
    return (not overdue, -RANK[t.priority], not today, t.due_at is None, t.due_at or now,
            t.estimated_minutes or 30)


def _why(t: Task, now: datetime, end_today: datetime, tz) -> str:
    bits = []
    if t.due_at and t.due_at < now and t.due_has_time is not False:
        bits.append("it's overdue")
    elif t.due_at and t.due_at < end_today:
        bits.append("it's due today" + (f" at {t.due_at.astimezone(tz):%-I:%M %p}" if t.due_has_time is not False else ""))
    elif t.due_at:
        bits.append(f"it's due {t.due_at.astimezone(tz):%A %-d %b}")
    if t.priority in (Priority.high, Priority.urgent):
        bits.append(f"it's {LABEL[t.priority.value].lower()} priority")
    if t.subtasks:
        done = sum(1 for s in t.subtasks if s.done)
        if 0 < done < len(t.subtasks):
            bits.append(f"you're {done} of {len(t.subtasks)} steps in")
    if not bits:
        return "Nothing is pressing, so this is a good one to make progress on."
    return "Because " + ", and ".join([", ".join(bits[:-1]), bits[-1]] if len(bits) > 1 else bits) + "."


def what_next(db: Session) -> dict | None:
    tz = user_tz(db)
    now = utcnow()
    _, end_today = day_bounds(local_today(tz), tz)
    open_tasks = list(db.scalars(select(Task).where(Task.status != TaskStatus.completed)))
    if not open_tasks:
        return None
    running = [t for t in open_tasks if t.status == TaskStatus.in_progress]
    t = running[0] if running else min(open_tasks, key=lambda x: _score(x, now, end_today))
    why = "You've already started it." if running else _why(t, now, end_today, tz)
    return {"task_id": t.id, "title": t.title, "reason": why}


def plan_day(db: Session) -> dict:
    """Fit today's most important open tasks into today's free time (from the calendar), in order."""
    from app.services import schedule as schedule_svc
    tz = user_tz(db)
    now = utcnow()
    today = local_today(tz)
    start, end = day_bounds(today, tz)
    items = schedule_svc.get_schedule(db, start, end, tz)
    slots = [(max(s, now.astimezone(tz)), e) for s, e in schedule_svc.free_slots(items, today, tz) if e > now]
    slots = [[s, e] for s, e in slots if (e - s).total_seconds() >= 15 * 60]
    cands = [t for t in db.scalars(select(Task).where(Task.status != TaskStatus.completed))
             if (t.due_at and t.due_at < end + timedelta(days=2)) or t.priority in (Priority.high, Priority.urgent)
             or t.due_at is None]
    cands.sort(key=lambda x: _score(x, now, end))
    blocks, skipped = [], []
    for t in cands:
        need = max(15, min(t.estimated_minutes or 30, 180) - (t.tracked_seconds or 0) // 60)
        for slot in slots:
            if (slot[1] - slot[0]).total_seconds() >= need * 60:
                s = slot[0]
                e = s + timedelta(minutes=need)
                blocks.append({"task_id": t.id, "title": t.title, "priority": t.priority.value,
                               "start_at": s.isoformat(), "end_at": e.isoformat(), "minutes": need,
                               "estimated": bool(t.estimated_minutes)})
                slot[0] = e + timedelta(minutes=5)  # a short breather between tasks
                break
        else:
            if t.due_at and t.due_at < end:
                skipped.append({"task_id": t.id, "title": t.title})
        if len(blocks) >= 8:
            break
    free = sum(int((e - s).total_seconds() // 60) for s, e in
               [(max(s, now.astimezone(tz)), e) for s, e in schedule_svc.free_slots(items, today, tz) if e > now])
    if not blocks:
        summary = ("No free time left today." if not slots else "Nothing to plan — no open tasks need today.")
    else:
        summary = f"{len(blocks)} task{'s' if len(blocks) != 1 else ''} fit into your {free // 60}h {free % 60}m of free time."
    if skipped:
        summary += f" {len(skipped)} due today didn't fit."
    return {"blocks": blocks, "skipped": skipped, "free_minutes": free, "summary": summary}
