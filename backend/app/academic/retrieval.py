"""Retrieval for study questions: BM25 keyword ranking + embeddings (when available), merged, with citations.

Sources: indexed documents (uploads, Canvas syllabuses, lecture transcripts) and your proto_1 notes. Results carry
the document title and page/slide/section (or timestamp for lectures) so answers can cite them. Only passages from
the asked course are searched when a course is given.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AcademicDocument, DocumentChunk, Note

_STOP = set("a an the and or of to in on for with is are was were be by as at from that this it its into than then "
            "what which who how why when where do does did can could should would will my your their our me i you "
            "about explain give tell show find".split())


SEM_FLOOR = 0.5
MIN_SCORE = 0.04


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 1]


@dataclass
class Hit:
    kind: str          # chunk | note
    ref_id: int
    title: str
    text: str
    page: int | None
    section: str | None
    start_s: float | None
    score: float
    document_id: int | None = None

    def citation(self) -> str:
        where = (f", {int(self.start_s // 60)}:{int(self.start_s % 60):02d}" if self.start_s is not None else
                 f", p. {self.page}" if self.page else "")
        sec = f" — {self.section}" if self.section and self.section not in self.title else ""
        return f"{self.title}{where}{sec}"


def _candidates(db: Session, course_id: int | None, document_ids: list[int] | None, category: str | None):
    q = (select(DocumentChunk, AcademicDocument).join(AcademicDocument)
         .where(AcademicDocument.status == "indexed"))
    if course_id:
        q = q.where(AcademicDocument.course_id == course_id)
    if document_ids:
        q = q.where(AcademicDocument.id.in_(document_ids))
    if category:
        q = q.where(AcademicDocument.category == category)
    items = [Hit("chunk", c.id, d.title, c.text, c.page, c.section, c.start_s, 0.0, d.id)
             for c, d in db.execute(q)]
    embeds = {c.id: (c.embedding, c.embed_model) for c, _ in db.execute(q)} if items else {}
    if not document_ids and category in (None, "notes"):
        nq = select(Note)
        if course_id:
            nq = nq.where(Note.course_id == course_id)
        for n in db.scalars(nq):
            items.append(Hit("note", n.id, f"Note: {n.title}", n.content[:3000], None, n.lecture, None, 0.0))
    return items, embeds


def bm25(query: str, docs: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    q = tokens(query)
    toks = [tokens(d) for d in docs]
    n = len(toks) or 1
    avg = sum(len(t) for t in toks) / n or 1
    df = Counter(w for t in toks for w in set(t))
    scores = []
    for t in toks:
        tf = Counter(t)
        s = 0.0
        for w in q:
            if w not in tf:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(t) / avg))
        scores.append(s)
    return scores


async def search(db: Session, query: str, *, course_id: int | None = None, document_ids: list[int] | None = None,
                 category: str | None = None, k: int = 6, model: str | None = None) -> list[Hit]:
    from app.academic import llm
    from app.academic import settings as acad
    items, embeds = _candidates(db, course_id, document_ids, category)
    if not items:
        return []
    kw = bm25(query, [f"{h.title} {h.section or ''} {h.text}" for h in items])
    top_kw = max(kw) or 1
    model = model or acad.get(db).embed_model
    sem = [0.0] * len(items)
    if any(e for e, m in embeds.values() if m == model):
        qv = await llm.embed([f"search_query: {query}"], model)
        if qv:
            for i, h in enumerate(items):
                e = embeds.get(h.ref_id) if h.kind == "chunk" else None
                if e and e[0] and e[1] == model:
                    # Unrelated text still scores ~0.4–0.5 with nomic-embed-text; only similarity above SEM_FLOOR
                    # counts (measured: relevant passages 0.55–0.85).
                    sem[i] = max(0.0, (llm.cosine(qv[0], e[0]) - SEM_FLOOR) / (1 - SEM_FLOOR))
    use_sem = any(sem)
    for i, h in enumerate(items):
        h.score = (0.45 * kw[i] / top_kw + 0.55 * sem[i]) if use_sem else kw[i] / top_kw
    ranked = sorted((h for h in items if h.score > MIN_SCORE), key=lambda h: -h.score)
    out, seen = [], set()
    for h in ranked:
        key = (h.document_id, h.page, h.text[:80])
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
        if len(out) >= k:
            break
    return out
