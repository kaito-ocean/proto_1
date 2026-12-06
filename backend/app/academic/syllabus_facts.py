"""Syllabus Intelligence: structured facts from every syllabus, with sources, confidence and verification.

- Pattern extraction (deterministic) runs after each Canvas sync and when a syllabus document is uploaded:
  grading distribution, dated exam/quiz mentions, policies (late work, attendance, integrity…), textbooks,
  instructor contact, office hours. Each fact keeps the original words (`excerpt`) and where they were found.
- AI extraction (on request) fills in what patterns missed. Every AI fact must quote the syllabus; a quote that
  can't be found in the text is dropped, so the model can't invent facts. AI facts start as "medium"/"low".
- Nothing extracted is treated as verified until you confirm or correct it. Re-extraction never touches facts you
  verified or wrote yourself.
- Dates in a syllabus ("Oct 15") get a year from the course's term; a syllabus date that differs from Canvas is
  reported as a conflict with both sources. proto_1 never picks one for you.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (Assignment, CanvasCalendarEvent, CanvasCourse, CanvasSyllabus, Course, GradeCategory,
                           Setting, SyllabusFact, utcnow)
from app.integrations.canvas import syllabus as syl

CATEGORIES = {
    "grading": "Grading distribution", "exam_date": "Exam and quiz dates", "late_policy": "Late submission policy",
    "attendance": "Attendance policy", "integrity": "Academic integrity", "textbooks": "Required textbooks",
    "contact": "Instructor contact", "office_hours": "Office hours", "objectives": "Course objectives",
    "quizzes": "Quiz policy", "projects": "Projects and presentations", "important_dates": "Important dates",
    "assignment_policy": "Assignment policies", "description": "Course description",
}
_INTEGRITY = ("academic integrity", "plagiarism", "honor code", "academic honesty", "cheating", "academic misconduct")
_OFFICE = re.compile(r"office hours?\s*[:\-–]?\s*(.{3,120})", re.I)
_MONTHS = {m: i for i, ms in enumerate([("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
                                        ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
                                        ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
                                        ("dec", "december")], 1) for m in ms}
_EXAM_LABEL = re.compile(r"\b(midterm(?: exam)?(?: \d)?|final exam|final|exam \d|quiz \d+|quiz|test \d|exam)\b", re.I)
STATE_KEY = "syllabus_fact_hashes"


# ---------- dates ----------

def parse_date(text: str, term_start: date | None, term_end: date | None, today: date) -> tuple[date | None, str]:
    """A date as written ("Oct 15", "15 October", "10/15", "2026-10-15") → (date, confidence)."""
    t = text.strip().lower().replace(",", " ")
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])), "high"
        except ValueError:
            return None, "low"
    month = day = year = None
    m = re.search(r"([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?", t)
    if m and m[1] in _MONTHS:
        month, day, year = _MONTHS[m[1]], int(m[2]), int(m[3]) if m[3] else None
    else:
        m = re.search(r"(\d{1,2})\s+([a-z]{3,9})\.?(?:\s+(\d{4}))?", t)
        if m and m[2] in _MONTHS:
            month, day, year = _MONTHS[m[2]], int(m[1]), int(m[3]) if m[3] else None
        else:
            m = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", t)
            if m:
                month, day = int(m[1]), int(m[2])
                year = int(m[3]) + (2000 if m[3] and len(m[3]) == 2 else 0) if m[3] else None
    if not month or not day:
        return None, "low"
    if year:
        try:
            return date(year, month, day), "high"
        except ValueError:
            return None, "low"
    # no year written: choose the one that falls inside the course's term (or nearest to today)
    best, conf = None, "low"
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if term_start and term_end and term_start - timedelta(days=21) <= d <= term_end + timedelta(days=21):
            return d, "medium"
        if best is None or abs((d - today).days) < abs((best - today).days):
            best = d
    return best, conf


def _term(db: Session, course: Course) -> tuple[date | None, date | None]:
    cc = db.get(CanvasCourse, course.canvas_course_id) if course.canvas_course_id else None
    if cc and cc.start_at and cc.end_at:
        return cc.start_at.date(), cc.end_at.date()
    return None, None


# ---------- extraction ----------

def _fact(course: Course, category: str, value: str, source: str, *, label=None, number=None, d: date | None = None,
          section=None, excerpt=None, confidence="medium", method="pattern") -> SyllabusFact:
    return SyllabusFact(course_id=course.id, category=category, label=(label or None) and label[:200],
                        value=value[:4000], number=number, date=d.isoformat() if d else None, source=source[:300],
                        section=(section or None) and section[:300], excerpt=(excerpt or value)[:4000],
                        confidence=confidence, method=method)


def _section_of(text: str, snippet: str) -> str | None:
    """The heading above a snippet, so you can find it in the original."""
    idx = text.find(snippet[:60])
    if idx < 0:
        return None
    heading = None
    for s in syl.sections(text[:idx + 1]):
        heading = s.heading
    return heading


def pattern_facts(db: Session, course: Course, text: str, source: str, today: date | None = None) -> list[SyllabusFact]:
    today = today or utcnow().date()
    start, end = _term(db, course)
    ex = syl.extract(text)
    out: list[SyllabusFact] = []
    g = ex.get("grading") or {}
    dist = g.get("distribution") or []
    total = sum(r["percent"] for r in dist)
    for r in dist:
        out.append(_fact(course, "grading", f"{r['component']}: {r['percent']:g}%", source, label=r["component"],
                         number=r["percent"], section=_section_of(text, r["line"]), excerpt=r["line"],
                         confidence="high" if abs(total - 100) <= 0.5 else "medium"))
    seen_dates = set()
    for m in (ex.get("exams") or {}).get("dated_mentions") or []:
        line = m["line"]
        for label_m in _EXAM_LABEL.finditer(line):
            label = label_m.group(1).strip().title()
            tail = line[label_m.end():]
            dm = syl.DATE.search(tail) or syl.DATE.search(line)
            if not dm:
                continue
            d, conf = parse_date(dm.group(0), start, end, today)
            key = (label.lower(), d)
            if key in seen_dates:
                continue
            seen_dates.add(key)
            out.append(_fact(course, "exam_date", f"{label}: {dm.group(0)}" + (f" ({d:%a %b %-d, %Y})" if d else ""),
                             source, label=label, d=d, section=_section_of(text, line), excerpt=line,
                             confidence=conf if d else "low"))
    for topic in ("late_policy", "attendance", "textbooks", "contact", "objectives", "quizzes", "projects",
                  "important_dates"):
        t = ex.get(topic) or {}
        if t.get("found") and t.get("excerpts"):
            first = t["excerpts"][0]
            out.append(_fact(course, topic, first, source, section=_section_of(text, first),
                             confidence="medium"))
    for para in re.split(r"\n\s*\n", text):
        low = para.lower()
        if any(w in low for w in _INTEGRITY):
            snippet = para.strip()[:600]
            out.append(_fact(course, "integrity", snippet, source, section=_section_of(text, snippet)))
            break
    m = _OFFICE.search(text)
    if m:
        out.append(_fact(course, "office_hours", m.group(0).strip(), source, excerpt=m.group(0).strip(),
                         section=_section_of(text, m.group(0))))
    for email in (ex.get("contact") or {}).get("emails") or []:
        out.append(_fact(course, "contact", f"Email: {email}", source, label="email", confidence="high"))
    return out


def store(db: Session, course: Course, facts: list[SyllabusFact], source: str, method: str) -> dict:
    """Replace earlier unverified facts of this course+source+method; keep verified and manual ones."""
    old = list(db.scalars(select(SyllabusFact).where(
        SyllabusFact.course_id == course.id, SyllabusFact.source == source[:300], SyllabusFact.method == method,
        SyllabusFact.superseded.is_(False))))
    keep = {(f.category, (f.label or "").lower()) for f in old if f.verified}
    for f in old:
        if not f.verified:
            db.delete(f)
    added = 0
    for f in facts:
        if (f.category, (f.label or "").lower()) in keep:
            continue
        db.add(f)
        added += 1
    db.flush()
    seed_grade_categories(db, course)
    db.commit()
    return {"facts": added, "kept_verified": len(keep)}


def seed_grade_categories(db: Session, course: Course) -> None:
    """Syllabus grading weights → grade categories (unconfirmed), unless you already set categories yourself."""
    existing = list(db.scalars(select(GradeCategory).where(GradeCategory.course_id == course.id)))
    if any(c.source == "manual" or c.confirmed for c in existing):
        return
    grading = [f for f in db.scalars(select(SyllabusFact).where(
        SyllabusFact.course_id == course.id, SyllabusFact.category == "grading", SyllabusFact.superseded.is_(False)))
        if f.number]
    if not grading:
        return
    for c in existing:
        db.delete(c)
    db.flush()
    for f in grading:
        words = [w for w in re.findall(r"[a-z]+", (f.label or "").lower()) if len(w) > 2]
        db.add(GradeCategory(course_id=course.id, name=(f.label or "Category")[:120], weight=f.number,
                             source="syllabus", confirmed=f.verified, match=words or None))


def refresh_from_canvas(db: Session) -> dict:
    """After a Canvas sync: re-extract facts for School courses whose Canvas syllabus text changed."""
    row = db.get(Setting, STATE_KEY)
    hashes = dict(row.value) if row and isinstance(row.value, dict) else {}
    done = 0
    for course in db.scalars(select(Course).where(Course.canvas_course_id.is_not(None))):
        s = db.get(CanvasSyllabus, course.canvas_course_id)
        if not s or not s.text:
            continue
        h = hashlib.sha256(s.text.encode()).hexdigest()
        if hashes.get(str(course.id)) == h:
            continue
        source = f"Canvas syllabus ({s.file_name})" if s.source == "file" and s.file_name else "Canvas syllabus page"
        store(db, course, pattern_facts(db, course, s.text, source), source, "pattern")
        hashes[str(course.id)] = h
        done += 1
    if row:
        row.value = hashes
    else:
        db.add(Setting(key=STATE_KEY, value=hashes))
    db.commit()
    return {"courses_updated": done}


# ---------- AI extraction (quotes must exist in the source) ----------

AI_PROMPT = ("You extract facts from a university course syllabus. For each category present, return the fact and an "
             "EXACT quote (copied word for word, 5-40 words) from the syllabus that states it. Categories: "
             + ", ".join(CATEGORIES) + ". For grading give one item per component with its percent. For exam_date "
             "give label (e.g. Midterm, Final) and the date as written. Omit categories that are not in the text. "
             'JSON: [{"category": "...", "label": "... or null", "value": "...", "percent": number or null, '
             '"date_text": "... or null", "quote": "..."}]')


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", s.lower()).strip()


def quote_found(quote: str, text: str) -> bool:
    q = _norm(quote)
    return len(q) >= 12 and q in _norm(text)


async def ai_facts(db: Session, course: Course, text: str, source: str) -> dict:
    from app.academic import llm

    def validate(obj):
        if not isinstance(obj, list):
            raise ValueError("expected a list")
        return [x for x in obj if isinstance(x, dict) and x.get("category") in CATEGORIES and x.get("quote")]
    items = await llm.generate_json(AI_PROMPT, f"Course: {course.name}\n\nSYLLABUS:\n{text[:14000]}",
                                    validate=validate, max_tokens=2500)
    start, end = _term(db, course)
    facts, dropped = [], 0
    for x in items:
        quote = str(x["quote"])
        if not quote_found(quote, text):
            dropped += 1
            continue
        d, conf = (parse_date(str(x["date_text"]), start, end, utcnow().date()) if x.get("date_text")
                   else (None, "medium"))
        number = x.get("percent") if isinstance(x.get("percent"), (int, float)) else None
        facts.append(_fact(course, x["category"], str(x.get("value") or quote), source, label=x.get("label"),
                           number=number, d=d, excerpt=quote, section=_section_of(text, quote),
                           confidence="medium" if conf != "low" else "low", method="ai"))
    stats = store(db, course, facts, source, "ai")
    return {**stats, "dropped_unquoted": dropped}


# ---------- reading, correcting, comparing ----------

def fact_out(f: SyllabusFact, course_name: str | None = None) -> dict:
    out = {"fact_id": f.id, "course": course_name, "category": f.category, "label": f.label, "value": f.value,
           "date": f.date, "percent": f.number if f.category == "grading" else None, "source": f.source,
           "section": f.section, "quote": f.excerpt if f.excerpt != f.value else None,
           "confidence": f.confidence, "method": f.method, "verified": f.verified}
    return {k: v for k, v in out.items() if v is not None}


def facts_for(db: Session, course_id: int | None = None, category: str | None = None) -> list[tuple[SyllabusFact, str]]:
    q = (select(SyllabusFact, Course.name).join(Course).where(SyllabusFact.superseded.is_(False),
                                                              Course.archived.is_(False))
         .order_by(Course.name, SyllabusFact.category, SyllabusFact.id))
    if course_id:
        q = q.where(SyllabusFact.course_id == course_id)
    if category:
        q = q.where(SyllabusFact.category == category)
    return list(db.execute(q))


def correct(db: Session, fact_id: int, *, value: str | None = None, percent: float | None = None,
            date_iso: str | None = None, verify_only: bool = False) -> SyllabusFact:
    f = db.get(SyllabusFact, fact_id)
    if f is None:
        raise LookupError(f"No syllabus fact {fact_id}")
    if not verify_only:
        if value is not None:
            f.value = value[:4000]
        if percent is not None:
            f.number = percent
        if date_iso is not None:
            f.date = date.fromisoformat(date_iso).isoformat()
        f.method = "manual"
    f.verified, f.confidence = True, "high"
    db.flush()
    if f.category == "grading":
        course = db.get(Course, f.course_id)
        for c in db.scalars(select(GradeCategory).where(GradeCategory.course_id == course.id,
                                                        GradeCategory.source == "syllabus")):
            if (c.name or "").lower() == (f.label or "").lower():
                c.weight, c.confirmed = f.number or c.weight, True
    db.commit()
    return f


def compare(db: Session, category: str, keyword: str | None = None) -> dict:
    """One category across all courses, e.g. every late policy, or 'homework' weight in each course."""
    rows = facts_for(db, category=category)
    if keyword:
        k = keyword.lower()
        rows = [(f, n) for f, n in rows if k in (f.label or "").lower() or k in f.value.lower()]
    by_course: dict[str, list] = {}
    for f, name in rows:
        by_course.setdefault(name, []).append(fact_out(f))
    out = {"category": CATEGORIES.get(category, category), "by_course": by_course,
           "courses_without": [c.name for c in db.scalars(select(Course).where(Course.archived.is_(False)))
                               if c.name not in by_course]}
    if category == "grading" and keyword:
        out["percent_by_course"] = {n: sum(x.get("percent") or 0 for x in v) for n, v in by_course.items()}
    return out


def conflicts(db: Session) -> list[dict]:
    """Syllabus exam dates that differ from Canvas (assignments/calendar). Both are shown; nothing is chosen."""
    out = []
    for f, name in facts_for(db, category="exam_date"):
        if not f.date or not f.label:
            continue
        label = f.label.lower()
        key = "final" if "final" in label else "midterm" if "midterm" in label else label
        course = db.get(Course, f.course_id)
        canvas_dates = []
        for a in course.assignments:
            if a.due_at and key in a.title.lower():
                canvas_dates.append((a.title, a.due_at.date().isoformat(), "Canvas assignment" if a.canvas_assignment_id
                                     else "School page"))
        if course.canvas_course_id:
            for e in db.scalars(select(CanvasCalendarEvent).where(
                    CanvasCalendarEvent.course_id == course.canvas_course_id, CanvasCalendarEvent.removed.is_(False))):
                if e.start_at and key in (e.title or "").lower():
                    canvas_dates.append((e.title, e.start_at.date().isoformat(), "Canvas calendar"))
        mismatches = [c for c in canvas_dates if c[1] != f.date]
        if canvas_dates and len(mismatches) == len(canvas_dates):
            out.append({"course": name, "item": f.label, "syllabus_says": f.date, "syllabus_source": f.source,
                        "syllabus_words": f.excerpt,
                        "elsewhere": [{"title": t, "date": d, "source": s} for t, d, s in mismatches],
                        "note": "These disagree. Check with your instructor or Canvas announcements; proto_1 doesn't "
                                "pick one. Correct the syllabus fact if it's outdated."})
    return out


def _register() -> None:
    from app.academic import manager
    if refresh_from_canvas not in manager.AFTER_SYNC:
        manager.AFTER_SYNC.append(refresh_from_canvas)


_register()
