"""Agent API for the Mac app: status, tasks, approvals, journal, notes, reports, discoveries, memory, schedules,
settings and search. Local only (same token as the rest of the API); nothing here is reachable from Telegram
except approvals through the owner's buttons."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.agent import journal, memory, permissions, scheduler, web
from app.agent import settings as agent_settings
from app.agent.runner import classify, create_task, resolve_approval
from app.db.models import (AgentApproval, AgentJournal, AgentNote, AgentNoteRevision, AgentReport, AgentSchedule,
                           AgentSource, AgentStep, AgentTask, Discovery, Memory, utcnow)
from app.db.session import get_db
from app.services.common import day_bounds, user_tz

router = APIRouter(prefix="/agent", tags=["agent"])


def _runner(request: Request):
    r = getattr(request.app.state, "agent_runner", None)
    if r is None:
        raise HTTPException(503, "The agent isn't running")
    return r


def _get(db: Session, model, oid: int, what: str):
    o = db.get(model, oid)
    if o is None:
        raise HTTPException(404, f"{what} not found")
    return o


# ---------------------------------------------------------------- serialisers

def task_out(t: AgentTask, full: bool = False) -> dict:
    out = {"id": t.id, "title": t.title, "objective": t.objective, "kind": t.kind, "status": t.status,
           "origin": t.origin, "project": t.project, "plan": t.plan, "current_action": t.current_action,
           "tool_calls": t.tool_calls, "pages_read": t.pages_read, "seconds_used": round(t.seconds_used or 0),
           "limits": t.limits, "model": t.model, "result": t.result, "error": t.error, "created_at": t.created_at,
           "started_at": t.started_at, "finished_at": t.finished_at, "last_activity_at": t.last_activity_at,
           "retry_of": t.retry_of}
    if full:
        out["steps"] = [{"id": s.id, "tool": s.tool, "arguments": s.arguments, "purpose": s.purpose,
                         "status": s.status, "output": s.output, "error": s.error, "started_at": s.started_at,
                         "finished_at": s.finished_at} for s in t.steps]
    return out


def journal_out(e: AgentJournal) -> dict:
    return {"id": e.id, "at": e.at, "category": e.category, "task_id": e.task_id, "task_title": e.task_title,
            "action": e.action, "purpose": e.purpose, "outcome": e.outcome, "sources": e.sources or [],
            "status": e.status, "details": e.details, "project": e.project}


def note_out(n: AgentNote, full: bool = True) -> dict:
    out = {"id": n.id, "title": n.title, "topic": n.topic, "category": n.category, "summary": n.summary,
           "created_at": n.created_at, "updated_at": n.updated_at, "project": n.project, "task_id": n.task_id,
           "related_topics": n.related_topics or [], "linked_note_ids": n.linked_note_ids or [],
           "source_count": len(n.sources or [])}
    if full:
        out.update({"objective": n.objective, "findings": n.findings, "sources": n.sources or [],
                    "conclusions": n.conclusions, "follow_ups": n.follow_ups or [],
                    "revisions": len(n.revisions)})
    return out


def report_out(r: AgentReport, full: bool = True) -> dict:
    out = {"id": r.id, "task_id": r.task_id, "kind": r.kind, "title": r.title, "created_at": r.created_at,
           "outcome": r.outcome, "project": r.project}
    if full:
        out.update({"objective": r.objective, "plan": r.plan, "actions": r.actions or [], "sources": r.sources or [],
                    "findings": r.findings, "errors": r.errors or [], "next_steps": r.next_steps or []})
    return out


def discovery_out(d: Discovery) -> dict:
    return {"id": d.id, "topic": d.topic, "description": d.description, "why": d.why, "sources": d.sources or [],
            "related_topics": d.related_topics or [], "interest": d.interest, "score": d.score, "saved": d.saved,
            "dismissed": d.dismissed, "created_at": d.created_at, "task_id": d.task_id,
            "deeper_task_id": d.deeper_task_id}


def approval_out(a: AgentApproval, db: Session) -> dict:
    t = db.get(AgentTask, a.task_id) if a.task_id else None
    return {"id": a.id, "task_id": a.task_id, "task_title": t.title if t else None, "tool": a.tool,
            "category": a.category, "category_label": agent_settings.CATEGORIES.get(a.category, a.category),
            "summary": a.summary, "arguments": a.arguments, "status": a.status, "created_at": a.created_at,
            "decided_at": a.decided_at, "decided_via": a.decided_via, "result": a.result}


def memory_out(m: Memory) -> dict:
    return {"id": m.id, "content": m.content, "category": m.category, "importance": m.importance or 3,
            "source": m.source, "use_count": m.use_count or 0, "last_used_at": m.last_used_at,
            "created_at": m.created_at, "updated_at": m.updated_at}


def schedule_out(s: AgentSchedule) -> dict:
    return {"id": s.id, "name": s.name, "kind": s.kind, "objective": s.objective, "every_minutes": s.every_minutes,
            "at_time": s.at_time, "weekday": s.weekday, "respect_quiet": s.respect_quiet, "enabled": s.enabled,
            "builtin": s.builtin, "next_run_at": s.next_run_at, "last_run_at": s.last_run_at,
            "last_status": s.last_status}


# ---------------------------------------------------------------- status & settings

@router.get("/status")
async def status(request: Request, db: Session = Depends(get_db)):
    s = agent_settings.get(db)
    scheduler.ensure_builtins(db)
    counts = dict(db.execute(select(AgentTask.status, func.count()).group_by(AgentTask.status)).all())
    active = list(db.scalars(select(AgentTask).where(AgentTask.status.in_(("running", "queued", "waiting_approval",
                                                                             "paused"))).order_by(AgentTask.id)))
    pending = db.scalar(select(func.count(AgentApproval.id)).where(AgentApproval.status == "pending")) or 0
    nxt = list(db.scalars(select(AgentSchedule).where(AgentSchedule.enabled.is_(True))
                          .order_by(AgentSchedule.next_run_at).limit(3)))
    today_start, _ = day_bounds(utcnow().astimezone(user_tz(db)).date(), user_tz(db))
    runner = getattr(request.app.state, "agent_runner", None)
    state = ("off" if not s.enabled else "waiting" if pending else
             "working" if runner and runner.busy() else "idle")
    return {"enabled": s.enabled, "mode": s.mode, "state": state, "counts": counts,
            "active": [task_out(t) for t in active], "pending_approvals": pending,
            "current_page": dict(web.CURRENT) if web.CURRENT else None,
            "actions_today": db.scalar(select(func.count(AgentJournal.id)).where(AgentJournal.at >= today_start)) or 0,
            "next_schedules": [schedule_out(x) for x in nxt], "youtube": web.youtube_configured(), "brave": web.brave_configured(),
            "workspace": str(agent_settings.workspace())}


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    s = agent_settings.get(db)
    return {**s.model_dump(), "categories": agent_settings.CATEGORIES, "effective": permissions.summary(s),
            "blocked_commands": sorted(agent_settings.BLOCKED_COMMANDS), "workspace": str(agent_settings.workspace())}


@router.patch("/settings")
def patch_settings(patch: dict, db: Session = Depends(get_db)):
    patch = {k: v for k, v in patch.items() if k not in ("categories", "effective", "blocked_commands", "workspace")}
    try:
        s = agent_settings.save(db, patch)
    except ValueError as e:
        raise HTTPException(422, str(e).split("\n")[-1] if "validation" in str(e) else str(e))
    scheduler.ensure_builtins(db)
    from app.agent.files import ensure_workspace
    ensure_workspace()
    journal.log(db, category="system", action="Agent settings changed (by you)", status="completed",
                details=", ".join(sorted(patch)))
    return get_settings(db)


class KeyIn(BaseModel):
    key: str | None = Field(default=None, max_length=200)


@router.put("/youtube-key")
def youtube_key(body: KeyIn):
    """The Mac app hands over the key from the Keychain. Kept in memory only; never sent to the model."""
    web.set_youtube_key(body.key)
    return {"configured": web.youtube_configured()}


@router.put("/brave-key")
def brave_key(body: KeyIn):
    """Optional Brave Search API key (official API), handed over from the Keychain; memory only."""
    web.set_brave_key(body.key)
    return {"configured": web.brave_configured()}


@router.get("/accessibility")
async def accessibility():
    from app.agent.execution import accessibility_ok
    return {"granted": await accessibility_ok()}


# ---------------------------------------------------------------- tasks

class TaskIn(BaseModel):
    objective: str = Field(min_length=3, max_length=4000)
    title: str | None = Field(default=None, max_length=200)
    kind: Literal["auto", "quick", "research", "analysis"] = "auto"
    project: str | None = Field(default=None, max_length=100)
    limits: dict | None = None


@router.post("/classify")
def classify_text(body: TaskIn):
    return {"kind": classify(body.objective)}


@router.post("/tasks", status_code=201)
async def new_task(body: TaskIn, request: Request, db: Session = Depends(get_db)):
    try:
        t = create_task(db, body.objective, kind=body.kind, title=body.title, project=body.project, limits=body.limits)
    except ValueError as e:
        raise HTTPException(422, str(e))
    r = getattr(request.app.state, "agent_runner", None)
    if r is not None and request.app.state.config.reminders:
        r.start_queued()
    return task_out(t)


@router.get("/tasks")
def list_tasks(status: str | None = None, kind: str | None = None, q: str | None = None, project: str | None = None,
               limit: int = 50, before_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(AgentTask)
    if status:
        stmt = stmt.where(AgentTask.status.in_(status.split(",")))
    if kind:
        stmt = stmt.where(AgentTask.kind.in_(kind.split(",")))
    if project:
        stmt = stmt.where(AgentTask.project == project)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(AgentTask.title.ilike(like), AgentTask.objective.ilike(like), AgentTask.result.ilike(like)))
    if before_id:
        stmt = stmt.where(AgentTask.id < before_id)
    return [task_out(t) for t in db.scalars(stmt.order_by(AgentTask.id.desc()).limit(min(limit, 200)))]


@router.get("/tasks/{task_id}")
def get_task(task_id: int, db: Session = Depends(get_db)):
    t = _get(db, AgentTask, task_id, "Task")
    out = task_out(t, full=True)
    out["sources"] = [{"id": s.id, "url": s.url, "title": s.title, "kind": s.kind, "accessed_at": s.accessed_at}
                      for s in db.scalars(select(AgentSource).where(AgentSource.task_id == t.id).order_by(AgentSource.id))]
    out["approvals"] = [approval_out(a, db) for a in db.scalars(select(AgentApproval).where(AgentApproval.task_id == t.id))]
    out["journal"] = [journal_out(e) for e in db.scalars(select(AgentJournal).where(AgentJournal.task_id == t.id)
                                                          .order_by(AgentJournal.at, AgentJournal.id))]
    rep = db.scalar(select(AgentReport).where(AgentReport.task_id == t.id).order_by(AgentReport.id.desc()))
    out["report_id"] = rep.id if rep else None
    out["note_ids"] = [n.id for n in db.scalars(select(AgentNote).where(AgentNote.task_id == t.id))]
    return out


@router.post("/tasks/{task_id}/{action}")
async def task_action(task_id: int, action: Literal["pause", "resume", "cancel", "retry"], request: Request,
                db: Session = Depends(get_db)):
    t = _get(db, AgentTask, task_id, "Task")
    if action == "pause":
        if t.status not in ("queued", "running", "waiting_approval"):
            raise HTTPException(422, f"Can't pause a {t.status} task")
        t.status, t.current_action = "paused", "Paused by you"
        journal.log(db, category="planning", action="Paused by you", task=t, status="completed", commit=False)
    elif action == "resume":
        if t.status != "paused":
            raise HTTPException(422, f"Can't resume a {t.status} task")
        pending = db.scalar(select(AgentApproval.id).where(AgentApproval.task_id == t.id, AgentApproval.status == "pending"))
        t.status = "waiting_approval" if pending else "queued"
        t.error, t.current_action = None, "Resuming"
        journal.log(db, category="planning", action="Resumed by you", task=t, status="completed", commit=False)
    elif action == "cancel":
        if t.status in ("completed", "failed", "canceled"):
            raise HTTPException(422, f"The task is already {t.status}")
        t.status, t.finished_at, t.current_action = "canceled", utcnow(), None
        for a in db.scalars(select(AgentApproval).where(AgentApproval.task_id == t.id, AgentApproval.status == "pending")):
            a.status, a.decided_at = "expired", utcnow()
        journal.log(db, category="planning", action=f"Canceled by you: {t.title}", task=t, status="canceled", commit=False)
        db.commit()
        r = getattr(request.app.state, "agent_runner", None)
        if r:
            r.cancel(t.id)
        return task_out(t)
    else:  # retry
        if t.status not in ("failed", "canceled", "completed"):
            raise HTTPException(422, "Only finished, failed or canceled tasks can be retried")
        n = create_task(db, t.objective, kind=t.kind, title=t.title, origin="retry", project=t.project,
                        limits=t.limits, retry_of=t.id)
        return task_out(n)
    db.commit()
    return task_out(t)


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int, request: Request, db: Session = Depends(get_db)):
    t = _get(db, AgentTask, task_id, "Task")
    if t.status in ("running", "queued", "waiting_approval"):
        raise HTTPException(422, "Cancel the task before deleting it")
    db.delete(t)
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- approvals

@router.get("/approvals")
def approvals(status: str = "pending", db: Session = Depends(get_db)):
    stmt = select(AgentApproval)
    if status != "all":
        stmt = stmt.where(AgentApproval.status == status)
    return [approval_out(a, db) for a in db.scalars(stmt.order_by(AgentApproval.id.desc()).limit(100))]


class Decision(BaseModel):
    approve: bool


@router.post("/approvals/{approval_id}")
async def decide(approval_id: int, body: Decision, request: Request, db: Session = Depends(get_db)):
    try:
        a = await resolve_approval(request.app.state, approval_id, body.approve, via="app")
    except LookupError:
        raise HTTPException(404, "Approval not found")
    except ValueError as e:
        raise HTTPException(409, str(e))
    r = getattr(request.app.state, "agent_runner", None)
    if r is not None and request.app.state.config.reminders:
        r.start_queued()
    db.expire_all()
    return approval_out(db.get(AgentApproval, a.id), db)


# ---------------------------------------------------------------- journal & timeline

@router.get("/journal")
def get_journal(day: date | None = None, start: datetime | None = None, end: datetime | None = None,
                category: str | None = None, status: str | None = None, task_id: int | None = None,
                project: str | None = None, q: str | None = None, limit: int = 100, before_id: int | None = None,
                db: Session = Depends(get_db)):
    stmt = select(AgentJournal)
    if day:
        s, e = day_bounds(day, user_tz(db))
        stmt = stmt.where(AgentJournal.at >= s, AgentJournal.at < e)
    if start:
        stmt = stmt.where(AgentJournal.at >= start)
    if end:
        stmt = stmt.where(AgentJournal.at < end)
    if category:
        stmt = stmt.where(AgentJournal.category.in_(category.split(",")))
    if status:
        stmt = stmt.where(AgentJournal.status.in_(status.split(",")))
    if task_id:
        stmt = stmt.where(AgentJournal.task_id == task_id)
    if project:
        stmt = stmt.where(AgentJournal.project == project)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(AgentJournal.action.ilike(like), AgentJournal.outcome.ilike(like),
                              AgentJournal.task_title.ilike(like), AgentJournal.purpose.ilike(like)))
    if before_id:
        stmt = stmt.where(AgentJournal.id < before_id)
    order = (AgentJournal.at, AgentJournal.id) if day else (AgentJournal.at.desc(), AgentJournal.id.desc())
    return [journal_out(e) for e in db.scalars(stmt.order_by(*order).limit(min(limit, 500)))]


@router.get("/journal/categories")
def journal_categories(db: Session = Depends(get_db)):
    return sorted(c for c in db.scalars(select(AgentJournal.category).distinct()) if c)


@router.delete("/journal/{entry_id}", status_code=204)
def delete_entry(entry_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, AgentJournal, entry_id, "Entry"))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- notes

class NoteIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    topic: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=50)
    objective: str | None = None
    summary: str | None = None
    findings: str | None = None
    conclusions: str | None = None
    related_topics: list[str] | None = None
    follow_ups: list[str] | None = None
    sources: list[dict] | None = None
    project: str | None = Field(default=None, max_length=100)
    linked_note_ids: list[int] | None = None


@router.get("/notes")
def list_notes(q: str = "", category: str | None = None, topic: str | None = None, project: str | None = None,
               db: Session = Depends(get_db)):
    return [note_out(n, full=False) for n in journal.search_notes(db, q, 200, category, topic, project)]


@router.post("/notes", status_code=201)
def new_note(body: NoteIn, db: Session = Depends(get_db)):
    if not body.title:
        raise HTTPException(422, "A note needs a title")
    return note_out(journal.create_note(db, by="user", **body.model_dump(exclude_none=True)))


@router.get("/notes/{note_id}")
def get_note(note_id: int, db: Session = Depends(get_db)):
    return note_out(_get(db, AgentNote, note_id, "Note"))


@router.patch("/notes/{note_id}")
def edit_note(note_id: int, body: NoteIn, db: Session = Depends(get_db)):
    n = _get(db, AgentNote, note_id, "Note")
    return note_out(journal.edit_note(db, n, body.model_dump(exclude_unset=True), by="user"))


@router.get("/notes/{note_id}/revisions")
def note_revisions(note_id: int, db: Session = Depends(get_db)):
    _get(db, AgentNote, note_id, "Note")
    return [{"id": r.id, "at": r.at, "by": r.by, "snapshot": r.snapshot}
            for r in db.scalars(select(AgentNoteRevision).where(AgentNoteRevision.note_id == note_id)
                                .order_by(AgentNoteRevision.id.desc()))]


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, AgentNote, note_id, "Note"))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- reports

@router.get("/reports")
def list_reports(q: str = "", kind: str | None = None, db: Session = Depends(get_db)):
    stmt = select(AgentReport)
    if kind:
        stmt = stmt.where(AgentReport.kind == kind)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(AgentReport.title.ilike(like), AgentReport.findings.ilike(like),
                              AgentReport.outcome.ilike(like)))
    return [report_out(r, full=False) for r in db.scalars(stmt.order_by(AgentReport.id.desc()).limit(200))]


@router.get("/reports/{report_id}")
def get_report(report_id: int, db: Session = Depends(get_db)):
    return report_out(_get(db, AgentReport, report_id, "Report"))


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, AgentReport, report_id, "Report"))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- discoveries

@router.get("/discoveries")
def list_discoveries(saved: bool | None = None, include_dismissed: bool = False, q: str = "",
                     db: Session = Depends(get_db)):
    stmt = select(Discovery)
    if saved is not None:
        stmt = stmt.where(Discovery.saved.is_(saved))
    if not include_dismissed:
        stmt = stmt.where(Discovery.dismissed.is_(False))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Discovery.topic.ilike(like), Discovery.description.ilike(like)))
    return [discovery_out(d) for d in db.scalars(stmt.order_by(Discovery.id.desc()).limit(200))]


class DiscoveryPatch(BaseModel):
    saved: bool | None = None
    dismissed: bool | None = None


@router.patch("/discoveries/{discovery_id}")
def patch_discovery(discovery_id: int, body: DiscoveryPatch, db: Session = Depends(get_db)):
    d = _get(db, Discovery, discovery_id, "Discovery")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(d, k, v)
    db.commit()
    return discovery_out(d)


@router.post("/discoveries/{discovery_id}/research", status_code=201)
def research_discovery(discovery_id: int, request: Request, db: Session = Depends(get_db)):
    d = _get(db, Discovery, discovery_id, "Discovery")
    t = create_task(db, f"Research “{d.topic}” in depth. Starting point: {d.description[:600]} "
                        f"Related: {', '.join(d.related_topics or [])}. Prepare a thorough research note and report.",
                    kind="research", title=f"Deeper: {d.topic}"[:200], project=d.interest)
    d.deeper_task_id, d.saved = t.id, True
    db.commit()
    return task_out(t)


@router.delete("/discoveries/{discovery_id}", status_code=204)
def delete_discovery(discovery_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Discovery, discovery_id, "Discovery"))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- memory

class MemoryIn(BaseModel):
    content: str | None = Field(default=None, min_length=3, max_length=500)
    category: str | None = None
    importance: int | None = Field(default=None, ge=1, le=5)


@router.get("/memory")
def list_memory(category: str | None = None, q: str = "", db: Session = Depends(get_db)):
    memory.migrate(db)
    stmt = select(Memory)
    if category:
        stmt = stmt.where(Memory.category == category)
    if q:
        stmt = stmt.where(Memory.content.ilike(f"%{q}%"))
    return {"categories": memory.CATEGORIES,
            "items": [memory_out(m) for m in db.scalars(stmt.order_by(Memory.updated_at.desc()))]}


@router.post("/memory", status_code=201)
def add_memory(body: MemoryIn, db: Session = Depends(get_db)):
    if not body.content:
        raise HTTPException(422, "Write the memory")
    try:
        m, what = memory.remember(db, body.content, body.category or "knowledge", body.importance or 3, source="you")
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {**memory_out(m), "result": what}


@router.patch("/memory/{memory_id}")
def edit_memory(memory_id: int, body: MemoryIn, db: Session = Depends(get_db)):
    m = _get(db, Memory, memory_id, "Memory")
    if body.content is not None:
        m.content = " ".join(body.content.split())
    if body.category is not None:
        if body.category not in memory.CATEGORIES:
            raise HTTPException(422, "Unknown category")
        m.category = body.category
    if body.importance is not None:
        m.importance = body.importance
    m.updated_at = utcnow()
    db.commit()
    return memory_out(m)


@router.delete("/memory/{memory_id}", status_code=204)
def delete_memory(memory_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Memory, memory_id, "Memory"))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- schedules

class ScheduleIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    kind: Literal["monitor", "custom"] = "monitor"
    objective: str | None = Field(default=None, max_length=2000)
    every_hours: float | None = Field(default=None, ge=0.5, le=24 * 14)
    at_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: int | None = Field(default=None, ge=0, le=6)
    enabled: bool | None = None
    respect_quiet: bool | None = None


@router.get("/schedules")
def list_schedules(db: Session = Depends(get_db)):
    scheduler.ensure_builtins(db)
    return [schedule_out(s) for s in db.scalars(select(AgentSchedule).order_by(AgentSchedule.builtin.desc(),
                                                                                AgentSchedule.id))]


@router.post("/schedules", status_code=201)
def add_schedule(body: ScheduleIn, db: Session = Depends(get_db)):
    if not body.name or not body.objective:
        raise HTTPException(422, "Give the schedule a name and what to do")
    if not body.every_hours and not body.at_time:
        raise HTTPException(422, "Choose how often (every N hours, or a daily/weekly time)")
    s = AgentSchedule(name=body.name, kind=body.kind, objective=body.objective,
                      every_minutes=int(body.every_hours * 60) if body.every_hours else None,
                      at_time=None if body.every_hours else body.at_time, weekday=body.weekday,
                      respect_quiet=True if body.respect_quiet is None else body.respect_quiet)
    s.next_run_at = scheduler.next_run(s, utcnow(), user_tz(db))
    db.add(s)
    db.commit()
    return schedule_out(s)


@router.patch("/schedules/{schedule_id}")
def edit_schedule(schedule_id: int, body: ScheduleIn, db: Session = Depends(get_db)):
    s = _get(db, AgentSchedule, schedule_id, "Schedule")
    patch = body.model_dump(exclude_unset=True)
    if s.builtin and set(patch) - {"enabled", "respect_quiet", "at_time"}:
        raise HTTPException(422, "Built-in schedules follow Settings → Agent; you can only turn them on/off or change the time")
    for k in ("name", "objective", "weekday", "enabled", "respect_quiet", "at_time"):
        if k in patch:
            setattr(s, k, patch[k])
    if patch.get("every_hours"):
        s.every_minutes, s.at_time = int(patch["every_hours"] * 60), None
    elif "at_time" in patch and patch["at_time"]:
        s.every_minutes = None
    s.next_run_at = scheduler.next_run(s, utcnow(), user_tz(db))
    db.commit()
    return schedule_out(s)


@router.post("/schedules/{schedule_id}/run")
async def run_schedule(schedule_id: int, request: Request, db: Session = Depends(get_db)):
    s = _get(db, AgentSchedule, schedule_id, "Schedule")
    s.next_run_at = utcnow() - timedelta(seconds=1)
    s.enabled = True
    db.commit()
    ran = await scheduler.tick(request.app.state)
    return {"ran": ran}


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: int, db: Session = Depends(get_db)):
    s = _get(db, AgentSchedule, schedule_id, "Schedule")
    if s.builtin:
        raise HTTPException(422, "Built-in schedules can be turned off, not deleted")
    db.delete(s)
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- search across everything

@router.get("/search")
def search(q: str, db: Session = Depends(get_db)):
    if len(q.strip()) < 2:
        return {"journal": [], "notes": [], "reports": [], "discoveries": [], "tasks": []}
    like = f"%{q.strip()}%"
    return {
        "journal": [journal_out(e) for e in db.scalars(select(AgentJournal).where(or_(
            AgentJournal.action.ilike(like), AgentJournal.outcome.ilike(like), AgentJournal.task_title.ilike(like)))
            .order_by(AgentJournal.at.desc()).limit(30))],
        "notes": [note_out(n, full=False) for n in journal.search_notes(db, q, 20)] or
                 [note_out(n, full=False) for n in db.scalars(select(AgentNote).where(or_(
                     AgentNote.title.ilike(like), AgentNote.findings.ilike(like))).limit(20))],
        "reports": [report_out(r, full=False) for r in db.scalars(select(AgentReport).where(or_(
            AgentReport.title.ilike(like), AgentReport.findings.ilike(like), AgentReport.outcome.ilike(like)))
            .order_by(AgentReport.id.desc()).limit(20))],
        "discoveries": [discovery_out(d) for d in db.scalars(select(Discovery).where(or_(
            Discovery.topic.ilike(like), Discovery.description.ilike(like))).limit(20))],
        "tasks": [task_out(t) for t in db.scalars(select(AgentTask).where(or_(
            AgentTask.title.ilike(like), AgentTask.objective.ilike(like))).order_by(AgentTask.id.desc()).limit(20))],
    }


@router.get("/projects")
def projects(db: Session = Depends(get_db)):
    names = set(db.scalars(select(AgentTask.project).distinct())) | set(db.scalars(select(AgentNote.project).distinct()))
    return sorted(n for n in names if n)


@router.get("/insights")
def insights(days: int = 7, db: Session = Depends(get_db)):
    from app.agent import daily
    return daily.analyze(db, max(1, min(days, 21)))
