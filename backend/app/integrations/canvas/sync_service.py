"""Canvas → local copy (canvas_* tables).

- First run is a full sync; later runs are incremental: Canvas has no "changed since" filter for assignments, so
  each course's assignment list is re-read (one paged request per course) but only rows that changed are written.
  Calendar events are read for a window (2 weeks back, 4 months ahead). Syllabuses are re-read only when older
  than the syllabus interval (default weekly) or when asked for.
- Upserts by Canvas id (no duplicates). A deadline that moved is recorded (previous_due_at, due_changed_at) and
  reported in the sync history. Things that disappear from Canvas are marked (course.active=False, removed=True),
  not deleted, so the source of earlier answers stays verifiable.
- A failure in one course (no permission, deleted) makes the run "partial"; an auth failure stops the run and
  keeps all existing data. Canvas trouble never raises into the rest of the app.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db.models import (CanvasAssignment, CanvasCalendarEvent, CanvasCourse, CanvasSyllabus, CanvasSyncRun,
                           utcnow)
from app.db.session import SessionLocal
from app.integrations.canvas import documents
from app.integrations.canvas import syllabus as syl
from app.integrations.canvas.client import CanvasClient, CanvasError
from app.integrations.canvas.html_text import html_to_text, parse

log = logging.getLogger(__name__)

EVENTS_BACK_DAYS = 14
EVENTS_AHEAD_DAYS = 120
_EXAM = re.compile(r"\b(exam|midterm|mid-term|final exam|finals?\b(?!\s+(project|paper|presentation|essay|report)))",
                   re.I)
_QUIZ = re.compile(r"\bquiz", re.I)
_PROJECT = re.compile(r"\b(project|presentation|term paper|research paper|capstone)\b", re.I)
_CLASS = re.compile(r"\b(class|lecture|lab|seminar|tutorial|recitation|section meeting)\b", re.I)
_FILE_LINK = re.compile(r"/files/(\d+)")


def ts(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_NOT_EXAM = re.compile(r"\b(review|study session|study group|prep|preparation|practice|office hours)\b", re.I)


def assignment_kind(a: dict) -> str:
    name = a.get("name") or ""
    types = a.get("submission_types") or []
    if _EXAM.search(name) and not _NOT_EXAM.search(name):
        return "exam"
    if a.get("is_quiz_assignment") or "online_quiz" in types or _QUIZ.search(name):
        return "quiz"
    if _PROJECT.search(name):
        return "project"
    if "discussion_topic" in types:
        return "discussion"
    return "assignment"


def event_kind(e: dict) -> str:
    title = e.get("title") or ""
    if _NOT_EXAM.search(title):
        return "class" if _CLASS.search(title) or e.get("series_uuid") else "event"
    if _EXAM.search(title):
        return "exam"
    if _QUIZ.search(title):
        return "quiz"
    if _CLASS.search(title) or e.get("series_uuid"):
        return "class"
    return "event"


def _hash(*parts) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()


def _set(obj, **values) -> bool:
    changed = False
    for k, v in values.items():
        if getattr(obj, k) != v:
            setattr(obj, k, v)
            changed = True
    return changed


class CanvasSync:
    def __init__(self, state):
        self.state = state                # CanvasState: client, intervals
        self._lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._lock.locked()

    @staticmethod
    def last_ok(db) -> CanvasSyncRun | None:
        return db.scalar(select(CanvasSyncRun).where(CanvasSyncRun.status.in_(("ok", "partial")))
                         .order_by(CanvasSyncRun.id.desc()).limit(1))

    async def ensure_fresh(self, max_age_minutes: int | None = None) -> None:
        """Background loop entry point: sync if configured and the last good sync is older than the interval."""
        if self.state.client is None or self.running:
            return
        max_age = timedelta(minutes=max_age_minutes or self.state.sync_minutes)
        with SessionLocal() as db:
            last = self.last_ok(db)
            last_any = db.scalar(select(CanvasSyncRun).order_by(CanvasSyncRun.id.desc()).limit(1))
        if last and last.finished_at and utcnow() - last.finished_at < max_age:
            return
        # after an auth error, don't hammer Canvas every loop: wait the normal interval before trying again
        if last_any and last_any.status == "error" and last_any.started_at and utcnow() - last_any.started_at < max_age:
            return
        await self.run(trigger="auto")

    async def run(self, *, trigger: str = "manual", syllabus: bool | None = None) -> dict:
        """One sync. syllabus=None: refresh syllabuses only when due; True: refresh all; False: skip."""
        client = self.state.client
        if client is None:
            return {"status": "not_configured", "message": "Canvas isn't connected. Add it in Settings → Canvas."}
        if self._lock.locked():
            return {"status": "already_running", "message": "A Canvas sync is already running."}
        async with self._lock:
            with SessionLocal() as db:
                first = self.last_ok(db) is None
                run = CanvasSyncRun(kind="full" if first else ("syllabus" if syllabus else "incremental"),
                                    trigger=trigger)
                db.add(run)
                db.commit()
                start_requests = client.requests
                try:
                    problems = await self._sync(db, client, run, syllabus=True if first else syllabus)
                    run.status = "partial" if problems else "ok"
                    run.error = ("; ".join(problems))[:500] if problems else None
                except CanvasError as e:
                    db.rollback()
                    run = db.get(CanvasSyncRun, run.id)
                    run.status, run.error = "error", str(e)[:500]
                    log.warning("Canvas sync failed: %s", e.kind)
                except Exception:
                    db.rollback()
                    run = db.get(CanvasSyncRun, run.id)
                    run.status, run.error = "error", "Unexpected error during Canvas sync (see backend log)."
                    log.exception("Canvas sync crashed")
                run.finished_at = utcnow()
                run.requests = client.requests - start_requests
                db.commit()
                return run_out(run)

    async def _sync(self, db, client: CanvasClient, run: CanvasSyncRun, syllabus: bool | None) -> list[str]:
        problems: list[str] = []
        changes = {"new_courses": 0, "new_assignments": 0, "updated_assignments": 0, "removed_assignments": 0,
                   "deadline_changes": [], "new_events": 0}
        now = utcnow()

        # ---- courses ----
        courses = await client.courses()
        seen = set()
        for c in courses:
            if not c.get("id") or c.get("access_restricted_by_date"):
                continue  # Canvas lists date-restricted courses with almost no fields
            seen.add(int(c["id"]))
            row = db.get(CanvasCourse, int(c["id"]))
            if row is None:
                row = CanvasCourse(id=int(c["id"]), name=c.get("name") or "Untitled course", first_seen_at=now)
                db.add(row)
                changes["new_courses"] += 1
            enr = next((e for e in c.get("enrollments") or [] if e.get("type") in ("student", "StudentEnrollment")),
                       None) or {}
            term = c.get("term") or {}
            _set(row, name=c.get("name") or row.name, course_code=c.get("course_code"),
                 description=html_to_text(c.get("public_description")) or None,
                 term=term.get("name"), start_at=ts(c.get("start_at") or term.get("start_at")),
                 end_at=ts(c.get("end_at") or term.get("end_at")), workflow_state=c.get("workflow_state"),
                 time_zone=c.get("time_zone"),
                 teachers=[{"name": t.get("display_name")} for t in c.get("teachers") or [] if t.get("display_name")]
                 or None,
                 html_url=f"{client.base_url}/courses/{int(c['id'])}",
                 current_score=enr.get("computed_current_score"), current_grade=enr.get("computed_current_grade"),
                 active=True)
            row.synced_at = now
        for row in db.scalars(select(CanvasCourse).where(CanvasCourse.active.is_(True))):
            if row.id not in seen:
                row.active = False  # finished or dropped: archived, not deleted
        db.commit()
        run.courses = len(seen)

        # ---- assignments ----
        total = 0
        for cid in sorted(seen):
            try:
                items = await client.assignments(cid)
            except CanvasError as e:
                if e.kind in ("auth", "network", "rate_limited", "server"):
                    raise
                problems.append(f"{db.get(CanvasCourse, cid).name}: {e}")
                continue
            ids = set()
            for a in items:
                if not a.get("id"):
                    continue
                ids.add(int(a["id"]))
                total += 1
                self._upsert_assignment(db, cid, a, now, changes)
            for old in db.scalars(select(CanvasAssignment).where(CanvasAssignment.course_id == cid,
                                                                 CanvasAssignment.removed.is_(False))):
                if old.id not in ids:
                    old.removed = True
                    changes["removed_assignments"] += 1
            db.commit()
        run.assignments = total

        # ---- calendar events ----
        start, end = now - timedelta(days=EVENTS_BACK_DAYS), now + timedelta(days=EVENTS_AHEAD_DAYS)
        contexts = [f"course_{cid}" for cid in sorted(seen)] + ["user_self"]
        try:
            events = await client.calendar_events(contexts, start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                  end.strftime("%Y-%m-%dT%H:%M:%SZ"))
            run.events = self._store_events(db, events, start, end, now, changes)
        except CanvasError as e:
            if e.kind in ("auth", "network", "rate_limited", "server"):
                raise
            problems.append(f"Calendar: {e}")
        db.commit()

        # ---- syllabuses (less often) ----
        due = timedelta(hours=self.state.syllabus_hours)
        for cid in sorted(seen):
            existing = db.get(CanvasSyllabus, cid)
            if syllabus is False or (syllabus is None and existing and now - existing.fetched_at < due):
                continue
            try:
                await self.refresh_syllabus(db, client, cid)
                run.syllabuses += 1
            except CanvasError as e:
                if e.kind in ("auth", "network", "rate_limited", "server"):
                    raise
                problems.append(f"Syllabus for {db.get(CanvasCourse, cid).name}: {e}")
        if self.state.school_mirror:
            from app.integrations.canvas.school_mirror import mirror
            try:
                changes["school"] = mirror(db)
            except Exception:
                db.rollback()
                log.exception("Copying Canvas into School failed")
                problems.append("Copying into the School page failed (see backend log)")
        try:
            from app.academic.manager import after_canvas_sync
            changes["academic"] = after_canvas_sync(db)
        except Exception:
            db.rollback()
            log.exception("Academic follow-up after Canvas sync failed")
        run.changes = changes
        db.commit()
        return problems

    def _upsert_assignment(self, db, course_id: int, a: dict, now: datetime, changes: dict) -> None:
        row = db.get(CanvasAssignment, int(a["id"]))
        sub = a.get("submission") or {}
        due = ts(a.get("due_at"))
        if row is None:
            row = CanvasAssignment(id=int(a["id"]), course_id=course_id, name=a.get("name") or "Untitled")
            db.add(row)
            changes["new_assignments"] += 1
            changes.setdefault("new_assignment_names", []).append(a.get("name") or "Untitled")
        elif row.due_at != due and not row.removed:
            row.previous_due_at, row.due_changed_at = row.due_at, now
            changes["deadline_changes"].append({"assignment_id": row.id, "name": row.name,
                                                "from": row.due_at.isoformat() if row.due_at else None,
                                                "to": due.isoformat() if due else None})
        was_graded = row.workflow_state == "graded" or row.score is not None
        html = a.get("description")
        changed = _set(
            row, course_id=course_id, name=a.get("name") or row.name, description_html=html,
            description_text=html_to_text(html) or None, kind=assignment_kind(a), due_at=due,
            unlock_at=ts(a.get("unlock_at")), lock_at=ts(a.get("lock_at")),
            points_possible=a.get("points_possible"), submission_types=a.get("submission_types"),
            html_url=a.get("html_url"), published=a.get("published", True) is not False,
            workflow_state=sub.get("workflow_state") if sub else None,
            submitted_at=ts(sub.get("submitted_at")), score=sub.get("score"),
            grade=str(sub["grade"]) if sub.get("grade") is not None else None,
            late=sub.get("late") if sub else None, missing=sub.get("missing") if sub else None,
            excused=sub.get("excused") if sub else None, canvas_updated_at=ts(a.get("updated_at")), removed=False,
            rubric=[{"criterion": r.get("description"), "details": r.get("long_description"),
                     "points": r.get("points")} for r in a.get("rubric") or [] if r.get("description")] or None)
        if changed:
            changes["updated_assignments"] += 1
            row.synced_at = now
        if not was_graded and (row.workflow_state == "graded" or row.score is not None):
            changes.setdefault("graded", []).append(row.name)

    def _store_events(self, db, events: list[dict], start: datetime, end: datetime, now: datetime,
                      changes: dict) -> int:
        seen = set()
        for e in events:
            if not e.get("id") or e.get("workflow_state") == "deleted":
                continue
            try:
                eid = int(e["id"])
            except (TypeError, ValueError):
                continue  # non-numeric ids belong to other item types
            seen.add(eid)
            row = db.get(CanvasCalendarEvent, eid)
            if row is None:
                row = CanvasCalendarEvent(id=eid, context_code=e.get("context_code") or "")
                db.add(row)
                changes["new_events"] += 1
            ctx = e.get("context_code") or ""
            course_id = int(ctx.split("_", 1)[1]) if ctx.startswith("course_") and ctx[7:].isdigit() else None
            if course_id is not None and db.get(CanvasCourse, course_id) is None:
                course_id = None
            _set(row, context_code=ctx, course_id=course_id, title=e.get("title") or "",
                 description_text=html_to_text(e.get("description")) or None,
                 location=e.get("location_name") or e.get("location_address"), kind=event_kind(e),
                 start_at=ts(e.get("start_at")), end_at=ts(e.get("end_at")), all_day=bool(e.get("all_day")),
                 all_day_date=e.get("all_day_date"), series_uuid=e.get("series_uuid"), html_url=e.get("html_url"),
                 removed=False)
            row.synced_at = now
        # events inside the window that Canvas no longer returns were deleted there
        for old in db.scalars(select(CanvasCalendarEvent).where(CanvasCalendarEvent.removed.is_(False),
                                                                CanvasCalendarEvent.start_at >= start,
                                                                CanvasCalendarEvent.start_at <= end)):
            if old.id not in seen:
                old.removed = True
        return len(seen)

    async def refresh_syllabus(self, db, client: CanvasClient, course_id: int) -> CanvasSyllabus:
        """syllabus_body first; if empty or only pointing at a file, try the linked or a 'syllabus' named file."""
        course = await client.course(course_id)
        html = course.get("syllabus_body") or ""
        text, links = parse(html)
        row = db.get(CanvasSyllabus, course_id) or CanvasSyllabus(course_id=course_id)
        db.add(row)
        row.html, row.text, row.source = html or None, text or None, "syllabus_body" if text else "none"
        row.file_name = row.file_url = row.file_content_type = None
        if len(text) < 400:  # empty, or a short "see the attached syllabus" page
            await self._syllabus_file(client, course_id, links, row)
        content = row.text or ""
        digest = _hash(row.source, content)
        if digest != row.content_hash or row.extracted is None:
            row.extracted = syl.extract(content) if content else None
            row.content_hash = digest
        row.fetched_at = utcnow()
        db.commit()
        return row

    async def _syllabus_file(self, client: CanvasClient, course_id: int, links, row: CanvasSyllabus) -> None:
        candidates: list[dict] = []
        for href, _label in links:
            m = _FILE_LINK.search(href or "")
            if m:
                try:
                    candidates.append(await client.file(int(m.group(1))))
                except CanvasError as e:
                    if e.kind in ("auth", "network", "rate_limited", "server"):
                        raise
        if not candidates:
            try:  # students often can't list course files: that's fine, we just report it
                candidates = [f for f in await client.files(course_id, "syllabus")
                              if "syllab" in (f.get("display_name") or "").lower()][:1]
            except CanvasError as e:
                if e.kind in ("auth", "network", "rate_limited", "server"):
                    raise
                return
        if not candidates:
            return
        f = candidates[0]
        ctype = (f.get("content-type") or f.get("content_type") or "").lower()
        row.file_name = f.get("display_name") or f.get("filename")
        row.file_url = f.get("html_url") or (f"{client.base_url}/courses/{course_id}/files/{f.get('id')}"
                                             if f.get("id") else None)
        row.file_content_type = ctype or None
        file_text = ""
        if f.get("url") and documents.kind_of(ctype, row.file_name):
            got_type, data = await client.download(f["url"])
            file_text = documents.extract_text(data, ctype or got_type, row.file_name)
        if file_text.strip():
            row.text = ((row.text + "\n\n") if row.text else "") + file_text
            row.source = "file"
        elif row.source == "none":
            row.source = "file"  # we know the file, but got no text from it (scanned PDF, old .doc, …): reported


def run_out(r: CanvasSyncRun | None) -> dict | None:
    if r is None:
        return None
    ch = r.changes or {}
    return {"id": r.id, "kind": r.kind, "trigger": r.trigger, "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "courses": r.courses, "assignments": r.assignments, "events": r.events, "syllabuses": r.syllabuses,
            "requests": r.requests, "error": r.error,
            "new_assignments": ch.get("new_assignments", 0), "removed_assignments": ch.get("removed_assignments", 0),
            "deadline_changes": ch.get("deadline_changes", []), "school": ch.get("school")}
