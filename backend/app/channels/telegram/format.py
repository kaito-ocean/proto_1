"""Turn the assistant's Markdown into Telegram's HTML subset, and split long replies (4096-char limit)."""

import html
import re

LIMIT = 3900  # stay under Telegram's 4096 after tags


def md_to_html(md: str) -> str:
    out, in_code = [], False
    code: list[str] = []
    for line in md.split("\n"):
        if line.strip().startswith("```"):
            if in_code:
                out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
                code = []
            in_code = not in_code
            continue
        if in_code:
            code.append(line)
            continue
        if line.strip().startswith("|") and line.strip().endswith("|"):  # tables: monospace
            if re.fullmatch(r"\s*\|[\s:\-|]+\|\s*", line):
                continue
            out.append("<code>" + html.escape(line.strip(), quote=False) + "</code>")
            continue
        t = html.escape(line, quote=False)
        t = re.sub(r"^#{1,6}\s+(.*)$", r"<b>\1</b>", t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        t = re.sub(r'\[([^\]]+)\]\((https?://[^)\s"]+)\)', r'<a href="\2">\1</a>', t)
        t = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", t)
        out.append(t)
    if in_code and code:
        out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
    return "\n".join(out).strip()


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Split on paragraph/line boundaries; never inside an HTML tag pair we created on one line."""
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for para in text.split("\n"):
        while len(para) > limit:  # a single huge line
            parts.append(cur) if cur else None
            cur = ""
            parts.append(para[:limit])
            para = para[limit:]
        if len(cur) + len(para) + 1 > limit:
            parts.append(cur)
            cur = para
        else:
            cur = f"{cur}\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return [p for p in parts if p.strip()]


def esc(s: str | None) -> str:
    return html.escape(s or "", quote=False)
