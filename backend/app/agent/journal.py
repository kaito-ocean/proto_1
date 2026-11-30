"""The agent's records: journal entries, research notes (with revisions), reports and sources.

Rules (the code enforces what it can):
- Journal rows are written by the runner when something actually happened, with the real time and real status
  (completed / failed / awaiting_approval / attempted / canceled). Plans are never logged as done.
- Notes are never silently overwritten: every change stores the previous version as a revision, and the agent can
  only append findings (the user can edit freely; that's recorded too).
"""

from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import AgentJournal, AgentNote, AgentNoteRevision, AgentReport, AgentSource, AgentTask, utcnow

NOTE_FIELDS = ("title", "topic", "category", "objective", "summary", "findings", "sources", "related_topics",
               "linked_note_ids", "conclusions", "follow_ups", "project")


def log(db: Session, *, category: str, action: str, status: str, task: AgentTask | None = None,
        purpose: str | None = None, outcome: str | None = None, sources: list | None = None,
        details: str | None = None, at: datetime | None = None, commit: bool = True) -> AgentJournal:
    e = AgentJournal(at=at or utcnow(), category=category, task_id=task.id if task else None,
                     task_title=task.title if task else None, action=action[:500],
                     purpose=(purpose or None) and purpose[:500], outcome=outcome, sources=sources or None,
                     status=status, details=details, project=task.project if task else None)
    db.add(e)
    if commit:
        db.commit()
    return e


def add_source(db: Session, task: AgentTask | None, url: str, title: str | None, kind: str,
               excerpt: str | None = None) -> AgentSource:
    src = AgentSource(task_id=task.id if task else None, url=url[:2000], title=(title or url)[:500], kind=kind,
                      excerpt=(excerpt or "")[:600] or None)
    db.add(src)
    db.commit()
    return src


# ---------------------------------------------------------------- notes

def _snapshot(n: AgentNote) -> dict:
    return {f: getattr(n, f) for f in NOTE_FIELDS}


def _merge_sources(old: list | None, new: list | None) -> list:
    out, seen = list(old or []), {(s.get("url") or s.get("title")) for s in old or []}
    for s in new or []:
        k = s.get("url") or s.get("title")
        if k and k not in seen:
            seen.add(k)
            out.append({**s, "accessed": s.get("accessed") or utcnow().date().isoformat()})
    return out


def create_note(db: Session, by: str = "agent", task_id: int | None = None, **fields) -> AgentNote:
    data = {k: v for k, v in fields.items() if k in NOTE_FIELDS and v not in (None, "", [])}
    if not data.get("title"):
        raise ValueError("A note needs a title")
    data["sources"] = _merge_sources([], data.get("sources"))
    n = AgentNote(task_id=task_id, **data)
    db.add(n)
    db.commit()
    db.refresh(n)
    return n


def append_note(db: Session, note: AgentNote, *, by: str = "agent", findings: str | None = None,
                summary: str | None = None, conclusions: str | None = None, sources: list | None = None,
                related_topics: list | None = None, follow_ups: list | None = None) -> AgentNote:
    """Add to a note (the agent's only way to change one). The previous version is kept as a revision."""
    db.add(AgentNoteRevision(note_id=note.id, by=by, snapshot=_snapshot(note)))
    stamp = utcnow().strftime("%Y-%m-%d %H:%M UTC")
    if findings:
        note.findings = ((note.findings + "\n\n") if note.findings else "") + f"### Added {stamp}\n{findings.strip()}"
    if conclusions:
        note.conclusions = ((note.conclusions + "\n\n") if note.conclusions else "") + f"({stamp}) {conclusions.strip()}"
    if summary and not note.summary:
        note.summary = summary
    elif summary and summary.strip() != (note.summary or "").strip():
        note.findings = ((note.findings + "\n\n") if note.findings else "") + f"### Updated summary {stamp}\n{summary.strip()}"
    note.sources = _merge_sources(note.sources, sources)
    if related_topics:
        note.related_topics = sorted(set(note.related_topics or []) | {t.strip() for t in related_topics if t.strip()})
    if follow_ups:
        note.follow_ups = list(dict.fromkeys([*(note.follow_ups or []), *follow_ups]))
    note.updated_at = utcnow()
    db.commit()
    db.refresh(note)
    return note


def edit_note(db: Session, note: AgentNote, patch: dict, by: str = "user") -> AgentNote:
    """The user's edit: any field may change, and the old version is kept."""
    db.add(AgentNoteRevision(note_id=note.id, by=by, snapshot=_snapshot(note)))
    for k, v in patch.items():
        if k in NOTE_FIELDS:
            setattr(note, k, v)
    note.updated_at = utcnow()
    db.commit()
    db.refresh(note)
    return note


def link_notes(db: Session, a: AgentNote, b: AgentNote) -> None:
    a.linked_note_ids = sorted(set(a.linked_note_ids or []) | {b.id})
    b.linked_note_ids = sorted(set(b.linked_note_ids or []) | {a.id})
    db.commit()


def search_notes(db: Session, query: str = "", limit: int = 20, category: str | None = None,
                 topic: str | None = None, project: str | None = None) -> list[AgentNote]:
    stmt = select(AgentNote)
    if category:
        stmt = stmt.where(AgentNote.category == category)
    if topic:
        stmt = stmt.where(AgentNote.topic.ilike(f"%{topic}%"))
    if project:
        stmt = stmt.where(AgentNote.project == project)
    for w in _words(query)[:6]:
        like = f"%{w}%"
        stmt = stmt.where(or_(AgentNote.title.ilike(like), AgentNote.topic.ilike(like), AgentNote.summary.ilike(like),
                              AgentNote.findings.ilike(like), AgentNote.conclusions.ilike(like)))
    return list(db.scalars(stmt.order_by(AgentNote.updated_at.desc()).limit(limit)))


def _words(q: str) -> list[str]:
    return [w for w in re.findall(r"[\w'-]{3,}", (q or "").lower())
            if w not in {"the", "and", "for", "with", "about", "from", "that", "this", "what"}]


# ---------------------------------------------------------------- reports

def build_report(db: Session, task: AgentTask, *, findings: str | None, outcome: str | None,
                 next_steps: list[str] | None) -> AgentReport:
    """Actions, sources and errors come from the recorded steps (facts); findings/outcome are the agent's words."""
    steps = task.steps
    actions = [{"at": s.started_at.isoformat(), "tool": s.tool, "purpose": s.purpose, "status": s.status,
                "summary": (s.output or s.error or "")[:200]} for s in steps if s.tool not in ("finish", "update_plan")]
    sources = [{"title": s.title, "url": s.url, "kind": s.kind, "accessed": s.accessed_at.isoformat()}
               for s in db.scalars(select(AgentSource).where(AgentSource.task_id == task.id).order_by(AgentSource.id))]
    errors = [f"{s.tool}: {s.error}" for s in steps if s.status in ("error", "denied", "rejected", "limit") and s.error]
    r = AgentReport(task_id=task.id, kind="task", title=f"Report: {task.title}"[:200], objective=task.objective,
                    plan=task.plan, actions=actions, sources=sources, findings=findings, outcome=outcome,
                    errors=errors or None, next_steps=next_steps or None, project=task.project)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r
