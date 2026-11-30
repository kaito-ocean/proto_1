"""Structured long-term memory (the existing `memories` table, now with categories, importance and use counts).

- Saving is selective: the agent saves only through its `remember` tool (lasting facts, decisions, findings),
  never every message. Near-duplicates update the existing memory instead of adding another.
- Retrieval scores memories by word overlap with the current objective, importance and recent use.
"""

from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Memory, utcnow

CATEGORIES = {
    "preference": "Preferences",
    "objective": "Long-term objectives",
    "project": "Projects",
    "research": "Research",
    "knowledge": "Knowledge",
    "decision": "Decisions",
    "agent_task": "Previous agent tasks",
    "observation": "Observations",
}
# Older categories from the chat assistant, mapped once into the new ones.
LEGACY = {"goal": "objective", "school": "knowledge", "general": "knowledge"}
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "with", "user", "user's", "that",
         "this", "my", "i", "at", "be", "it", "as", "by", "about", "their", "they", "them", "from"}


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\w']+", (text or "").lower()) if w not in _STOP and len(w) > 1}


def similarity(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def migrate(db: Session) -> int:
    n = 0
    for m in db.scalars(select(Memory).where(Memory.category.in_(LEGACY))):
        m.category = LEGACY[m.category]
        n += 1
    if n:
        db.commit()
    return n


def remember(db: Session, content: str, category: str = "knowledge", importance: int = 3,
             source: str | None = None) -> tuple[Memory, str]:
    """(memory, "saved" | "updated" | "duplicate")."""
    content = " ".join(content.split())[:500]
    if len(content) < 5:
        raise ValueError("A memory needs a full sentence")
    category = LEGACY.get(category, category)
    if category not in CATEGORIES:
        category = "knowledge"
    importance = max(1, min(5, int(importance or 3)))
    best, score = None, 0.0
    for m in db.scalars(select(Memory)):
        s = similarity(content, m.content)
        if s > score:
            best, score = m, s
    if best is not None and score >= 0.85:
        best.importance = max(best.importance or 3, importance)
        best.updated_at = utcnow()
        db.commit()
        return best, "duplicate"
    if best is not None and score >= 0.6 and best.category == category:
        best.content = content  # newer wording of the same fact
        best.importance = max(best.importance or 3, importance)
        best.source = source or best.source
        best.updated_at = utcnow()
        db.commit()
        return best, "updated"
    m = Memory(content=content, category=category, importance=importance, source=source, use_count=0)
    db.add(m)
    db.commit()
    db.refresh(m)
    return m, "saved"


def recall(db: Session, query: str, k: int = 6, categories: set[str] | None = None,
           mark_used: bool = True) -> list[Memory]:
    q = words(query)
    now = utcnow()
    scored = []
    for m in db.scalars(select(Memory)):
        if categories and m.category not in categories:
            continue
        overlap = len(q & words(m.content))
        imp = (m.importance or 3) / 5
        if overlap == 0 and (m.importance or 3) < 5 and m.category != "preference":
            continue
        recent = 0.2 if m.last_used_at and now - m.last_used_at < timedelta(days=14) else 0.0
        scored.append((overlap + imp + recent, m))
    scored.sort(key=lambda x: x[0], reverse=True)
    out = [m for _, m in scored[:k]]
    if mark_used and out:
        for m in out:
            m.use_count = (m.use_count or 0) + 1
            m.last_used_at = now
        db.commit()
    return out
