"""Notion endpoints. The integration token lives only in memory here; the Mac app keeps it in the
Keychain and hands it over after each backend start. It is never stored in the database, logged,
or returned by any endpoint."""

import re
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import NotionMapping, SyncRecord
from app.db.session import get_db
from app.schemas.school import NoteCreate, NoteOut
from app.services import school as school_svc
from app.services.common import Invalid, NotFound
from app.services.notion.client import NOTION_VERSION, NotionClient, NotionError
from app.services.notion.convert import blocks_to_markdown, markdown_to_blocks, rich, title_of
from app.services.notion.mapping import ENTITIES, MappingError, schema_properties, suggest, validate
from app.services.notion.sync import sync_entity

router = APIRouter(prefix="/notion", tags=["notion"])

_ID = re.compile(r"^[0-9a-fA-F-]{32,36}$")


# ---------- token state ----------

class NotionState:
    def __init__(self, token: SecretStr | None, transport=None):
        self.transport = transport  # tests inject a fake Notion here
        self.min_interval = 0.0 if transport else 0.34  # no throttling against the fake
        self.client: NotionClient | None = None
        self.set_token(token)

    def set_token(self, token: SecretStr | None) -> None:
        self.token = token
        self.client = (NotionClient(token.get_secret_value(), transport=self.transport, min_interval=self.min_interval)
                       if token else None)


def notion_state(request: Request) -> NotionState:
    return request.app.state.notion


def client(state: NotionState = Depends(notion_state)) -> NotionClient:
    if state.client is None:
        raise HTTPException(400, "Notion isn't connected. Add your integration token in Settings → Notion.")
    return state.client


def _id(value: str) -> str:
    if not _ID.match(value):
        raise HTTPException(422, "That doesn't look like a Notion ID")
    return value


def _notion_http(e: NotionError) -> HTTPException:
    return HTTPException(502 if (e.status or 500) >= 500 else 400, str(e))


class TokenIn(BaseModel):
    token: SecretStr
    validate_token: bool = Field(default=True, alias="validate")

    @field_validator("token")
    @classmethod
    def _shape(cls, v: SecretStr) -> SecretStr:
        s = v.get_secret_value().strip()
        if not re.match(r"^(ntn_|secret_)[A-Za-z0-9]{20,200}$", s):
            raise ValueError("That doesn't look like a Notion integration token (starts with ntn_ or secret_)")
        return SecretStr(s)


@router.get("/status")
async def status(state: NotionState = Depends(notion_state)):
    if state.client is None:
        return {"configured": False, "connected": False, "api_version": NOTION_VERSION}
    try:
        me = await state.client.me()
    except NotionError as e:
        return {"configured": True, "connected": False, "error": str(e), "api_version": NOTION_VERSION}
    return {"configured": True, "connected": True, "api_version": NOTION_VERSION, "bot_name": me.get("name"),
            "workspace_name": (me.get("bot") or {}).get("workspace_name")}


@router.put("/token")
async def set_token(data: TokenIn, state: NotionState = Depends(notion_state)):
    candidate = NotionClient(data.token.get_secret_value(), transport=state.transport, min_interval=0)
    try:
        if data.validate_token:
            await candidate.me()
    except NotionError as e:
        raise _notion_http(e)
    finally:
        await candidate.aclose()
    if state.client:
        await state.client.aclose()
    state.set_token(data.token)
    return await status(state)


@router.delete("/token", status_code=204)
async def clear_token(state: NotionState = Depends(notion_state)):
    if state.client:
        await state.client.aclose()
    state.set_token(None)
    return Response(status_code=204)


# ---------- browse ----------

@router.get("/search")
async def search(q: str = "", kind: str | None = None, nc: NotionClient = Depends(client)):
    if kind not in (None, "page", "data_source"):
        raise HTTPException(422, "kind must be page or data_source")
    try:
        results = await nc.search(q[:200], kind)
    except NotionError as e:
        raise _notion_http(e)
    return [{"id": r["id"], "object": r.get("object"), "title": title_of(r), "url": r.get("url"),
             "last_edited_time": r.get("last_edited_time")} for r in results]


@router.get("/pages/{page_id}")
async def get_page(page_id: str, nc: NotionClient = Depends(client)):
    try:
        page = await nc.get_page(_id(page_id))
        blocks = await nc.list_children(page_id, limit=500)
    except NotionError as e:
        raise _notion_http(e)
    return {"id": page["id"], "title": title_of(page), "url": page.get("url"),
            "markdown": blocks_to_markdown(blocks), "truncated": len(blocks) >= 500}


class PageCreate(BaseModel):
    title: str = Field(min_length=1, max_length=2000)
    markdown: str = Field(default="", max_length=200_000)
    parent_page_id: str | None = None
    data_source_id: str | None = None


@router.post("/pages", status_code=201)
async def create_page(data: PageCreate, nc: NotionClient = Depends(client)):
    """Create a page under a page, or a row in a data source (only its title is set)."""
    if bool(data.parent_page_id) == bool(data.data_source_id):
        raise HTTPException(422, "Give exactly one of parent_page_id or data_source_id")
    try:
        if data.parent_page_id:
            parent, props = {"page_id": _id(data.parent_page_id)}, {"title": {"title": rich(data.title)}}
        else:
            ds = await nc.get_data_source(_id(data.data_source_id))
            title_prop = next(n for n, p in schema_properties(ds).items() if p.get("type") == "title")
            parent, props = {"type": "data_source_id", "data_source_id": data.data_source_id}, {title_prop: {"title": rich(data.title)}}
        page = await nc.create_page(parent, props, markdown_to_blocks(data.markdown))
    except NotionError as e:
        raise _notion_http(e)
    return {"id": page["id"], "url": page.get("url")}


class PageUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=2000)
    append_markdown: str | None = Field(default=None, max_length=200_000)


@router.patch("/pages/{page_id}")
async def update_page(page_id: str, data: PageUpdate, nc: NotionClient = Depends(client)):
    """Supported edits: rename, and append content to the end of the page."""
    try:
        page = await nc.get_page(_id(page_id))
        if data.title:
            title_prop = next((n for n, p in page.get("properties", {}).items() if p.get("type") == "title"), "title")
            page = await nc.update_page(page_id, {title_prop: {"title": rich(data.title)}})
        if data.append_markdown:
            await nc.append_blocks(page_id, markdown_to_blocks(data.append_markdown))
    except NotionError as e:
        raise _notion_http(e)
    return {"id": page["id"], "url": page.get("url")}


class ImportIn(BaseModel):
    course_id: int | None = None


@router.post("/pages/{page_id}/import", response_model=NoteOut, status_code=201)
async def import_page(page_id: str, data: ImportIn, nc: NotionClient = Depends(client), db: Session = Depends(get_db)):
    """Copy a Notion page into a local note (a one-time copy; later Notion edits aren't pulled)."""
    page = await get_page(page_id, nc)
    content = page["markdown"] + (f"\n\n*Imported from Notion: {page['url']}*" if page.get("url") else "")
    return school_svc.create_note(db, NoteCreate(title=page["title"][:300], content=content, course_id=data.course_id))


# ---------- mappings ----------

@router.get("/fields")
def fields():
    """The local fields each entity can sync, for building the mapping UI."""
    return {e: [{"key": f.key, "label": f.label, "kind": f.kind, "required": f.required} for f in fs]
            for e, fs in ENTITIES.items()}


@router.get("/data_sources/{ds_id}")
async def data_source_schema(ds_id: str, entity: str | None = None, nc: NotionClient = Depends(client)):
    try:
        ds = await nc.get_data_source(_id(ds_id))
    except NotionError as e:
        raise _notion_http(e)
    props = schema_properties(ds)
    out = {"id": ds["id"], "title": title_of(ds),
           "properties": [{"name": n, "type": p.get("type"),
                           "options": [o.get("name") for o in (p.get(p.get("type")) or {}).get("options", [])]
                           if p.get("type") in ("select", "status", "multi_select") else []}
                          for n, p in props.items()]}
    if entity:
        try:
            out["suggested_map"] = suggest(entity, props)
            out["suggested_list"] = _pairs(out["suggested_map"])
        except MappingError as e:
            raise HTTPException(422, str(e))
    return out


class MappingIn(BaseModel):
    data_source_id: str
    data_source_name: str | None = Field(default=None, max_length=300)
    property_map: dict[str, str]
    enabled: bool = True


def _mapping_out(m: NotionMapping, db: Session) -> dict:
    synced = db.query(SyncRecord).filter(SyncRecord.entity == m.entity).count()
    return {"entity": m.entity, "data_source_id": m.data_source_id, "data_source_name": m.data_source_name,
            "property_map": m.property_map, "property_list": _pairs(m.property_map),
            "enabled": m.enabled, "synced_count": synced}


def _pairs(mapping: dict[str, str]) -> list[dict]:
    """Same as the dict, as a list — clients whose JSON decoders rewrite dictionary keys (Swift's
    snake_case conversion does) can read this safely."""
    return [{"field": k, "property": v} for k, v in mapping.items()]


@router.get("/mappings")
def list_mappings(db: Session = Depends(get_db)):
    return [_mapping_out(m, db) for m in db.scalars(select(NotionMapping).order_by(NotionMapping.entity))]


@router.put("/mappings/{entity}")
async def save_mapping(entity: str, data: MappingIn, nc: NotionClient = Depends(client), db: Session = Depends(get_db)):
    if entity not in ENTITIES:
        raise HTTPException(404, f"Unknown entity {entity}")
    try:
        ds = await nc.get_data_source(_id(data.data_source_id))
    except NotionError as e:
        raise _notion_http(e)
    props = schema_properties(ds)
    for n, p in props.items():
        p.setdefault("name", n)
    clean = {k: v for k, v in data.property_map.items() if v}
    problems = validate(entity, clean, props)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    m = db.scalar(select(NotionMapping).where(NotionMapping.entity == entity))
    if m and m.data_source_id != data.data_source_id:
        # Pointing at a different database: old links are meaningless there.
        db.execute(delete(SyncRecord).where(SyncRecord.entity == entity))
    if m is None:
        m = NotionMapping(entity=entity)
        db.add(m)
    m.data_source_id = data.data_source_id
    m.data_source_name = data.data_source_name or title_of(ds)
    m.property_map = clean
    m.enabled = data.enabled
    db.commit()
    return _mapping_out(m, db)


@router.delete("/mappings/{entity}", status_code=204)
def delete_mapping(entity: str, db: Session = Depends(get_db)):
    m = db.scalar(select(NotionMapping).where(NotionMapping.entity == entity))
    if m is None:
        raise HTTPException(404, "No mapping for that entity")
    db.delete(m)
    db.execute(delete(SyncRecord).where(SyncRecord.entity == entity))
    db.commit()
    return Response(status_code=204)


# ---------- sync ----------

@router.post("/sync/{entity}")
async def sync_one(entity: str, nc: NotionClient = Depends(client), db: Session = Depends(get_db)):
    if entity not in ENTITIES:
        raise HTTPException(404, f"Unknown entity {entity}")
    try:
        return asdict(await sync_entity(db, nc, entity))
    except NotionError as e:
        raise _notion_http(e)


@router.post("/sync")
async def sync_all(nc: NotionClient = Depends(client), db: Session = Depends(get_db)):
    """Sync every enabled mapping. Courses go first so other entities can link to them."""
    order = ["courses", "tasks", "assignments", "notes", "goals", "habits"]
    mapped = {m.entity for m in db.scalars(select(NotionMapping).where(NotionMapping.enabled.is_(True)))}
    results = []
    for entity in [e for e in order if e in mapped]:
        try:
            results.append(asdict(await sync_entity(db, nc, entity)))
        except (NotionError, Invalid, NotFound) as e:
            results.append({"entity": entity, "error": str(e)})
    return results
