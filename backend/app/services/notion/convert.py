"""Converting between our Markdown notes and Notion blocks, and reading titles/text from Notion objects.

Supported both ways: headings (1–3), paragraphs, bulleted/numbered lists, to-dos, quotes, code blocks,
dividers. Inline formatting (bold, links…) is kept as plain text when writing to Notion; reading from
Notion keeps bold/italic/code/links.
"""

import re

from app.services.notion.client import MAX_TEXT

# Notion only accepts a fixed list of code languages; anything else becomes "plain text".
_CODE_LANGS = {"python", "javascript", "typescript", "swift", "java", "c", "c++", "c#", "go", "rust", "ruby",
               "sql", "bash", "shell", "json", "yaml", "html", "css", "markdown", "kotlin", "r", "php", "latex"}


def rich(text: str) -> list[dict]:
    """Plain text -> Notion rich text, split into ≤2000-character pieces."""
    if not text:
        return []
    return [{"type": "text", "text": {"content": text[i:i + MAX_TEXT]}} for i in range(0, len(text), MAX_TEXT)]


def plain(rich_text: list[dict] | None) -> str:
    return "".join(r.get("plain_text") or r.get("text", {}).get("content", "") for r in rich_text or [])


def to_markdown_inline(rich_text: list[dict] | None) -> str:
    out = []
    for r in rich_text or []:
        t = r.get("plain_text") or r.get("text", {}).get("content", "")
        a = r.get("annotations", {})
        if a.get("code"):
            t = f"`{t}`"
        if a.get("bold"):
            t = f"**{t}**"
        if a.get("italic"):
            t = f"*{t}*"
        href = r.get("href") or (r.get("text", {}).get("link") or {}).get("url")
        if href:
            t = f"[{t}]({href})"
        out.append(t)
    return "".join(out)


def _block(kind: str, text: str, **extra) -> dict:
    return {"object": "block", "type": kind, kind: {"rich_text": rich(text), **extra}}


def markdown_to_blocks(md: str) -> list[dict]:
    blocks: list[dict] = []
    para: list[str] = []
    code: list[str] | None = None
    lang = ""

    def flush():
        if para:
            blocks.append(_block("paragraph", "\n".join(para)))
            para.clear()

    for raw in md.splitlines():
        line = raw.strip()
        if code is not None:
            if line.startswith("```"):
                language = lang if lang in _CODE_LANGS else "plain text"
                blocks.append(_block("code", "\n".join(code), language=language))
                code = None
            else:
                code.append(raw)
            continue
        if line.startswith("```"):
            flush()
            code, lang = [], line[3:].strip().lower()
            continue
        if not line:
            flush()
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)", line):
            flush()
            blocks.append(_block(f"heading_{len(m.group(1))}", m.group(2)))
        elif m := re.match(r"^[-*+]\s+\[( |x|X)\]\s+(.*)", line):
            flush()
            blocks.append(_block("to_do", m.group(2), checked=m.group(1).lower() == "x"))
        elif m := re.match(r"^[-*+]\s+(.*)", line):
            flush()
            blocks.append(_block("bulleted_list_item", m.group(1)))
        elif m := re.match(r"^\d+[.)]\s+(.*)", line):
            flush()
            blocks.append(_block("numbered_list_item", m.group(1)))
        elif line.startswith(">"):
            flush()
            blocks.append(_block("quote", line.lstrip("> ")))
        elif line in ("---", "***"):
            flush()
            blocks.append({"object": "block", "type": "divider", "divider": {}})
        else:
            para.append(line)
    if code is not None:
        blocks.append(_block("code", "\n".join(code), language="plain text"))
    flush()
    return blocks


def blocks_to_markdown(blocks: list[dict]) -> str:
    lines: list[str] = []
    number = 0
    for b in blocks:
        kind = b.get("type", "")
        data = b.get(kind, {}) if isinstance(b.get(kind), dict) else {}
        text = to_markdown_inline(data.get("rich_text"))
        number = number + 1 if kind == "numbered_list_item" else 0
        if kind.startswith("heading_"):
            lines.append("#" * int(kind[-1]) + " " + text)
        elif kind == "paragraph":
            lines.append(text)
        elif kind == "bulleted_list_item":
            lines.append(f"- {text}")
        elif kind == "numbered_list_item":
            lines.append(f"{number}. {text}")
        elif kind == "to_do":
            lines.append(f"- [{'x' if data.get('checked') else ' '}] {text}")
        elif kind in ("quote", "callout"):
            lines.append(f"> {text}")
        elif kind == "code":
            lines += [f"```{data.get('language', '')}", plain(data.get("rich_text")), "```"]
        elif kind == "divider":
            lines.append("---")
        elif kind == "toggle":
            lines.append(f"- {text}")
        elif kind == "child_page":
            lines.append(f"📄 {data.get('title', 'Sub-page')}")
        else:
            lines.append(f"*[{kind.replace('_', ' ')} not shown]*")
        if kind not in ("bulleted_list_item", "numbered_list_item", "to_do"):
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def title_of(obj: dict) -> str:
    """Title of a page or data source."""
    if obj.get("object") in ("data_source", "database"):
        return plain(obj.get("title")) or "Untitled"
    for prop in (obj.get("properties") or {}).values():
        if prop.get("type") == "title":
            return plain(prop.get("title")) or "Untitled"
    return "Untitled"
