"""proto_1's OpenUI component library: what the model may write, how it's checked, and the data filled in.

The model writes OpenUI Lang (see lang.py); `render()` turns one block into a JSON tree for the Mac app:
{"type": "Stack", "props": {...}, "children": [...]}. Everything is checked here, in the backend:
- only known components and actions, with the right kinds of arguments;
- TaskCard / EventCard take an id and get their data from the database (the model never supplies task data,
  so a card always shows the real title, due date and status; an unknown id is dropped, never shown);
- actions that change data carry a `confirm` question; the app asks it before calling `/api/openui/action`,
  which runs the change through the same tools and permission checks as the chat's Confirm cards.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.db.models import Task
from app.schemas.tasks import TaskOut
from app.services import schedule as schedule_svc
from app.services.common import day_bounds, local_today, user_tz
from app.services.openui.lang import Call, OpenUIError, Ref, parse

TEXT_SIZES = {"small", "default", "large", "large-heavy"}
MAX_TEXT = 2000
MAX_CHILDREN = 40

# name: (positional prop names, required count)
COMPONENTS: dict[str, tuple[list[str], int]] = {
    "Stack": (["children", "direction"], 1),
    "Card": (["children", "variant"], 1),
    "TextContent": (["text", "size"], 1),
    "Buttons": (["buttons", "direction"], 1),
    "Button": (["label", "action", "variant"], 1),
    "TaskCard": (["taskId"], 1),
    "EventCard": (["eventId"], 1),
    "Checklist": (["title", "items"], 2),
    # Phase 2: tables and charts. Table/Col/BarChart follow OpenUI's own signatures; LineChart and PieChart are
    # proto_1's, in the same style. Col and Series only appear inside a Table / chart.
    "Table": (["columns"], 1),
    "BarChart": (["labels", "series", "variant", "xLabel", "yLabel", "height"], 2),
    "LineChart": (["labels", "series", "xLabel", "yLabel", "height"], 2),
    "PieChart": (["labels", "values", "title"], 2),
}
PARTS: dict[str, tuple[list[str], int]] = {
    "Col": (["label", "data", "type"], 2),
    "Series": (["category", "values"], 2),
}
COL_TYPES = {"text", "number", "date", "percent", "currency"}
MAX_ROWS, MAX_COLS = 50, 8
MAX_LABELS, MAX_SERIES = 31, 5
ALIASES = {"Root": "Stack"}

# Actions: name -> (argument names, required count, changes data?)
ACTIONS: dict[str, tuple[list[str], int, bool]] = {
    "ToAssistant": (["message", "context"], 1, False),
    "OpenUrl": (["url"], 1, False),
    "OpenTask": (["taskId"], 1, False),
    "OpenCalendar": (["date"], 0, False),
    "CompleteTask": (["taskId"], 1, True),
    "StartTimer": (["taskId"], 1, True),
    "AddTask": (["title", "due"], 1, True),
}

PROMPT = """\
## Interactive replies (OpenUI Lang)

This app can show interactive UI in your reply. Write it in a fenced ```openui-lang block; text outside the block \
is shown as normal chat.
- Look things up first: write the block only after a tool (get_tasks, get_schedule…) has returned the real ids. \
Ids are numbers for tasks (TaskCard(12)) and strings for calendar items (EventCard("event-3")). Never invent ids.
- When you list the user's tasks or calendar items, show them as TaskCard / EventCard (up to 8) instead of a \
bullet list. Say one short sentence before the block and do NOT repeat the cards' titles, times or priorities in text.
- Plans, steps and packing lists: a Checklist.
- Questions with no tasks, events or steps in the answer: text only.

Syntax: one statement per line, `name = Component(args)`. Arguments are positional. Start with `root = Stack([...])` \
and define every name you use. Strings in double quotes.

Components:
- Stack(children, direction?) — vertical list (direction "row" for side by side)
- Card(children) — a box
- TextContent(text, size?) — size: "small", "default", "large", "large-heavy"
- TaskCard(taskId) — one of the user's tasks, shown with its real title, due date and buttons (Complete, Start timer)
- EventCard(eventId) — a calendar item; eventId is the "id" from get_schedule (e.g. "event-12", "google-abc")
- Checklist(title, items) — items: list of strings; the user can tick them and add them to the To-Do List
- Buttons(buttons, direction?), Button(label, action, variant?) — variant "primary" or "secondary"
- Table(columns) with Col(label, data, type?) — one Col per column, data = that column's values top to bottom; \
type "text", "number", "date", "percent". Use it to compare options (one row per option).
- BarChart(labels, series, variant?, xLabel?, yLabel?) — series: [Series("Hours", [2, 3.5, 1])]; one value per \
label; variant "grouped" or "stacked"
- LineChart(labels, series, xLabel?, yLabel?) — same data as BarChart, for change over time
- PieChart(labels, values, title?) — shares of a whole (a donut); values is a plain list of numbers, no Series: \
PieChart(["Sleep", "Gym"], [8, 1.5], "Hours today")
Charts and tables: only numbers from tool results or the user's message. Never make data up.

Actions (for Button): @ToAssistant("message"), @OpenTask(taskId), @OpenCalendar("YYYY-MM-DD"), \
@CompleteTask(taskId), @StartTimer(taskId), @AddTask("title", "YYYY-MM-DDTHH:MM"?), @OpenUrl("https://…"). \
Actions that change data ask the user to confirm first.

Example (after get_tasks returned tasks 12 and 15 and get_schedule returned "event-3"):
Here's what's left today:
```openui-lang
root = Stack([title, t1, t2, gym, next])
title = TextContent("Due today", "large-heavy")
t1 = TaskCard(12)
t2 = TaskCard(15)
gym = EventCard("event-3")
next = Buttons([Button("Plan my evening", @ToAssistant("Plan my evening around these tasks"), "secondary")])
```

Example (after get_weekly_report returned hours for three days):
```openui-lang
root = Stack([chart, table])
chart = BarChart(["Mon", "Tue", "Wed"], [Series("Focus (h)", [2, 3.5, 1])], "grouped", "Day", "Hours")
table = Table([Col("Day", ["Mon", "Tue", "Wed"]), Col("Focus (h)", [2, 3.5, 1], "number")])
```

Example (a plan the user can tick off):
```openui-lang
root = Stack([plan])
plan = Checklist("Evening plan", ["Finish the report draft", "30 min reading", "Prepare gym bag"])
```"""


AGENT_PROMPT = """\
Reports can show interactive UI. In finish.findings (only there) you may add ONE fenced ```openui-lang block after \
the text, for things worth seeing: tasks (TaskCard(taskId)), calendar items (EventCard("id")), a comparison \
(Table([Col("Option", [...]), Col("Cost", [...])])) or numbers (BarChart(labels, [Series("name", [numbers])]), \
LineChart(...), PieChart(labels, values, title?)). Start with root = Stack([...]); one statement per line; ids and \
numbers only from tool results. When a tool result has "show_as", copy those lines. The text must still make \
sense on its own (Telegram shows only the text)."""


def enabled_for(principal) -> bool:
    """Interactive replies: the Mac app, and the owner's private Telegram chat (sent as text plus a picture).
    Never in groups or for other people."""
    return principal.telegram_user_id is None or principal.private


class RenderResult(dict):
    """{"ok": bool, "tree": node | None, "errors": [str]}"""


def render(db: Session, source: str) -> dict:
    prog = parse(source)
    errors = list(prog.errors)
    if not prog.statements:
        return {"ok": False, "tree": None, "errors": errors or ["empty block"]}
    root_name = "root" if "root" in prog.statements else prog.order[0]
    r = _Resolver(db, prog.statements, errors)
    tree = r.node(prog.statements[root_name], depth=0, path=root_name)
    if tree is not None and tree["type"] != "Stack":
        tree = {"type": "Stack", "props": {"direction": "column"}, "children": [tree]}
    ok = tree is not None and bool(tree.get("children"))
    return {"ok": ok, "tree": tree if ok else None, "errors": errors[:20]}


class _Resolver:
    def __init__(self, db: Session, statements: dict[str, Any], errors: list[str]):
        self.db, self.st, self.errors = db, statements, errors
        self.tz = user_tz(db)
        self._visiting: set[str] = set()
        self._schedule: dict[str, Any] | None = None

    def deref(self, v: Any, path: str) -> Any:
        seen = 0
        while isinstance(v, Ref):
            if seen > 20:
                raise OpenUIError(f"{path}: '{v.name}' refers to itself")
            if v.name not in self.st:
                raise OpenUIError(f"{path}: '{v.name}' isn't defined")
            seen += 1
            v = self.st[v.name]
        return v

    def node(self, v: Any, depth: int, path: str) -> dict | None:
        try:
            if isinstance(v, Ref):
                if v.name in self._visiting:
                    raise OpenUIError(f"{path}: '{v.name}' refers to itself")
                target = self.deref(v, path)
                self._visiting.add(v.name)
                try:
                    return self.node(target, depth, v.name)
                finally:
                    self._visiting.discard(v.name)
            if depth > 12:
                raise OpenUIError(f"{path}: nested too deeply")
            if isinstance(v, str):  # a bare string where a component is expected: show it as text
                return {"type": "TextContent", "props": {"text": v[:MAX_TEXT], "size": "default"}, "children": []}
            if not isinstance(v, Call) or v.action:
                raise OpenUIError(f"{path}: expected a component")
            name = ALIASES.get(v.name, v.name)
            if name not in COMPONENTS:
                raise OpenUIError(f"{path}: unknown component '{v.name}'")
            names, required = COMPONENTS[name]
            if len(v.args) > len(names):
                raise OpenUIError(f"{path}: {name} takes at most {len(names)} arguments")
            props = dict(zip(names, v.args))
            for key, val in v.kwargs.items():  # named arguments (outside the spec): accepted when unambiguous
                if key not in names or key in props:
                    raise OpenUIError(f"{path}: {name} has no argument '{key}'")
                props[key] = val
            if any(n not in props for n in names[:required]):
                raise OpenUIError(f"{path}: {name} needs {required} argument(s)")
            return getattr(self, f"_c_{name}")(props, depth, path)
        except OpenUIError as e:
            self.errors.append(str(e))
            return None

    def children(self, value: Any, depth: int, path: str) -> list[dict]:
        value = self.deref(value, path)
        if not isinstance(value, list):
            value = [value]
        out = []
        for i, c in enumerate(value[:MAX_CHILDREN]):
            n = self.node(c, depth + 1, f"{path}[{i}]")
            if n is not None:
                out.append(n)
        return out

    def text(self, v: Any, path: str, field: str) -> str:
        v = self.deref(v, path)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(v)
        if not isinstance(v, str) or not v.strip():
            raise OpenUIError(f"{path}: {field} must be text")
        return v.strip()[:MAX_TEXT]

    # ---- components ----

    def _c_Stack(self, p, depth, path):
        kids = self.children(p["children"], depth, path)
        direction = "row" if self.deref(p.get("direction"), path) == "row" else "column"
        return {"type": "Stack", "props": {"direction": direction}, "children": kids} if kids else None

    def _c_Card(self, p, depth, path):
        kids = self.children(p["children"], depth, path)
        if kids and all(k["type"] in ("TaskCard", "EventCard", "Card", "Checklist") for k in kids):
            # Task/event cards are boxes already: no card inside a card.
            return {"type": "Stack", "props": {"direction": "column"}, "children": kids}
        return {"type": "Card", "props": {}, "children": kids} if kids else None

    def _c_TextContent(self, p, depth, path):
        size = self.deref(p.get("size"), path)
        return {"type": "TextContent", "props": {"text": self.text(p["text"], path, "text"),
                                                 "size": size if size in TEXT_SIZES else "default"}, "children": []}

    def _c_Buttons(self, p, depth, path):
        kids = [k for k in self.children(p["buttons"], depth, path) if k["type"] == "Button"]
        direction = "column" if self.deref(p.get("direction"), path) == "column" else "row"
        return {"type": "Buttons", "props": {"direction": direction}, "children": kids} if kids else None

    def _c_Button(self, p, depth, path):
        variant = self.deref(p.get("variant"), path)
        action = self.action(p.get("action"), path) if p.get("action") is not None else None
        return {"type": "Button", "props": {"label": self.text(p["label"], path, "label")[:60], "action": action,
                                            "variant": variant if variant in ("primary", "secondary") else "secondary"},
                "children": []}

    def _c_TaskCard(self, p, depth, path):
        task = self.task(p["taskId"], path)
        return {"type": "TaskCard", "props": {"task": TaskOut.model_validate(task).model_dump(mode="json")},
                "children": []}

    def _c_EventCard(self, p, depth, path):
        eid = self.text(p["eventId"], path, "eventId")
        if self._schedule is None:
            today = local_today(self.tz)
            s, _ = day_bounds(today - timedelta(days=7), self.tz)
            _, e = day_bounds(today + timedelta(days=60), self.tz)
            self._schedule = {i.id: i for i in schedule_svc.get_schedule(self.db, s, e, self.tz)}
        item = self._schedule.get(eid) or self._schedule.get(f"event-{eid}")
        if item is None:
            raise OpenUIError(f"{path}: no calendar item with id '{eid}'")
        return {"type": "EventCard", "props": {"event": item.model_dump(mode="json")}, "children": []}

    def _c_Checklist(self, p, depth, path):
        items = self.deref(p["items"], path)
        if not isinstance(items, list):
            raise OpenUIError(f"{path}: Checklist items must be a list")
        texts = []
        for it in items[:30]:
            it = self.deref(it, path)
            if isinstance(it, dict):
                it = it.get("text") or it.get("label")
            if isinstance(it, str) and it.strip():
                texts.append(it.strip()[:200])
        if not texts:
            raise OpenUIError(f"{path}: Checklist has no items")
        return {"type": "Checklist", "props": {"title": self.text(p["title"], path, "title")[:120], "items": texts},
                "children": []}

    # ---- tables and charts ----

    def part(self, v: Any, kind: str, path: str) -> dict:
        """Col(...) / Series(...) as a dict of named args; plain objects ({label:…, data:…}) work too."""
        v = self.deref(v, path)
        names, required = PARTS[kind]
        if isinstance(v, Call) and not v.action and v.name == kind:
            out = dict(zip(names, v.args))
            out.update({k: x for k, x in v.kwargs.items() if k in names})
        elif isinstance(v, dict):
            out = dict(v)
            if kind == "Series":
                out.setdefault("category", out.get("name") or out.get("label"))
                out.setdefault("values", out.get("data"))
        else:
            raise OpenUIError(f"{path}: expected {kind}(...)")
        if any(out.get(n) is None for n in names[:required]):
            raise OpenUIError(f"{path}: {kind} needs {', '.join(names[:required])}")
        return {k: self.deref(x, path) for k, x in out.items()}

    def labels(self, v: Any, path: str, limit: int) -> list[str]:
        v = self.deref(v, path)
        if not isinstance(v, list) or not v:
            raise OpenUIError(f"{path}: labels must be a list")
        return [self.cell(x, path) for x in v[:limit]]

    def numbers(self, v: Any, path: str, n: int) -> list[float | None]:
        v = self.deref(v, path)
        if not isinstance(v, list):
            raise OpenUIError(f"{path}: values must be a list of numbers")
        out: list[float | None] = []
        for x in v[:n]:
            x = self.deref(x, path)
            if isinstance(x, str):
                try:
                    x = float(x.replace(",", "").replace("%", "").strip())
                except ValueError:
                    x = None
            out.append(float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None)
        if len(out) != n:
            self.errors.append(f"{path}: {len(v)} values for {n} labels")
        out += [None] * (n - len(out))
        if all(x is None for x in out):
            raise OpenUIError(f"{path}: no numbers to draw")
        return out

    def cell(self, v: Any, path: str) -> str:
        v = self.deref(v, path)
        if v is None:
            return ""
        if isinstance(v, bool):
            return "Yes" if v else "No"
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if isinstance(v, (int, float, str)):
            return str(v).strip()[:200]
        raise OpenUIError(f"{path}: a table cell must be text or a number")

    def _c_Table(self, p, depth, path):
        cols = self.deref(p["columns"], path)
        if not isinstance(cols, list) or not cols:
            raise OpenUIError(f"{path}: Table needs a list of Col(...)")
        columns, data = [], []
        for i, c in enumerate(cols[:MAX_COLS]):
            c = self.part(c, "Col", f"{path}.columns[{i}]")
            values = c["data"] if isinstance(c["data"], list) else [c["data"]]
            kind = c.get("type") if c.get("type") in COL_TYPES else "text"
            columns.append({"label": self.text(c["label"], path, "label")[:60], "type": kind})
            data.append([self.cell(x, path) for x in values[:MAX_ROWS]])
        n = max(len(d) for d in data)
        if n == 0:
            raise OpenUIError(f"{path}: Table has no rows")
        if any(len(d) != n for d in data):
            self.errors.append(f"{path}: columns have different lengths")
        rows = [[d[r] if r < len(d) else "" for d in data] for r in range(n)]
        return {"type": "Table", "props": {"columns": columns, "rows": rows}, "children": []}

    def _chart(self, kind: str, p, path):
        labels = self.labels(p["labels"], path, MAX_LABELS)
        raw = self.deref(p["series"], path)
        if isinstance(raw, list) and raw and not isinstance(self.deref(raw[0], path), (Call, dict)):
            raw = [{"category": "Value", "values": raw}]  # one plain list of numbers
        elif isinstance(raw, list):
            # The settings put inside the list by mistake: [Series(…), "grouped", "Day", "Tasks"].
            extra = [self.deref(x, path) for x in raw if isinstance(self.deref(x, path), str)]
            raw = [x for x in raw if not isinstance(self.deref(x, path), str)]
            keys = ["variant", "xLabel", "yLabel"] if kind == "BarChart" else ["xLabel", "yLabel"]
            if extra and kind == "BarChart" and extra[0] not in ("grouped", "stacked"):
                keys = keys[1:]
            for k, v in zip(keys, extra):
                p.setdefault(k, v)
        if not isinstance(raw, list) or not raw:
            raise OpenUIError(f"{path}: series must be a list of Series(...)")
        series = []
        for i, sr in enumerate(raw[:MAX_SERIES]):
            sr = self.part(sr, "Series", f"{path}.series[{i}]")
            series.append({"name": self.text(sr["category"], path, "category")[:40],
                           "values": self.numbers(sr["values"], f"{path}.series[{i}]", len(labels))})
        props: dict[str, Any] = {"labels": labels, "series": series}
        for k in ("xLabel", "yLabel"):
            v = self.deref(p.get(k), path)
            if isinstance(v, str) and v.strip():
                props[k] = v.strip()[:40]
        if kind == "BarChart":
            props["variant"] = "stacked" if self.deref(p.get("variant"), path) == "stacked" else "grouped"
        return {"type": kind, "props": props, "children": []}

    def _c_BarChart(self, p, depth, path):
        return self._chart("BarChart", p, path)

    def _c_LineChart(self, p, depth, path):
        return self._chart("LineChart", p, path)

    def _c_PieChart(self, p, depth, path):
        labels = self.labels(p["labels"], path, 12)
        raw = self.deref(p["values"], path)
        # Small models sometimes write a pie like a bar chart: [Series("Hours", [...]), "grouped", …]. Use the series.
        if isinstance(raw, (Call, dict)):
            raw = [raw]
        if isinstance(raw, list):
            first = next((self.deref(x, path) for x in raw if isinstance(self.deref(x, path), (Call, dict))), None)
            if first is not None:
                raw = self.part(first, "Series", path)["values"]
        values = self.numbers(raw, path, len(labels))
        if any(v is not None and v < 0 for v in values):
            raise OpenUIError(f"{path}: a pie chart can't have negative values")
        props: dict[str, Any] = {"labels": labels, "values": [v or 0 for v in values]}
        title = self.deref(p.get("title"), path)
        if isinstance(title, str) and title.strip():
            props["title"] = title.strip()[:120]
        return {"type": "PieChart", "props": props, "children": []}

    # ---- data ----

    def task(self, v: Any, path: str) -> Task:
        v = self.deref(v, path)
        if isinstance(v, str) and v.strip().isdigit():
            v = int(v)
        if not isinstance(v, int) or isinstance(v, bool):
            raise OpenUIError(f"{path}: taskId must be a number")
        t = self.db.get(Task, v)
        if t is None:
            raise OpenUIError(f"{path}: no task with id {v}")
        return t

    # ---- actions ----

    def action(self, v: Any, path: str) -> list[dict] | None:
        v = self.deref(v, path)
        steps = v.args[0] if isinstance(v, Call) and not v.action and v.name == "Action" and v.args else [v]
        steps = self.deref(steps, path)
        out = []
        for s in steps if isinstance(steps, list) else [steps]:
            s = self.deref(s, path)
            if not isinstance(s, Call) or not s.action:
                raise OpenUIError(f"{path}: an action must look like @Name(...)")
            if s.name not in ACTIONS:
                raise OpenUIError(f"{path}: unknown action '@{s.name}'")
            names, required, changes = ACTIONS[s.name]
            if len(s.args) < required or len(s.args) > len(names):
                raise OpenUIError(f"{path}: @{s.name} takes {required}–{len(names)} argument(s)")
            args = [self.deref(a, path) for a in s.args]
            out.append(self._check_action(s.name, args, changes, path))
        return out or None

    def _check_action(self, name: str, args: list[Any], changes: bool, path: str) -> dict:
        step: dict[str, Any] = {"name": name, "args": {}}
        if name == "ToAssistant":
            step["args"] = {"message": self.text(args[0], path, "message")[:500]}
        elif name == "OpenUrl":
            url = self.text(args[0], path, "url")
            if urlparse(url).scheme not in ("http", "https"):
                raise OpenUIError(f"{path}: only http(s) links can be opened")
            step["args"] = {"url": url}
        elif name in ("OpenTask", "CompleteTask", "StartTimer"):
            t = self.task(args[0], path)
            step["args"] = {"taskId": t.id}
            if name == "CompleteTask":
                step["confirm"] = f"Mark “{t.title}” as done?"
            elif name == "StartTimer":
                step["confirm"] = f"Start the timer for “{t.title}”?"
        elif name == "OpenCalendar":
            d = args[0] if args else None
            if d is not None:
                try:
                    d = date.fromisoformat(str(d)[:10]).isoformat()
                except ValueError:
                    raise OpenUIError(f"{path}: @OpenCalendar needs a date like 2026-12-05")
            step["args"] = {"date": d}
        elif name == "AddTask":
            title = self.text(args[0], path, "title")[:200]
            due = None
            if len(args) > 1 and args[1] is not None:
                try:
                    due = datetime.fromisoformat(str(args[1])).isoformat()
                except ValueError:
                    raise OpenUIError(f"{path}: @AddTask due must look like 2026-12-05T18:00")
            step["args"] = {"title": title, "due": due}
            step["confirm"] = f"Add the task “{title}”" + (f" (due {due[:16].replace('T', ' ')})" if due else "") + "?"
        step["changes_data"] = changes
        return step
