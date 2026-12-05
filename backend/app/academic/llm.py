"""The local model for academic modules: text, JSON (validated) and embeddings. Uses the app's existing Ollama
provider and model; only one chat model is ever used. Arithmetic, dates and grades are never asked of the model."""

from __future__ import annotations

import contextlib
import asyncio
import json
import logging
import re
from array import array

import httpx

from app.db.session import SessionLocal
from app.services import settings as settings_svc
from app.services.llm.base import LLMError

log = logging.getLogger(__name__)
_state = None  # app.state, set at startup (tests set it too)


class ModelUnavailable(Exception):
    """The model couldn't be reached or gave nothing usable. Message is safe to show."""


def configure(app_state) -> None:
    global _state
    _state = app_state


def _opts(max_tokens: int, temperature: float):
    from app.services.llm.base import ModelOptions
    with SessionLocal() as db:
        ai = settings_svc.get_ai(db, _state.config)
    return ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=temperature, max_tokens=max_tokens,
                        context_length=max(ai.context_length, 8192), think=False), ai.ollama_url


async def generate(system: str, prompt: str, *, max_tokens: int = 900, temperature: float = 0.3,
                   timeout: float = 240) -> str:
    if _state is None:
        raise ModelUnavailable("The AI model isn't ready yet.")
    opts, _ = _opts(max_tokens, temperature)
    parts: list[str] = []

    async def run():
        async for chunk in _state.llm.stream_chat([{"role": "system", "content": system},
                                                   {"role": "user", "content": prompt}], opts):
            if chunk.content:
                parts.append(chunk.content)
    try:
        await asyncio.wait_for(run(), timeout=timeout)
    except asyncio.TimeoutError as e:
        raise ModelUnavailable("The AI model took too long. Try a smaller request.") from e
    except Exception as e:
        raise ModelUnavailable(f"The AI model isn't available ({type(e).__name__}). Is Ollama running?") from e
    text = "".join(parts).strip()
    if not text:
        raise ModelUnavailable("The AI model returned nothing.")
    return text


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse_json(text: str):
    """JSON from a model reply: tolerates code fences and text around the JSON."""
    m = _FENCE.search(text)
    if m:
        text = m.group(1)
    for opener, closer in (("[", "]"), ("{", "}")):
        i, j = text.find(opener), text.rfind(closer)
        if i != -1 and j > i:
            try:
                return json.loads(text[i:j + 1])
            except ValueError:
                continue
    raise ValueError("no JSON")


async def generate_json(system: str, prompt: str, *, validate=None, max_tokens: int = 1500, retries: int = 1):
    """Ask for JSON; `validate(obj)` returns the cleaned object or raises ValueError (then one retry with the error)."""
    msg = prompt
    last_error = "no JSON"
    for _ in range(retries + 1):
        text = await generate(system + "\nReply with JSON only, no other text.", msg, max_tokens=max_tokens,
                              temperature=0.2)
        try:
            obj = parse_json(text)
            return validate(obj) if validate else obj
        except (ValueError, KeyError, TypeError) as e:
            last_error = str(e) or type(e).__name__
            msg = f"{prompt}\n\nYour previous reply was not usable ({last_error}). Reply with valid JSON only."
    raise ModelUnavailable(f"The AI model's answer couldn't be used ({last_error}). Try again.")


# ---------- embeddings ----------

async def embed(texts: list[str], model: str, timeout: float = 120) -> list[bytes] | None:
    """float32 vectors (as bytes) from Ollama's /api/embed, or None if the embedding model isn't available."""
    if _state is None or not texts:
        return None
    _, base = _opts(64, 0)
    power = getattr(getattr(_state, "llm", None), "power", None)
    try:
        # Idle mode: start Ollama if it was stopped, and don't stop it while this runs.
        async with (power.using(base) if power is not None else contextlib.nullcontext()):
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(f"{base.rstrip('/')}/api/embed", json={"model": model, "input": texts})
        if r.status_code != 200:
            log.info("Embedding model %s unavailable (%s)", model, r.status_code)
            return None
        vecs = r.json().get("embeddings") or []
    except (httpx.HTTPError, ValueError, LLMError) as e:
        log.info("Embedding failed: %s", type(e).__name__)
        return None
    if len(vecs) != len(texts):
        return None
    return [array("f", v).tobytes() for v in vecs]


def cosine(a: bytes, b: bytes) -> float:
    x, y = array("f"), array("f")
    x.frombytes(a)
    y.frombytes(b)
    if len(x) != len(y) or not x:
        return 0.0
    dot = sum(p * q for p, q in zip(x, y))
    nx = sum(p * p for p in x) ** 0.5
    ny = sum(q * q for q in y) ** 0.5
    return dot / (nx * ny) if nx and ny else 0.0
