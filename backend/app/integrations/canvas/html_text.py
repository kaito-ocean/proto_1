"""Canvas HTML (syllabus, descriptions) → readable plain text. Standard library only.

Headings become lines starting with '## ' so the syllabus parser can find sections; list items start with '- ';
table cells are joined with ' | ' (grading tables stay one row per line). Scripts and styles are dropped.
Links are collected too, so a syllabus that is just "see the attached PDF" can be followed to the file.
"""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

_BLOCK = {"p", "div", "br", "tr", "li", "ul", "ol", "table", "section", "article", "blockquote", "pre", "hr",
          "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd"}
_HEAD = {"h1", "h2", "h3", "h4", "h5", "h6"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip = 0
        self._href: str | None = None
        self._link_text: list[str] = []
        self._cell = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in _HEAD:
            self.out.append("\n## ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("td", "th"):
            self.out.append(" | " if self._cell else "")
            self._cell = True
        elif tag == "tr":
            self.out.append("\n")
            self._cell = False
        elif tag in _BLOCK:
            self.out.append("\n")
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._link_text = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self.out.append("\n")
        if tag == "a" and self._href:
            self.links.append((self._href, "".join(self._link_text).strip()))
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        self.out.append(data)
        if self._href is not None:
            self._link_text.append(data)


def html_to_text(html: str | None) -> str:
    return parse(html)[0]


def parse(html: str | None) -> tuple[str, list[tuple[str, str]]]:
    """(text, [(href, link text)])"""
    if not html:
        return "", []
    p = _Text()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed HTML: fall back to stripping tags
        return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip(), []
    raw = "".join(p.out).replace("\xa0", " ")
    lines = []
    for line in raw.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line in ("##", "-", "|"):
            continue
        lines.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text, p.links
