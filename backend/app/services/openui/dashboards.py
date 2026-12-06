"""AI dashboards for the web app: the local model writes an OpenUI Lang program once, from a description; the
program is saved and loads fresh data (Query) every time it opens, with no further model call.

Stored in the settings table under "web_dashboards" (a short list; programs are a few kB each).
"""

from __future__ import annotations

import json
import re
import uuid
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.db.models import Setting, utcnow
from app.services.llm.base import LLMError, ModelOptions
from app.services.openui import web as web_ui

KEY = "web_dashboards"
MAX_DASHBOARDS = 30
PROMPT_FILE = Path(__file__).with_name("dashboard_prompt.txt")


class DashboardError(Exception):
    """Readable problem (not found, the model wrote nothing usable)."""


@lru_cache(maxsize=1)
def system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def _load(db: Session) -> list[dict]:
    row = db.get(Setting, KEY)
    return list((row.value or {}).get("items", [])) if row else []


def _save(db: Session, items: list[dict]) -> None:
    row = db.get(Setting, KEY)
    if row is None:
        db.add(Setting(key=KEY, value={"items": items}))
    else:
        row.value = {"items": items}
    db.commit()


def list_all(db: Session) -> list[dict]:
    return [{k: d[k] for k in ("id", "title", "updated_at")} for d in _load(db)]


def get(db: Session, did: str) -> dict:
    d = next((d for d in _load(db) if d["id"] == did), None)
    if d is None:
        raise DashboardError("That dashboard doesn't exist any more.")
    return d


def delete(db: Session, did: str) -> None:
    items = _load(db)
    if not any(d["id"] == did for d in items):
        raise DashboardError("That dashboard doesn't exist any more.")
    _save(db, [d for d in items if d["id"] != did])


def rename(db: Session, did: str, title: str) -> dict:
    items = _load(db)
    for d in items:
        if d["id"] == did:
            d["title"], d["updated_at"] = title.strip()[:120], utcnow().isoformat()
            _save(db, items)
            return d
    raise DashboardError("That dashboard doesn't exist any more.")


TOOLS_FILE = Path(__file__).with_name("data_tools.json")
# What the ready-made lines pass to each tool: sensible arguments for reads, a $variable for writes.
_ARGS = {"open_tasks": '{view: "today", limit: 8}', "tasks_done_by_day": "{days: 7}", "habit_rates": "{days: 30}",
         "habit_daily": "{days: 14}", "schedule": "{days: 1}", "complete_task": "{id: $taskId}",
         "reopen_task": "{id: $taskId}", "add_task": "{title: $newTask}", "toggle_habit": "{id: $habitId}",
         "check_habit": "{id: $habitId}", "uncheck_habit": "{id: $habitId}",
         "set_goal_progress": "{id: $goalId, percent: $goalPercent}", "add_goal": "{title: $newGoal}",
         "add_habit": "{name: $newHabit}"}


@lru_cache(maxsize=1)
def tools() -> dict[str, dict]:
    return json.loads(TOOLS_FILE.read_text(encoding="utf-8"))


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(w.title() for w in rest)


def _lang(v) -> str:
    """A JSON value in OpenUI Lang object syntax (unquoted keys)."""
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_lang(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ", ".join(_lang(x) for x in v) + "]"
    return json.dumps(v)


def query_line(name: str) -> str:
    t = tools()[name]
    return f'{_camel(name)} = Query("{name}", {_ARGS.get(name, "{}")}, {_lang(t["defaults"])}, 60)'


def ready_lines() -> str:
    reads = [n for n, t in tools().items() if t["read"]]
    writes = [n for n, t in tools().items() if not t["read"]]
    fields = "\n".join(f"- {_camel(n)} ({n}): {tools()[n]['description']} Fields: "
                        + ", ".join(tools()[n]["defaults"]) for n in reads)
    return ("Ready-made data lines. Copy the ones you need exactly as written (you may change the arguments):\n"
            + "\n".join(query_line(n) for n in reads)
            + "\n" + "\n".join(f'{_camel(n)} = Mutation("{n}", {_ARGS.get(n, "{}")})' for n in writes)
            + f"\n\nWhat each Query gives you:\n{fields}\n\nA list with a button per item sets the item's id first, "
            "then runs the Mutation and reloads the Query, for example:\n"
            'habitTable = Table([Col("Habit", habitsToday.habits.name), Col("", @Each(habitsToday.habits, "h", '
            'Button("Done", Action([@Set($habitId, h.id), @Run(toggleHabit), @Run(habitsToday)]), "secondary", '
            '"normal", "small")), "action")])\nThere is no `.rows` field: use the field names above.')


_STMT = re.compile(r"^(\$?[A-Za-z_]\w*)\s*=", re.M)
_DATA = re.compile(r'^([A-Za-z_]\w*)\s*=\s*(Query|Mutation)\("([^"]+)"', re.M)
_STRING = re.compile(r'"(?:\\.|[^"\\])*"')
_DOT = re.compile(r"(?<![\w.$@])([A-Za-z_]\w*)\.([A-Za-z_]\w*)")
_LOOP = re.compile(r'@Each\([^,]+,\s*"(\w+)"')


def check(program: str) -> tuple[str, list[str]]:
    """Fixes what it safely can (data used under a tool's own name but never loaded gets its Query line) and
    lists the rest as problems to send back to the model."""
    known = tools()
    errors: list[str] = []
    defined = set(_STMT.findall(program))
    data = {name: tool for name, _, tool in _DATA.findall(program)}
    for name, tool in data.items():
        if tool not in known:
            errors.append(f"`{name}` uses a tool that doesn't exist: \"{tool}\". Use only: {', '.join(known)}.")
    loops = set(_LOOP.findall(program))
    code = _STRING.sub('""', program)
    added = []
    for obj, field in _DOT.findall(code):
        if obj in loops:
            continue
        if obj not in defined:
            tool = obj if obj in known and known[obj]["read"] else next(
                (n for n in known if _camel(n) == obj and known[n]["read"]), None)
            if tool is None:
                errors.append(f"`{obj}` is used but never defined. Load data with one of the ready-made Query lines.")
                defined.add(obj)
                continue
            program += "\n" + query_line(tool).replace(_camel(tool) + " =", obj + " =", 1)
            defined.add(obj)
            data[obj] = tool
            added.append(obj)
        tool = data.get(obj)
        if tool in known and known[tool]["read"] and field not in known[tool]["defaults"]:
            errors.append(f"`{obj}.{field}` doesn't exist. {tool} has: {', '.join(known[tool]['defaults'])}.")
    if "root" not in defined:
        errors.append("There is no `root = Stack([...])` line.")
    return program, list(dict.fromkeys(errors))


async def _ask(llm, opts: ModelOptions, messages: list[dict]) -> str:
    text = ""
    async for chunk in llm.stream_chat(messages, opts):
        text += chunk.content or ""
    return web_ui.clean(text)


async def _write(llm, opts: ModelOptions, messages: list[dict]) -> str:
    """Asks for the program, checks it, and gives the model one chance to fix what the check found."""
    program, errors = check(await _ask(llm, opts, messages))
    if errors and "root" in set(_STMT.findall(program)):
        retry = [*messages, {"role": "assistant", "content": program},
                 {"role": "user", "content": "Fix these problems and write the whole program again:\n- "
                                             + "\n- ".join(errors)}]
        try:
            fixed, fixed_errors = check(await _ask(llm, opts, retry))
        except LLMError:  # the fix failed (e.g. the AI stopped): keep the first draft, it mostly works
            fixed, fixed_errors = "", errors
        if "root" in set(_STMT.findall(fixed)) and len(fixed_errors) <= len(errors):
            program, errors = fixed, fixed_errors
    if not web_ui.is_program(program) or "root" not in set(_STMT.findall(program)):
        raise DashboardError("The AI didn't write a dashboard this time. Try again, or describe it differently.")
    return program


async def create(db: Session, llm, opts: ModelOptions, title: str, request: str) -> dict:
    items = _load(db)
    if len(items) >= MAX_DASHBOARDS:
        raise DashboardError(f"You have {MAX_DASHBOARDS} dashboards. Delete one to make another.")
    messages = [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": f"Build this dashboard: {request}\n\n{ready_lines()}"},
    ]
    program = await _write(llm, opts, messages)
    now = utcnow().isoformat()
    d = {"id": uuid.uuid4().hex[:12], "title": title.strip()[:120] or request.strip()[:60], "request": request,
         "program": program, "created_at": now, "updated_at": now}
    _save(db, [d, *items])
    return d


async def edit(db: Session, llm, opts: ModelOptions, did: str, change: str) -> dict:
    d = get(db, did)
    messages = [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": f"Here is the current dashboard program:\n{d['program']}\n\nChange it: {change}\n"
                                    "Write the whole new program.\n\n" + ready_lines()},
    ]
    program = await _write(llm, opts, messages)
    items = _load(db)
    for x in items:
        if x["id"] == did:
            x["program"], x["updated_at"] = program, utcnow().isoformat()
            x["request"] = f"{x.get('request', '')}\n{change}".strip()[-2000:]
            d = x
    _save(db, items)
    return d
