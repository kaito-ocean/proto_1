"""Which local fields can sync, which Notion property types they fit, and how values are converted.

Every Notion database has its own columns, so nothing is assumed: you map each local field to one
of the data source's properties (or leave it unmapped). Only the title field is required.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.services.notion.convert import rich


class MappingError(Exception):
    pass


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str  # text | choice | status | bool | date | number | tags | course
    required: bool = False


ENTITIES: dict[str, list[Field]] = {
    "tasks": [
        Field("title", "Title", "text", True), Field("description", "Description", "text"),
        Field("due_at", "Due date", "date"), Field("status", "Status", "status"),
        Field("priority", "Priority", "choice"), Field("category", "Category", "choice"),
        Field("estimated_minutes", "Estimate (minutes)", "number"), Field("course", "Course", "course"),
    ],
    "assignments": [
        Field("title", "Title", "text", True), Field("description", "Description", "text"),
        Field("due_at", "Due date", "date"), Field("completed", "Completed", "bool"),
        Field("kind", "Type", "choice"), Field("priority", "Priority", "choice"), Field("course", "Course", "course"),
    ],
    "courses": [
        Field("name", "Name", "text", True), Field("professor", "Professor", "text"),
        Field("semester", "Semester", "choice"), Field("description", "Description", "text"),
    ],
    "notes": [
        Field("title", "Title", "text", True), Field("lecture", "Lecture / topic", "text"),
        Field("tags", "Tags", "tags"), Field("course", "Course", "course"),
    ],
    "goals": [
        Field("title", "Title", "text", True), Field("description", "Description", "text"),
        Field("target_date", "Target date", "date"), Field("progress", "Progress (0–1)", "number"),
        Field("completed", "Completed", "bool"),
    ],
    "habits": [
        Field("name", "Name", "text", True), Field("description", "Description", "text"),
        Field("category", "Category", "choice"), Field("frequency", "Frequency", "choice"),
        Field("active", "Active", "bool"),
    ],
}

COMPATIBLE: dict[str, set[str]] = {
    "text": {"title", "rich_text"},
    "choice": {"select", "status", "multi_select", "rich_text"},
    "status": {"status", "select", "checkbox", "rich_text"},
    "bool": {"checkbox", "status", "select"},
    "date": {"date"},
    "number": {"number"},
    "tags": {"multi_select", "rich_text"},
    "course": {"relation", "select", "rich_text"},
}

# Option names we look for in a Notion status/select column, in order of preference.
_DONE = ["Done", "Completed", "Complete", "Finished"]
_TODO = ["Not started", "To do", "To-do", "Todo", "Backlog"]
_DOING = ["In progress", "Doing", "Started", "In Progress"]
_PAUSED = ["Paused", "On hold", "Blocked", "Waiting"] + _DOING

# Property names we try when suggesting a mapping.
_HINTS = {
    "title": ["name", "title", "task"], "name": ["name", "title", "course"],
    "description": ["description", "notes", "details"], "due_at": ["due", "due date", "deadline", "date"],
    "status": ["status", "state"], "priority": ["priority"], "category": ["category", "type", "area"],
    "estimated_minutes": ["estimate", "minutes", "duration", "time"], "course": ["course", "class", "subject"],
    "completed": ["done", "completed", "complete", "status"], "kind": ["type", "kind"],
    "professor": ["professor", "instructor", "teacher"], "semester": ["semester", "term"],
    "lecture": ["lecture", "topic"], "tags": ["tags", "labels"], "target_date": ["target date", "deadline", "date", "due"],
    "progress": ["progress", "percent"], "frequency": ["frequency"], "active": ["active"],
}


def fields_for(entity: str) -> list[Field]:
    if entity not in ENTITIES:
        raise MappingError(f"Unknown entity '{entity}'. Choose one of: {', '.join(ENTITIES)}")
    return ENTITIES[entity]


def schema_properties(data_source: dict) -> dict[str, dict]:
    """{property name: property schema} from a GET /data_sources response."""
    return {name: p for name, p in (data_source.get("properties") or {}).items()}


def option_names(prop: dict) -> list[str]:
    t = prop.get("type")
    return [o.get("name", "") for o in (prop.get(t) or {}).get("options", [])] if t in ("select", "status", "multi_select") else []


def validate(entity: str, property_map: dict[str, str], props: dict[str, dict]) -> list[str]:
    """All problems with a mapping (empty list = OK)."""
    problems = []
    by_key = {f.key: f for f in fields_for(entity)}
    for key, prop_name in property_map.items():
        f = by_key.get(key)
        if f is None:
            problems.append(f"'{key}' isn't a field of {entity}")
            continue
        prop = props.get(prop_name)
        if prop is None:
            problems.append(f"{f.label}: the Notion property '{prop_name}' doesn't exist (renamed or deleted?)")
        elif prop.get("type") not in COMPATIBLE[f.kind]:
            problems.append(f"{f.label}: '{prop_name}' is a {prop.get('type')} property; expected one of "
                            f"{', '.join(sorted(COMPATIBLE[f.kind]))}")
    required = next(f for f in fields_for(entity) if f.required)
    title_prop = property_map.get(required.key)
    if not title_prop:
        problems.append(f"{required.label} must be mapped (to the database's title column)")
    elif props.get(title_prop, {}).get("type") != "title":
        problems.append(f"{required.label} must map to the database's title column")
    if sum(1 for v in property_map.values() if v) != len({v for v in property_map.values() if v}):
        problems.append("Each Notion property can only be used once")
    return problems


def suggest(entity: str, props: dict[str, dict]) -> dict[str, str]:
    """Best-guess mapping by property name and type."""
    result: dict[str, str] = {}
    used: set[str] = set()
    for f in fields_for(entity):
        if f.required:
            title = next((n for n, p in props.items() if p.get("type") == "title"), None)
            if title:
                result[f.key] = title
                used.add(title)
            continue
        for hint in _HINTS.get(f.key, [f.key]):
            match = next((n for n, p in props.items() if n not in used and n.strip().lower() == hint
                          and p.get("type") in COMPATIBLE[f.kind]), None)
            if match:
                result[f.key] = match
                used.add(match)
                break
    return result


def _pick_option(options: list[str], candidates: list[str]) -> str | None:
    lower = {o.lower(): o for o in options}
    return next((lower[c.lower()] for c in candidates if c.lower() in lower), None)


def _choice(prop: dict, label: str, candidates: list[str] | None = None) -> dict:
    t = prop["type"]
    label = re.sub(r",", " ", label).strip()[:100]  # Notion option names can't contain commas
    if t == "rich_text":
        return {"rich_text": rich(label)}
    if t == "multi_select":
        return {"multi_select": [{"name": label}] if label else []}
    if t in ("select", "status"):
        if not label:
            return {t: None}
        options = option_names(prop)
        name = _pick_option(options, (candidates or []) + [label])
        if name is None:
            if t == "status":  # status options can't be created through the API
                raise MappingError(f"No status option like '{label}' in '{prop['name']}'. Add one of: "
                                   f"{', '.join(candidates or [label])} in Notion.")
            name = (candidates or [label])[0]  # select options are created automatically
        return {t: {"name": name}}
    raise MappingError(f"Can't write a choice to a {t} property")


def to_property(field: Field, prop: dict, value: Any, related_page_id: str | None = None) -> dict:
    """Local value -> Notion property value for the given property schema."""
    t = prop["type"]
    if field.kind == "text":
        return {t: rich(str(value or ""))}
    if field.kind == "date":
        if value is None:
            return {"date": None}
        iso = value.isoformat() if isinstance(value, (date, datetime)) else str(value)
        return {"date": {"start": iso}}
    if field.kind == "number":
        return {"number": value}
    if field.kind == "tags":
        tags = [re.sub(",", " ", str(x))[:100] for x in (value or [])]
        return {"multi_select": [{"name": x} for x in tags]} if t == "multi_select" else {"rich_text": rich(", ".join(tags))}
    if field.kind == "bool":
        if t == "checkbox":
            return {"checkbox": bool(value)}
        return _choice(prop, "Done" if value else "Not started", _DONE if value else _TODO)
    if field.kind == "status":
        state = getattr(value, "value", value)
        if t == "checkbox":
            return {"checkbox": state == "completed"}
        cands = {"completed": _DONE, "in_progress": _DOING, "paused": _PAUSED, "not_started": _TODO}.get(state, [str(state)])
        return _choice(prop, cands[0], cands)
    if field.kind == "choice":
        label = str(getattr(value, "value", value) or "")
        return _choice(prop, label.replace("_", " ").capitalize() if label.islower() else label)
    if field.kind == "course":
        name, page_id = value if isinstance(value, tuple) else (value, None)
        if t == "relation":
            return {"relation": [{"id": page_id}] if page_id else []}
        return _choice(prop, name or "")
    raise MappingError(f"Unsupported field kind {field.kind}")
