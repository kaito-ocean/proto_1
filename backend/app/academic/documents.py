"""Academic Document Manager: store, extract, chunk and index study materials.

Supported: PDF (text layer; scanned pages via OCR), DOCX, PPTX (slides + speaker notes), XLSX (sheets), DOC/RTF/ODT
(macOS textutil), TXT/MD/CSV, HTML, images (OCR with Apple Vision through the proto_1-helper). No cloud services.

- Files are kept in the data folder under documents/<hash>; identical content is stored once (deduplicated).
  A new file with the same name in the same course becomes version 2, 3… (the old version is kept).
- Text is split into ~1200-character chunks on paragraph boundaries (small overlap), each remembering its page /
  slide / sheet and the heading above it, so answers can cite "Lecture 3.pdf, p. 4".
- Indexing runs as a background job; embeddings are added afterwards when the embedding model is available.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from html import unescape
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AcademicDocument, DocumentChunk

log = logging.getLogger(__name__)

CATEGORIES = ("lecture_notes", "textbook", "slides", "homework", "study_guide", "exam_review", "paper", "notes",
              "syllabus", "transcript", "other")
MAX_BYTES = 200_000_000
CHUNK_CHARS = 1200
OVERLAP = 150
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".heic", ".tif", ".tiff", ".gif", ".bmp", ".webp"}
TEXTUTIL_EXT = {".doc", ".rtf", ".odt", ".wordml", ".webarchive"}


class DocumentError(Exception):
    """Unreadable or unsupported file. Message is safe to show."""


@dataclass
class Page:
    page: int | None
    text: str
    section: str | None = None


# ---------- storage ----------

def data_dir() -> Path:
    from app.config import get_config
    return Path(get_config().data_dir)


def store_bytes(data: bytes, filename: str) -> tuple[str, Path]:
    if len(data) > MAX_BYTES:
        raise DocumentError("That file is too large (over 200 MB).")
    sha = hashlib.sha256(data).hexdigest()
    ext = Path(filename).suffix.lower()[:10]
    folder = data_dir() / "documents" / sha[:2]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sha}{ext}"
    if not path.exists():
        path.write_bytes(data)
        os.chmod(path, 0o600)
    return sha, path


def add_document(db: Session, data: bytes, filename: str, *, course_id: int | None = None, category: str = "notes",
                 title: str | None = None, source: str = "upload", semester: str | None = None,
                 lecture_id: int | None = None) -> tuple[AcademicDocument, bool]:
    """(document, created). Same content again → the existing document (no duplicate)."""
    filename = Path(filename).name[:500] or "document"
    if category not in CATEGORIES:
        category = "other"
    sha, path = store_bytes(data, filename)
    existing = db.scalar(select(AcademicDocument).where(AcademicDocument.sha256 == sha))
    if existing:
        if course_id and not existing.course_id:
            existing.course_id = course_id
            db.commit()
        return existing, False
    earlier = db.scalar(select(AcademicDocument).where(AcademicDocument.filename == filename,
                                                       AcademicDocument.course_id == course_id)
                        .order_by(AcademicDocument.version.desc()).limit(1))
    if semester is None and course_id:
        from app.db.models import Course
        c = db.get(Course, course_id)
        semester = c.semester if c else None
    doc = AcademicDocument(course_id=course_id, title=(title or Path(filename).stem)[:500], filename=filename,
                           category=category, mime=mimetypes.guess_type(filename)[0], source=source,
                           semester=semester, sha256=sha, path=str(path), status="pending",
                           version=(earlier.version + 1) if earlier else 1,
                           replaces_id=earlier.id if earlier else None, lecture_id=lecture_id)
    db.add(doc)
    db.commit()
    from app.academic import jobs
    jobs.enqueue(db, "index_document", doc.id)
    return doc, True


def delete_document(db: Session, doc_id: int) -> str:
    doc = db.get(AcademicDocument, doc_id)
    if doc is None:
        raise DocumentError(f"No document {doc_id}")
    title, path = doc.title, doc.path
    from app.db.models import Lecture
    for lec in db.scalars(select(Lecture).where(Lecture.document_id == doc_id)):
        lec.document_id = None  # a lecture whose transcript is removed keeps its recording and summary
    db.delete(doc)
    db.commit()
    still_used = db.scalar(select(AcademicDocument.id).where(AcademicDocument.path == path))
    if path and not still_used:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
    return title


# ---------- OCR helper ----------

def helper_path() -> Path | None:
    env = os.environ.get("PROTO_1_HELPER")
    candidates = [Path(env)] if env else []
    exe = Path(sys.executable).resolve()
    candidates.append(exe.parent.parent / "proto_1-helper")            # inside proto_1.app/Contents/Resources
    repo = Path(__file__).resolve().parents[3] / "macos" / ".build"
    candidates += [repo / "debug" / "Proto1Helper", repo / "release" / "Proto1Helper",
                   repo / "arm64-apple-macosx" / "debug" / "Proto1Helper"]
    return next((c for c in candidates if c.is_file() and os.access(c, os.X_OK)), None)


def ocr(path: Path, pages: list[int] | None = None) -> list[Page]:
    helper = helper_path()
    if helper is None:
        raise DocumentError("Text recognition (OCR) isn't available in this build.")
    args = [str(helper), "ocr", str(path)] + ([",".join(map(str, pages))] if pages else [])
    r = subprocess.run(args, capture_output=True, timeout=600)
    if r.returncode != 0:
        raise DocumentError("Text recognition failed for this file.")
    return [Page(p["page"], p["text"]) for p in json.loads(r.stdout or b"[]")]


# ---------- extraction ----------

def _xml_text(xml: str, para_tag: str, text_tag: str) -> list[str]:
    paras = []
    for p in re.findall(rf"<{para_tag}[ >].*?</{para_tag}>", xml, re.S):
        t = "".join(unescape(x) for x in re.findall(rf"<{text_tag}[^>]*>(.*?)</{text_tag}>", p, re.S))
        if t.strip():
            paras.append(t.strip())
    return paras


def _docx(data: bytes) -> list[Page]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    lines, section = [], None
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        text = "".join(unescape(x) for x in re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S)).strip()
        if not text:
            continue
        if re.search(r'<w:pStyle w:val="(Heading|Title)', p):
            lines.append(f"## {text}")
        else:
            lines.append(text)
    return [Page(None, "\n".join(lines), section)]


def _pptx(data: bytes) -> list[Page]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        slides = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        out = []
        for n in slides:
            num = int(re.findall(r"\d+", n)[-1])
            paras = _xml_text(z.read(n).decode("utf-8", errors="replace"), "a:p", "a:t")
            notes_name = f"ppt/notesSlides/notesSlide{num}.xml"
            notes = _xml_text(z.read(notes_name).decode("utf-8", errors="replace"), "a:p", "a:t") \
                if notes_name in names else []
            notes = [x for x in notes if not x.isdigit()]
            text = "\n".join(paras) + (("\nSpeaker notes: " + " ".join(notes)) if notes else "")
            out.append(Page(num, text, paras[0][:200] if paras else None))
        return out


def _xlsx(data: bytes) -> list[Page]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            xml = z.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
            for si in re.findall(r"<si>.*?</si>", xml, re.S):
                shared.append("".join(unescape(x) for x in re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)))
        wb = z.read("xl/workbook.xml").decode("utf-8", errors="replace") if "xl/workbook.xml" in names else ""
        sheet_names = re.findall(r'<sheet [^>]*name="([^"]+)"', wb)
        sheets = sorted((n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        out = []
        for i, n in enumerate(sheets):
            xml = z.read(n).decode("utf-8", errors="replace")
            rows = []
            for row in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
                cells = []
                for attrs, body in re.findall(r"<c([^>]*)>(.*?)</c>", row, re.S):
                    v = re.search(r"<v>(.*?)</v>", body, re.S)
                    inline = re.search(r"<t[^>]*>(.*?)</t>", body, re.S)
                    if 't="s"' in attrs and v:
                        cells.append(shared[int(v.group(1))] if int(v.group(1)) < len(shared) else "")
                    elif inline:
                        cells.append(unescape(inline.group(1)))
                    elif v:
                        cells.append(v.group(1))
                if any(c.strip() for c in cells):
                    rows.append(" | ".join(cells))
            name = sheet_names[i] if i < len(sheet_names) else f"Sheet {i + 1}"
            out.append(Page(i + 1, "\n".join(rows), name))
        return out


def _pdf(path: Path, data: bytes) -> tuple[list[Page], bool]:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted and not reader.decrypt(""):
        raise DocumentError("This PDF is password-protected.")
    pages = [Page(i + 1, (p.extract_text() or "").strip()) for i, p in enumerate(reader.pages)]
    empty = [p.page for p in pages if len(p.text) < 40]
    used_ocr = False
    if empty and helper_path():
        try:
            got = {p.page: p.text for p in ocr(path, empty)}
            for p in pages:
                if p.page in got and len(got[p.page]) > len(p.text):
                    p.text = got[p.page]
                    used_ocr = True
        except DocumentError:
            log.info("OCR of scanned PDF pages failed")
    return pages, used_ocr


def extract(path: Path, filename: str) -> tuple[list[Page], bool]:
    """(pages, used_ocr)."""
    ext = Path(filename).suffix.lower()
    data = path.read_bytes()
    try:
        if ext == ".pdf":
            return _pdf(path, data)
        if ext == ".docx":
            return _docx(data), False
        if ext == ".pptx":
            return _pptx(data), False
        if ext == ".xlsx":
            return _xlsx(data), False
        if ext in TEXTUTIL_EXT:
            r = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout", str(path)], capture_output=True,
                               timeout=120)
            if r.returncode != 0:
                raise DocumentError("macOS couldn't read this document.")
            return [Page(None, r.stdout.decode("utf-8", errors="replace"))], False
        if ext in (".html", ".htm"):
            from app.integrations.canvas.html_text import html_to_text
            return [Page(None, html_to_text(data.decode("utf-8", errors="replace")))], False
        if ext in (".txt", ".md", ".markdown", ".csv", ".tex", ".json", ".srt", ".vtt") or not ext:
            return [Page(None, data.decode("utf-8", errors="replace"))], False
        if ext in IMAGE_EXT:
            return ocr(path), True
    except DocumentError:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, subprocess.TimeoutExpired) as e:
        raise DocumentError(f"This file couldn't be read ({type(e).__name__}). Is it damaged?") from e
    if ext in (".ppt", ".xls"):
        raise DocumentError("Old PowerPoint/Excel files (.ppt/.xls) aren't supported; save as .pptx/.xlsx.")
    raise DocumentError(f"Unsupported file type: {ext or 'unknown'}")


# ---------- chunking ----------

def chunk(pages: list[Page]) -> list[dict]:
    out = []
    for p in pages:
        section = p.section
        paras = [x.strip() for x in re.split(r"\n\s*\n|\n(?=## )", p.text) if x.strip()]
        buf = ""
        for para in paras:
            if para.startswith("## "):
                section = para[3:].split("\n")[0][:300]
            while len(para) > CHUNK_CHARS * 1.5:  # a huge paragraph: cut at sentence boundaries
                cut = para.rfind(". ", 0, CHUNK_CHARS) + 1 or CHUNK_CHARS
                out.append({"page": p.page, "section": section, "text": (buf + "\n" + para[:cut]).strip()})
                buf, para = "", para[cut - OVERLAP if cut > OVERLAP else cut:]
            if len(buf) + len(para) > CHUNK_CHARS and buf:
                out.append({"page": p.page, "section": section, "text": buf.strip()})
                buf = buf[-OVERLAP:] + "\n" if len(buf) > OVERLAP else ""
            buf += para + "\n\n"
        if buf.strip():
            out.append({"page": p.page, "section": section, "text": buf.strip()})
    return [c for c in out if len(c["text"]) >= 20]


def index(db: Session, doc: AcademicDocument) -> int:
    """Extract and chunk (no model needed). Returns the number of chunks."""
    pages, used_ocr = extract(Path(doc.path), doc.filename)
    text_len = sum(len(p.text) for p in pages)
    if text_len < 20:
        raise DocumentError("No readable text found (an empty or image-only file without recognisable text).")
    for c in list(doc.chunks):
        db.delete(c)
    db.flush()
    rows = chunk(pages)
    for i, c in enumerate(rows):
        db.add(DocumentChunk(document_id=doc.id, ordinal=i, page=c["page"], section=c["section"], text=c["text"]))
    doc.pages = len(pages) if any(p.page for p in pages) else None
    doc.chars, doc.ocr, doc.status, doc.error = text_len, used_ocr, "indexed", None
    headings = [p.section for p in pages if p.section] + re.findall(r"^## (.+)$", "\n".join(p.text for p in pages),
                                                                     re.M)
    doc.topics = list(dict.fromkeys(h.strip()[:80] for h in headings if h.strip()))[:12] or None
    db.commit()
    return len(rows)


def add_text_document(db: Session, text: str, title: str, *, course_id: int | None, category: str, source: str,
                      lecture_id: int | None = None) -> AcademicDocument:
    """A document made from text proto_1 already has (Canvas syllabus, lecture transcript); indexed right away."""
    filename = re.sub(r"[^\w\- .]", "", title)[:80].strip() + ".md"
    doc, _ = add_document(db, text.encode(), filename, course_id=course_id, category=category, title=title,
                          source=source, lecture_id=lecture_id)
    if doc.status != "indexed":
        index(db, doc)
    return doc


def doc_out(d: AcademicDocument) -> dict:
    out = {"document_id": d.id, "title": d.title, "filename": d.filename, "category": d.category,
           "course": d.course_id and _course_name(d), "course_id": d.course_id, "mime": d.mime,
           "has_file": bool(d.path and Path(d.path).is_file()),
           "status": d.status, "pages": d.pages, "version": d.version,
           "source": d.source, "uploaded": d.created_at.date().isoformat() if d.created_at else None,
           "topics": d.topics, "ocr": d.ocr or None, "error": d.error}
    return {k: v for k, v in out.items() if v not in (None, [], "")}


def _course_name(d: AcademicDocument) -> str | None:
    from app.db.models import Course
    from sqlalchemy.orm import object_session
    s = object_session(d)
    c = s.get(Course, d.course_id) if s and d.course_id else None
    return c.name if c else None
