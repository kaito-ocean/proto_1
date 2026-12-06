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
_PROGRAM = re.compile(r"^\s*root\s*=", re.M)


@lru_cache(maxsize=1)
def system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def is_program(text: str) -> bool:
    """Whether a stored reply is already an OpenUI Lang program for the web library."""
    return bool(_PROGRAM.search(text)) and "```openui" not in text


def as_program(text: str) -> str:
    """A stored assistant reply as something the web renderer can draw. Replies written for the native app
    (Markdown with ```openui-lang blocks) are shown as their text in a Markdown block."""
    if is_program(text):
        return text
    plain = native_lang.plain_text(text).strip() or text.strip()
    return f"root = Stack([md])\nmd = MarkDownRenderer({json.dumps(plain)})"
