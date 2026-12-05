"""Turn the assistant's Markdown into Telegram's HTML subset, and split long replies (4096-char limit)."""

import html
import re

LIMIT = 3900  # stay under Telegram's 4096 after tags


def _cells(line: str) -> list[str]:
    return [re.sub(r"\*\*(.+?)\*\*", r"\1", c.strip()) for c in line.strip().strip("|").split("|")]


def _table(lines: list[str]) -> str:
    """Markdown table rows as a <pre> block with padded columns (numbers right-aligned), header underlined."""
    rows = [_cells(l) for l in lines if not re.fullmatch(r"\s*\|[\s:\-|]+\|\s*", l)]
    if not rows:
        return ""
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    widths = [max(len(r[i]) for r in rows) for i in range(n)]
    numeric = [all(re.fullmatch(r"[-+]?[\d.,:/%$]+", r[i]) or not r[i] for r in rows[1:]) and len(rows) > 1
               for i in range(n)]

    def fmt(r: list[str]) -> str:
        return "  ".join(c.rjust(w) if num else c.ljust(w) for c, w, num in zip(r, widths, numeric)).rstrip()
    body = [fmt(rows[0]), "  ".join("─" * w for w in widths)] + [fmt(r) for r in rows[1:]]
    return "<pre>" + html.escape("\n".join(body), quote=False) + "</pre>"


def md_to_html(md: str) -> str:
    out, in_code = [], False
    code: list[str] = []
    table: list[str] = []
    for line in md.split("\n"):
        is_row = not in_code and line.strip().startswith("|") and line.strip().endswith("|")
        if table and not is_row:
            out.append(_table(table))
            table = []
        if line.strip().startswith("```"):
            if in_code:
                out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
                code = []
            in_code = not in_code
            continue
        if in_code:
            code.append(line)
            continue
        if is_row:  # tables: one aligned monospace block
            table.append(line)
            continue
        t = html.escape(line, quote=False)
        t = re.sub(r"^#{1,6}\s+(.*)$", r"<b>\1</b>", t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        t = re.sub(r'\[([^\]]+)\]\((https?://[^)\s"]+)\)', r'<a href="\2">\1</a>', t)
        t = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", t)
        out.append(t)
    if table:
        out.append(_table(table))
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
