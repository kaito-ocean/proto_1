"""Text from syllabus files: PDF (pypdf), Word .docx (standard library), HTML and plain text.

Scanned PDFs (images only) have no text layer and give nothing; that is reported, never guessed.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from html import unescape

from app.integrations.canvas.html_text import html_to_text

log = logging.getLogger(__name__)

MAX_PAGES = 80
PDF = {"application/pdf", "application/x-pdf"}
DOCX = {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
TEXT = {"text/html", "text/plain"}
READABLE = PDF | DOCX | TEXT


def kind_of(content_type: str | None, filename: str | None) -> str | None:
    ct = (content_type or "").lower()
    name = (filename or "").lower()
    if ct in PDF or name.endswith(".pdf"):
        return "pdf"
    if ct in DOCX or name.endswith(".docx"):
        return "docx"
    if ct == "text/html" or name.endswith((".html", ".htm")):
        return "html"
    if ct == "text/plain" or name.endswith(".txt"):
        return "text"
    return None


def extract_text(data: bytes, content_type: str | None, filename: str | None = None) -> str:
    kind = kind_of(content_type, filename)
    try:
        if kind == "pdf":
            return _pdf(data)
        if kind == "docx":
            return _docx(data)
        if kind == "html":
            return html_to_text(data.decode("utf-8", errors="replace"))
        if kind == "text":
            return data.decode("utf-8", errors="replace").strip()
    except Exception as e:  # damaged or protected file: report as unreadable
        log.warning("Couldn't read syllabus file (%s): %s", kind, type(e).__name__)
    return ""


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted and not reader.decrypt(""):
        return ""
    pages = []
    for page in reader.pages[:MAX_PAGES]:
        pages.append((page.extract_text() or "").strip())
    text = "\n\n".join(p for p in pages if p)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    xml = re.sub(r"<w:tab/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"</w:tc>", " | ", xml)  # table cells: same "a | b" shape as HTML tables
    text = unescape(re.sub(r"<[^>]+>", "", xml))
    lines = [re.sub(r"\s*\|\s*$", "", l).strip() for l in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
