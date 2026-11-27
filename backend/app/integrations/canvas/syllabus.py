"""Syllabus text → sections and structured facts.

Deterministic, no AI: it only copies what the syllabus says. Each topic gets verbatim excerpts (or found=False),
so the assistant answers from the source text and says "not found" instead of guessing. The grading
distribution is parsed from lines like "Exams 40%" / "40% - Exams"; dates are kept as written (no year guessing).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TOPICS: dict[str, tuple[str, ...]] = {
    "grading": ("grading", "grade distribution", "grade breakdown", "evaluation", "assessment", "weight",
                "course grade", "final grade", "grading scale", "grading policy"),
    "exams": ("exam", "midterm", "mid-term", "final", "test"),
    "quizzes": ("quiz",),
    # ("participation" alone is left out: it's usually a grading component, not an attendance rule)
    "attendance": ("attendance", "absence", "absent", "missed class", "miss a class", "miss class", "tardy"),
    "late_policy": ("late", "extension", "make-up", "makeup", "make up", "missed deadline", "penalty"),
    "objectives": ("objective", "learning outcome", "outcomes", "course goals", "you will be able"),
    "textbooks": ("textbook", "required text", "required reading", "course materials", "required materials", "book",
                  "isbn", "edition"),
    "important_dates": ("schedule", "important dates", "calendar", "week ", "deadline", "due date"),
    "projects": ("project", "term paper", "research paper", "presentation", "group work", "capstone"),
    "contact": ("office hours", "contact", "email", "e-mail", "instructor", "professor", "teaching assistant",
                "phone", "office:"),
}
TOPIC_LABELS = {
    "grading": "Grading distribution", "exams": "Exams", "quizzes": "Quiz policy", "attendance": "Attendance",
    "late_policy": "Late submission policy", "objectives": "Course objectives", "textbooks": "Required textbooks",
    "important_dates": "Important dates", "projects": "Project requirements", "contact": "Instructor contact",
}

_MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
DATE = re.compile(rf"\b(?:{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{4}})?|\d{{1,2}}\s+{_MONTHS}(?:\s+\d{{4}})?|"
                  r"\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{4}-\d{2}-\d{2})\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PCT_AFTER = re.compile(r"^[-*•\s]*(?P<label>[A-Za-z][A-Za-z0-9&/(),' .\-]{1,70}?)\s*[:=|.\-–—]*\s*"
                        r"(?P<pct>\d{1,3}(?:\.\d+)?)\s*%")
_PCT_BEFORE = re.compile(r"^[-*•\s]*(?P<pct>\d{1,3}(?:\.\d+)?)\s*%\s*[:|.\-–—]*\s*(?P<label>[A-Za-z][A-Za-z0-9&/(),' .\-]{1,70})")
_EXCERPT = 600     # characters per excerpt
_PER_TOPIC = 4     # excerpts per topic


@dataclass
class Section:
    heading: str
    body: str

    @property
    def text(self) -> str:
        return f"{self.heading}\n{self.body}".strip()


def _is_heading(line: str) -> str | None:
    if line.startswith("## "):
        return line[3:].strip()
    s = line.strip()
    if 2 < len(s) <= 70 and s.endswith(":") and not s.startswith("-"):
        return s[:-1]
    letters = [c for c in s if c.isalpha()]
    if 3 < len(s) <= 60 and letters and all(c.isupper() for c in letters) and len(letters) >= 4:
        return s
    return None


def sections(text: str) -> list[Section]:
    out: list[Section] = []
    heading, body = "Introduction", []
    for line in (text or "").splitlines():
        h = _is_heading(line)
        if h:
            if body or heading != "Introduction":
                out.append(Section(heading, "\n".join(body).strip()))
            heading, body = h, []
        else:
            body.append(line)
    out.append(Section(heading, "\n".join(body).strip()))
    return [s for s in out if s.body or s.heading != "Introduction"]


def _has(text: str, words: tuple[str, ...]) -> bool:
    t = text.lower()
    return any(w in t for w in words)


def _clip(s: str) -> str:
    s = s.strip()
    return s if len(s) <= _EXCERPT else s[:_EXCERPT].rsplit(" ", 1)[0] + " …"


def grading_distribution(text: str) -> list[dict]:
    """[{"component": "Exams", "percent": 40.0, "line": "<as written>"}] from lines that state a percentage."""
    rows, seen = [], set()
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.split("|")] if "|" in line else [line]
        candidate = " ".join(cells) if len(cells) == 2 else line
        for rx in (_PCT_AFTER, _PCT_BEFORE):
            m = rx.match(candidate.strip())
            if m:
                label = m.group("label").strip(" .:-–—|")
                pct = float(m.group("pct"))
                if 0 < pct <= 100 and len(label) >= 3 and label.lower() not in seen \
                        and not re.match(r"^(total|a|b|c|d|f)$", label.lower()):
                    seen.add(label.lower())
                    rows.append({"component": label, "percent": pct, "line": _clip(line)})
                break
    return rows


def extract(text: str) -> dict:
    """Structured facts with verbatim excerpts. Missing topics are marked found=False (never filled in)."""
    secs = sections(text)
    result: dict = {}
    for topic, words in TOPICS.items():
        strong = [s for s in secs if _has(s.heading, words)]
        excerpts = [_clip(s.text) for s in strong][:_PER_TOPIC]
        if len(excerpts) < _PER_TOPIC:  # also look for sentences/lines that mention the topic
            for s in secs:
                for para in re.split(r"\n\s*\n|\n(?=- )", s.body):
                    if _has(para, words) and _clip(para) not in excerpts and not any(_clip(para) in e for e in excerpts):
                        excerpts.append(_clip(para))
                    if len(excerpts) >= _PER_TOPIC:
                        break
                if len(excerpts) >= _PER_TOPIC:
                    break
        result[topic] = {"label": TOPIC_LABELS[topic], "found": bool(excerpts), "excerpts": excerpts}

    grading_text = "\n".join(s.text for s in secs if _has(s.heading, TOPICS["grading"])) or text
    dist = grading_distribution(grading_text)
    total = round(sum(r["percent"] for r in dist), 1)
    result["grading"]["distribution"] = dist
    if dist:
        result["grading"]["distribution_total_percent"] = total
        if abs(total - 100) > 0.5:
            result["grading"]["distribution_note"] = (f"The percentages found add up to {total}%, not 100%: "
                                                      "some lines may be sub-items or the table may be incomplete.")
    exam_lines = []
    for line in (text or "").splitlines():
        if _has(line, ("exam", "midterm", "mid-term", "final", "test", "quiz")) and DATE.search(line):
            exam_lines.append({"line": _clip(line), "dates_as_written": DATE.findall(line)})
    result["exams"]["dated_mentions"] = exam_lines[:12]
    result["contact"]["emails"] = sorted(set(EMAIL.findall(text or "")))[:5]
    result["section_headings"] = [s.heading for s in secs][:40]
    return result


def find(text: str, query: str, limit: int = 5) -> list[str]:
    """Free-text lookup inside one syllabus: paragraphs containing the query's words, best first, verbatim."""
    words = [w for w in re.findall(r"[a-z0-9]{3,}", query.lower())
             if w not in {"the", "and", "what", "when", "how", "for", "does", "is", "are", "my", "about", "with"}]
    if not words:
        return []
    scored = []
    for s in sections(text):
        for para in re.split(r"\n\s*\n|\n(?=- )", s.text):
            p = para.lower()
            score = sum(1 for w in words if w[:5] in p) + (1 if any(w[:5] in s.heading.lower() for w in words) else 0)
            if score:
                scored.append((score, _clip(para)))
    scored.sort(key=lambda x: -x[0])
    out = []
    for _, p in scored:
        if p not in out:
            out.append(p)
        if len(out) >= limit:
            break
    return out
