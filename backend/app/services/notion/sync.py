"""One-way sync: app -> Notion, on demand.

Duplicate protection:
1. Every pushed row gets a SyncRecord (local id <-> Notion page id); re-syncing updates that page.
2. Before creating a page for a never-synced row, we look in the data source for a page with exactly
   the same title that isn't linked yet. If there's exactly one, we link to it instead of creating a copy.
3. Unchanged rows are skipped (content hash), so repeated syncs make no Notion calls for them.

If you delete a synced page in Notion, it is NOT re-created (you probably meant it); it's reported.
Deleting something in the app does not delete it in Notion.
"""

import hashlib
import json
import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Assignment, Course, Goal, Habit, Note, NotionMapping, SyncRecord, Task, utcnow
from app.services.common import Invalid
from app.services.notion.client import NotionClient, NotionError
from app.services.notion.convert import markdown_to_blocks
from app.services.notion.mapping import MappingError, fields_for, schema_properties, to_property, validate

log = logging.getLogger(__name__)

MODELS = {"tasks": Task, "assignments": Assignment, "courses": Course, "notes": Note, "goals": Goal, "habits": Habit}


@dataclass
class SyncResult:
    entity: str
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    linked_existing: int = 0
    deleted_in_notion: int = 0
    failed: list[dict] = field(default_factory=list)


def _local_value(entity: str, row, key: str, db: Session):
    if key == "course":
        course = db.get(Course, row.course_id) if getattr(row, "course_id", None) else None
        if course is None:
            return (None, None)
        rec = db.scalar(select(SyncRecord).where(SyncRecord.entity == "courses", SyncRecord.local_id == course.id))
        return (course.name, rec.notion_page_id if rec else None)
    return getattr(row, key, None)


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


async def sync_entity(db: Session, client: NotionClient, entity: str) -> SyncResult:
    mapping = db.scalar(select(NotionMapping).where(NotionMapping.entity == entity))
    if mapping is None or not mapping.enabled:
        raise Invalid(f"No enabled Notion mapping for {entity}. Set one up in Settings → Notion.")
    ds = await client.get_data_source(mapping.data_source_id)
    props = schema_properties(ds)
    for name, p in props.items():
        p.setdefault("name", name)
    problems = validate(entity, mapping.property_map, props)
    if problems:
        raise Invalid("The Notion mapping needs fixing: " + "; ".join(problems))

    fields = {f.key: f for f in fields_for(entity)}
    title_key = next(f.key for f in fields.values() if f.required)
    title_prop = mapping.property_map[title_key]
    records = {r.local_id: r for r in db.scalars(select(SyncRecord).where(SyncRecord.entity == entity))}
    linked_pages = {r.notion_page_id for r in db.scalars(select(SyncRecord))}
    result = SyncResult(entity=entity)

    for row in db.scalars(select(MODELS[entity]).order_by(MODELS[entity].id)):
        title = getattr(row, title_key)
        try:
            properties = {}
            for key, prop_name in mapping.property_map.items():
                if prop_name:
                    properties[prop_name] = to_property(fields[key], props[prop_name], _local_value(entity, row, key, db))
            body = row.content if entity == "notes" else None
            digest = _hash(properties) + (_hash(body) if body is not None else "")
            rec = records.get(row.id)

            if rec and rec.local_hash == digest:
                result.unchanged += 1
                continue

            if rec:
                try:
                    await client.update_page(rec.notion_page_id, properties)
                except NotionError as e:
                    if e.status == 404 or (e.status == 400 and "archived" in str(e).lower()):
                        result.deleted_in_notion += 1
                        continue
                    raise
                if body is not None and rec.local_hash[16:] != digest[16:]:
                    await _replace_body(client, rec.notion_page_id, body)
                rec.local_hash = digest
                rec.last_synced_at = utcnow()
                result.updated += 1
            else:
                existing = await client.query_data_source(
                    mapping.data_source_id, filter={"property": title_prop, "title": {"equals": title}}, page_size=5)
                candidates = [p for p in existing if p["id"] not in linked_pages and not p.get("archived")]
                if len(candidates) == 1:
                    page_id = candidates[0]["id"]
                    await client.update_page(page_id, properties)
                    if body is not None:
                        await _replace_body(client, page_id, body)
                    result.linked_existing += 1
                else:
                    page = await client.create_page({"type": "data_source_id", "data_source_id": mapping.data_source_id},
                                                    properties, markdown_to_blocks(body) if body else None)
                    page_id = page["id"]
                    result.created += 1
                db.add(SyncRecord(entity=entity, local_id=row.id, notion_page_id=page_id, local_hash=digest))
                linked_pages.add(page_id)
            db.commit()  # save progress row by row, so a failure halfway doesn't cause duplicates next time
        except (NotionError, MappingError) as e:
            db.rollback()
            result.failed.append({"local_id": row.id, "title": title, "error": str(e)})
            if isinstance(e, NotionError) and e.status in (401, 403):
                break  # token problem: every other row would fail the same way
    log.info("Notion sync %s: +%d ~%d =%d linked %d failed %d", entity, result.created, result.updated,
             result.unchanged, result.linked_existing, len(result.failed))
    return result


async def _replace_body(client: NotionClient, page_id: str, markdown: str) -> None:
    for block in await client.list_children(page_id):
        await client.delete_block(block["id"])
    blocks = markdown_to_blocks(markdown)
    if blocks:
        await client.append_blocks(page_id, blocks)
