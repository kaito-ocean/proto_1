"""A parser for the subset of OpenUI Lang (github.com/thesysdev/openui, spec v0.5) that proto_1 uses.

OpenUI Lang is line-oriented: `identifier = Expression`, one statement per line, `root` is the entry point, forward
references are allowed, and arguments are positional. Supported expressions: component calls `Name(...)`, action
calls `@Name(...)`, strings, numbers, booleans, null, arrays, objects and references. Not supported (and reported as
errors, never guessed): `$state`, Query/Mutation, operators, member access, ternaries.

In a chat reply, OpenUI Lang lives in ```openui-lang fences ("inline mode"); text outside the fences is normal chat.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

FENCE = re.compile(r"```openui(?:-lang)?[ \t]*\n(.*?)(?:\n```|\Z)", re.S)
MAX_STATEMENTS = 80
MAX_DEPTH = 12


class OpenUIError(ValueError):
    pass


@dataclass
class Call:
    name: str
    args: list[Any]
    action: bool = False  # @Name(...)
    kwargs: dict[str, Any] = field(default_factory=dict)  # Name(x=1): not in the spec, but small models write it


@dataclass
class Ref:
    name: str


@dataclass
class Program:
    statements: dict[str, Any] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def split_reply(text: str) -> list[tuple[str, str]]:
    """A chat reply as [("text", ...), ("ui", source), ...]. An unclosed fence at the end is still "ui"."""
    out: list[tuple[str, str]] = []
    pos = 0
    for m in FENCE.finditer(text):
        if m.start() > pos and text[pos:m.start()].strip():
            out.append(("text", text[pos:m.start()]))
        out.append(("ui", m.group(1)))
        pos = m.end()
    if text[pos:].strip():
        out.append(("text", text[pos:]))
    return out


def plain_text(text: str | None) -> str:
    """The reply without its UI blocks (for Telegram, notifications and previews)."""
    return "\n\n".join(t.strip() for k, t in split_reply(text or "") if k == "text" and t.strip())


def ui_blocks(text: str | None) -> str:
    """Only the reply's UI blocks (the other half of plain_text)."""
    return "\n\n".join(block(s) for k, s in split_reply(text or "") if k == "ui")


INLINE_CARD = re.compile(r'\b(TaskCard)\((\d+)\)|\b(EventCard)\(\s*"([^"\n]{1,80})"\s*\)')


def repair_inline_cards(text: str | None, limit: int = 8) -> str | None:
    """Small models sometimes write `TaskCard(3) "Pay rent" …` in plain text instead of a block. Move those cards
    into one block at the end (keeping the words around them) so they're drawn as cards, not shown as code."""
    if not text or not INLINE_CARD.search(plain_text(text)):
        return text
    parts = split_reply(text)
    cards: list[str] = []
    out: list[str] = []
    for kind, chunk in parts:
        if kind == "ui":
            out.append(block(chunk))
            continue

        def take(m: re.Match) -> str:
            card = f"TaskCard({m.group(2)})" if m.group(1) else f'EventCard("{m.group(4)}")'
            if card not in cards:
                cards.append(card)
            return ""
        cleaned = INLINE_CARD.sub(take, chunk)
        cleaned = re.sub(r"[ \t]*,[ \t]*(?=,|$)", "", cleaned, flags=re.M)  # "a, , b" leftovers
        cleaned = re.sub(r"^[ \t,;:-]+|[ \t,;]+$", "", cleaned, flags=re.M)
        if cleaned.strip():
            out.append(cleaned.strip())
    if cards:
        cards = cards[:limit]
        names = [f"c{i}" for i in range(len(cards))]
        out.append(block(f"root = Stack([{', '.join(names)}])\n" +
                         "\n".join(f"{n} = {c}" for n, c in zip(names, cards))))
    return "\n\n".join(out)


TOOL_XML = re.compile(r"^[ \t]*</?(?:tool_call|function|parameter)(?:[ =][^>\n]*)?>[ \t]*$\n?", re.M)


def tidy_reply(text: str) -> str:
    """A finished reply: drop stray tool-call tags some models print (`</parameter>` …) and close a UI block the
    model left open, so it's drawn instead of waiting forever."""
    if "```openui" not in text and "</" not in text:
        return text
    out = TOOL_XML.sub("", text).rstrip()
    if out.count("```") % 2 == 1:  # an unclosed fence (UI or code)
        out += "\n```"
    return out


def block(source: str) -> str:
    return f"```openui-lang\n{source.strip()}\n```"


# ---------- tokens ----------

TOKEN = re.compile(r"""
    (?P<ws>[ \t\r]+)
  | (?P<comment>//[^\n]*)
  | (?P<string>"(?:[^"\\]|\\.)*")
  | (?P<number>-?\d+(?:\.\d+)?)
  | (?P<action>@[A-Za-z_][A-Za-z0-9_]*)
  | (?P<ident>\$?[A-Za-z_][A-Za-z0-9_]*)
  | (?P<punct>[()\[\]{},:=])
  | (?P<other>\S)
""", re.X)


def _tokens(line: str) -> list[tuple[str, str]]:
    out = []
    for m in TOKEN.finditer(line):
        kind = m.lastgroup
        if kind in ("ws", "comment"):
            continue
        out.append((kind, m.group()))
    return out


class _Parser:
    def __init__(self, toks: list[tuple[str, str]]):
        self.t, self.i = toks, 0

    def peek(self) -> tuple[str, str] | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, value: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise OpenUIError("unexpected end of line")
        if value is not None and tok[1] != value:
            raise OpenUIError(f"expected '{value}' but found '{tok[1]}'")
        self.i += 1
        return tok

    def expr(self, depth: int = 0) -> Any:
        if depth > MAX_DEPTH:
            raise OpenUIError("nested too deeply")
        kind, val = self.take()
        if kind == "string":
            return _unescape(val[1:-1])
        if kind == "number":
            return float(val) if "." in val else int(val)
        if kind == "action":
            args, kwargs = self._args(depth)
            return Call(val[1:], args, action=True, kwargs=kwargs)
        if kind == "ident":
            if val.startswith("$"):
                raise OpenUIError("$state variables aren't supported here")
            if val in ("true", "false"):
                return val == "true"
            if val == "null":
                return None
            if self.peek() and self.peek()[1] == "(":
                if val in ("Query", "Mutation"):
                    raise OpenUIError(f"{val}() isn't supported here")
                args, kwargs = self._args(depth)
                return Call(val, args, kwargs=kwargs)
            if self.peek() and self.peek()[1] == ".":
                raise OpenUIError("member access isn't supported here")
            return Ref(val)
        if val == "[":
            items = []
            while self.peek() and self.peek()[1] != "]":
                items.append(self.expr(depth + 1))
                if self.peek() and self.peek()[1] == ",":
                    self.take(",")
            self.take("]")
            return items
        if val == "{":
            obj = {}
            while self.peek() and self.peek()[1] != "}":
                k_kind, k = self.take()
                key = _unescape(k[1:-1]) if k_kind == "string" else k
                self.take(":")
                obj[key] = self.expr(depth + 1)
                if self.peek() and self.peek()[1] == ",":
                    self.take(",")
            self.take("}")
            return obj
        raise OpenUIError(f"unexpected '{val}'")

    def _args(self, depth: int) -> tuple[list[Any], dict[str, Any]]:
        self.take("(")
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        while self.peek() and self.peek()[1] != ")":
            nxt = self.t[self.i + 1] if self.i + 1 < len(self.t) else None
            if self.peek()[0] == "ident" and nxt and nxt[1] in ("=", ":"):
                key = self.take()[1]
                self.take()
                kwargs[key] = self.expr(depth + 1)
            else:
                args.append(self.expr(depth + 1))
            if self.peek() and self.peek()[1] == ",":
                self.take(",")
            elif self.peek() and self.peek()[1] != ")":
                raise OpenUIError(f"expected ',' or ')' but found '{self.peek()[1]}'")
        self.take(")")
        return args, kwargs


def _unescape(s: str) -> str:
    return re.sub(r'\\(.)', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


STATEMENT_START = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*=(?!=)")
CLOSE = {"(": ")", "[": "]", "{": "}"}


def _open_brackets(text: str) -> list[str]:
    stack: list[str] = []
    for kind, val in _tokens(text):
        if kind != "punct":
            continue
        if val in CLOSE:
            stack.append(val)
        elif val in ")]}" and stack and CLOSE[stack[-1]] == val:
            stack.pop()
    return stack


def _logical_lines(source: str):
    """One statement per line, but a statement whose brackets are still open continues on the next line
    (models sometimes wrap long arrays). If a new `name = …` line starts while brackets are still open, the model
    forgot a closing bracket: the open ones are closed so neither statement is lost."""
    buf, start = "", 0
    for n, raw in enumerate(source.splitlines(), 1):
        if buf and STATEMENT_START.match(raw) and not buf.rstrip().endswith((",", "(", "[", "{")):
            yield start, buf.strip() + "".join(CLOSE[b] for b in reversed(_open_brackets(buf)))
            buf = ""
        if not buf:
            start = n
        buf += (" " if buf else "") + raw.strip()
        if not _open_brackets(buf) and sum(_bracket_delta(t) for t in _tokens(buf)) <= 0:
            yield start, buf.strip()
            buf = ""
    if buf.strip():
        yield start, buf.strip() + "".join(CLOSE[b] for b in reversed(_open_brackets(buf)))


def _bracket_delta(tok: tuple[str, str]) -> int:
    return 1 if tok[1] in "([{" and tok[0] == "punct" else -1 if tok[1] in ")]}" and tok[0] == "punct" else 0


def parse(source: str) -> Program:
    """Statements by name. Bad lines are skipped with an error message (the rest still renders)."""
    prog = Program()
    for n, line in _logical_lines(source):
        if not line or line.startswith("//"):
            continue
        if len(prog.order) >= MAX_STATEMENTS:
            prog.errors.append("too many statements; the rest was ignored")
            break
        try:
            p = _Parser(_tokens(line))
            kind, name = p.take()
            if kind != "ident" or name.startswith("$"):
                raise OpenUIError("a statement must start with a name")
            p.take("=")
            value = p.expr()
            if p.peek() is not None:
                raise OpenUIError(f"unexpected '{p.peek()[1]}' after the value")
        except OpenUIError as e:
            prog.errors.append(f"line {n}: {e}")
            continue
        if name not in prog.statements:
            prog.order.append(name)
        prog.statements[name] = value
    return prog
