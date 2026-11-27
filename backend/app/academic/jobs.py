"""Background jobs for long work (indexing documents, embeddings, transcription), one at a time so the Mac and
the chat stay responsive. Progress is stored; jobs interrupted by a quit are resumed at the next start (each job
type continues from where it stopped where possible). Failed jobs are retried up to 3 times."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AcademicDocument, AcademicJob
from app.db.session import SessionLocal

log = logging.getLogger(__name__)
HANDLERS: dict = {}  # kind -> async fn(app_state, job_id, ref_id)
MAX_ATTEMPTS = 3


def handler(kind: str):
    def deco(fn):
        HANDLERS[kind] = fn
        return fn
    return deco


def enqueue(db: Session, kind: str, ref_id: int) -> AcademicJob:
    existing = db.scalar(select(AcademicJob).where(AcademicJob.kind == kind, AcademicJob.ref_id == ref_id,
                                                   AcademicJob.status.in_(("queued", "running"))))
    if existing:
        return existing
    job = AcademicJob(kind=kind, ref_id=ref_id)
    db.add(job)
    db.commit()
    return job


def progress(job_id: int, value: float, message: str | None = None) -> None:
    with SessionLocal() as db:
        j = db.get(AcademicJob, job_id)
        if j:
            j.progress, j.message = round(min(max(value, 0), 1), 3), (message or j.message)
            db.commit()


def resume_interrupted() -> int:
    with SessionLocal() as db:
        rows = list(db.scalars(select(AcademicJob).where(AcademicJob.status == "running")))
        for j in rows:
            j.status = "queued"
        db.commit()
        return len(rows)


async def run_next(app_state) -> bool:
    """Run the oldest queued job. Returns True if one ran."""
    with SessionLocal() as db:
        j = db.scalar(select(AcademicJob).where(AcademicJob.status == "queued").order_by(AcademicJob.id).limit(1))
        if j is None:
            return False
        j.status, j.attempts = "running", j.attempts + 1
        db.commit()
        jid, kind, ref, attempts = j.id, j.kind, j.ref_id, j.attempts
    fn = HANDLERS.get(kind)
    try:
        if fn is None:
            raise RuntimeError(f"unknown job kind {kind}")
        message = await fn(app_state, jid, ref)
        status = "done"
    except Exception as e:
        log.warning("Job %s %s failed: %s", kind, ref, type(e).__name__)
        message = str(e)[:500] or type(e).__name__
        status = "queued" if attempts < MAX_ATTEMPTS and not getattr(e, "final", False) else "failed"
    with SessionLocal() as db:
        j = db.get(AcademicJob, jid)
        j.status, j.message = status, message
        if status == "done":
            j.progress = 1
        db.commit()
    return True


async def run_all(app_state, limit: int = 50) -> int:
    """Tests and 'process now': run queued jobs until none are left."""
    n = 0
    while n < limit and await run_next(app_state):
        n += 1
    return n


# ---------- document jobs ----------

class FinalError(Exception):
    final = True


@handler("index_document")
async def _index(app_state, job_id: int, doc_id: int) -> str:
    from app.academic import documents

    def work():
        with SessionLocal() as db:
            doc = db.get(AcademicDocument, doc_id)
            if doc is None:
                return "document deleted"
            try:
                n = documents.index(db, doc)
            except documents.DocumentError as e:
                doc.status, doc.error = "failed", str(e)[:500]
                db.commit()
                raise FinalError(str(e))
            enqueue(db, "embed_document", doc_id)
            return f"{n} chunks"
    return await asyncio.to_thread(work)


@handler("embed_document")
async def _embed(app_state, job_id: int, doc_id: int) -> str:
    from app.academic import llm
    from app.academic import settings as acad
    with SessionLocal() as db:
        model = acad.get(db).embed_model
        doc = db.get(AcademicDocument, doc_id)
        if doc is None:
            return "document deleted"
        todo = [(c.id, c.text) for c in doc.chunks if c.embedding is None or c.embed_model != model]
    done = 0
    for i in range(0, len(todo), 16):
        batch = todo[i:i + 16]
        vecs = await llm.embed([f"search_document: {t[:2000]}" for _, t in batch], model)
        if vecs is None:
            return "embedding model unavailable; keyword search is used"  # not an error: retrieval still works
        with SessionLocal() as db:
            from app.db.models import DocumentChunk
            for (cid, _), v in zip(batch, vecs):
                c = db.get(DocumentChunk, cid)
                if c:
                    c.embedding, c.embed_model = v, model
            db.commit()
        done += len(batch)
        progress(job_id, done / len(todo), f"{done}/{len(todo)} passages")
    return f"{done} passages embedded"
