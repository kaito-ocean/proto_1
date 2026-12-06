"""OpenUI for the React web app (web/): the prompt and how stored replies are shown.

The web app renders with OpenUI's own React library. Its prompt (web_prompt.txt) is generated from that library by
`npm run prompt` in web/, so the model and the renderer always agree. The native app's dialect (library.py) is
separate and unchanged.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from app.services.openui import lang as native_lang

PROMPT_FILE = Path(__file__).with_name("web_prompt.txt")
PARAMS_FILE = Path(__file__).with_name("web_params.json")
_PROGRAM = re.compile(r"^\s*root\s*=", re.M)
_STATEMENT = re.compile(r"\s*\$?[A-Za-z_]\w*\s*=(?!=)")  # `name = ...` or `$state = ...`
_FENCE = re.compile(r"^\s*```")
_CALL = re.compile(r"@?[A-Za-z_]\w*\(")
_NAMED = re.compile(r"^\s*([A-Za-z_]\w*)\s*:\s*(.*)$", re.S)


@lru_cache(maxsize=1)
def system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _params() -> dict[str, list[str]]:
    try:
        return json.loads(PARAMS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def starts_program(text: str) -> bool:
    """Whether a reply begins as an OpenUI program: a statement, or a ``` fence around one."""
    head = text.lstrip()
    return bool(_STATEMENT.match(head)) or head.startswith("```")


def is_program(text: str) -> bool:
    """Whether a stored reply is an OpenUI Lang program for the web library (possibly fenced)."""
    return starts_program(text) and bool(_PROGRAM.search(clean(text)))


def as_program(text: str) -> str:
    """A stored assistant reply as something the web renderer can draw. Programs are cleaned up (see Cleaner);
    anything else, such as replies written for the native app, is shown as its text in a Markdown block."""
    if is_program(text):
        return clean(text)
    plain = native_lang.plain_text(text).strip() or text.strip()
    return f"root = Stack([md])\nmd = MarkDownRenderer({json.dumps(plain)})"


_PIE_TITLE = re.compile(r'^(\s*\w+\s*=\s*PieChart\(\[.*?\],\s*\[.*?\]),\s*"[^"]*"\)\s*$')


def web_charts(show_as: str) -> str | None:
    """A tool's ready-made native chart lines, made valid for the web library: BarChart/LineChart/Series are the
    same; the native PieChart's third argument is a title, which the web PieChart doesn't take."""
    lines = []
    for line in show_as.split("\n", 1)[-1].splitlines():
        m = _PIE_TITLE.match(line)
        lines.append(f"{m.group(1)})" if m else line)
    lines = [l for l in lines if " = " in l]
    if not lines:
        return None
    return ("Ready-made charts from the real numbers: copy these lines into your program and list their names "
            "in root = Stack([...]):\n" + "\n".join(lines))


# ---------- tidying what small local models write ----------
# Local models often wrap the program in a ``` fence, write `name: value` arguments (OpenUI Lang is positional
# only, so those silently break) or run out of room mid-statement. The Cleaner fixes all three, one complete
# statement at a time, so the reply still streams.

def _string_end(s: str, i: int) -> int:
    q, i = s[i], i + 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == q:
            return i + 1
        i += 1
    return len(s)


def _depth(s: str) -> int | None:
    """Open brackets left at the end of s (None if a string is left open)."""
    depth, i = 0, 0
    while i < len(s):
        c = s[i]
        if c in "\"'":
            j = _string_end(s, i)
            if j >= len(s) and (j - i < 2 or s[j - 1] != c):
                return None
            i = j
            continue
        depth += c in "([{"
        depth -= c in ")]}"
        i += 1
    return depth


def _close(s: str, open_at: int) -> int | None:
    depth, i = 0, open_at
    while i < len(s):
        c = s[i]
        if c in "\"'":
            i = _string_end(s, i)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _split_args(s: str) -> list[str]:
    parts, depth, start, i = [], 0, 0, 0
    while i < len(s):
        c = s[i]
        if c in "\"'":
            i = _string_end(s, i)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(s[start:i])
            start = i + 1
        i += 1
    if s[start:].strip():
        parts.append(s[start:])
    return [p.strip() for p in parts]


def _order(name: str, args: list[str]) -> list[str]:
    """Puts `name: value` arguments where the component expects them; skipped ones become null."""
    named = [(m.group(1), m.group(2).strip()) for a in args if (m := _NAMED.match(a))]
    if not named:
        return args
    positional = [a for a in args if not _NAMED.match(a)]
    params = _params().get(name)
    if not params:
        return positional + [v for _, v in named]
    slots: list[str | None] = positional + [None] * max(0, len(params) - len(positional))
    for key, value in named:
        if key in params and params.index(key) >= len(positional):
            slots[params.index(key)] = value
    while slots and slots[-1] is None:
        slots.pop()
    return ["null" if v is None else v for v in slots]


def positional(expr: str) -> str:
    """Rewrites every call in an expression so its arguments are positional."""
    out, i = [], 0
    while i < len(expr):
        c = expr[i]
        if c in "\"'":
            j = _string_end(expr, i)
            out.append(expr[i:j])
            i = j
            continue
        m = _CALL.match(expr, i)
        if m and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] in "_.$")):
            end = _close(expr, m.end() - 1)
            if end is None:
                out.append(expr[i:])
                break
            name = m.group(0)[:-1].lstrip("@")
            args = _order(name, [positional(a) for a in _split_args(expr[m.end():end])])
            out.append(m.group(0) + ", ".join(args) + ")")
            i = end + 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


class Cleaner:
    """Feed it the reply as it streams; it hands back finished, tidied statements. Fences and stray text lines
    are dropped; a statement cut off at the end is dropped too, so the rest still renders."""

    def __init__(self):
        self.pending = ""

    def feed(self, piece: str) -> str:
        self.pending += piece
        out = []
        while True:
            # a statement is complete once a line break comes with every bracket and string closed
            cut = None
            for i, ch in enumerate(self.pending):
                if ch == "\n" and _depth(self.pending[:i]) == 0:
                    cut = i
                    break
            if cut is None:
                break
            statement, self.pending = self.pending[:cut], self.pending[cut + 1:]
            out.append(self._tidy(statement))
        return "".join(out)

    def finish(self) -> str:
        rest, self.pending = self.pending, ""
        return self._tidy(rest) if _depth(rest) == 0 else ""

    @staticmethod
    def _tidy(statement: str) -> str:
        if not statement.strip() or _FENCE.match(statement) or not _STATEMENT.match(statement):
            return ""
        name, _, expr = statement.partition("=")
        return f"{name.strip()} = {positional(expr.strip())}\n"


def clean(text: str) -> str:
    c = Cleaner()
    return (c.feed(text) + c.finish()).rstrip("\n")
