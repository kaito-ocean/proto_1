"""Ollama provider: talks to the local Ollama server over its HTTP API."""

import json
from collections.abc import AsyncIterator

import httpx

from app.services.llm.base import ChatChunk, LLMError, ModelOptions
from app.services.llm.power import OllamaPower


class OllamaProvider:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, power: OllamaPower | None = None):
        # Short connect timeout (is Ollama running?), long read timeout (loading a model can take a while).
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=3.0), transport=transport)
        # Idle mode: starts Ollama before a real use and keeps track of when it was last used (see power.py).
        # Status checks (version, list_models, loaded) don't go through it, so they never start Ollama.
        self.power = power

    async def wake(self, base_url: str) -> None:
        """Start Ollama if idle mode stopped it (or it's off), for callers about to use it."""
        if self.power is not None:
            await self.power.wake(base_url)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def version(self, base_url: str) -> str:
        r = await self._get(base_url, "/api/version")
        return r.json().get("version", "unknown")

    async def list_models(self, base_url: str) -> list[dict]:
        r = await self._get(base_url, "/api/tags")
        out = []
        for m in r.json().get("models", []):
            d = m.get("details") or {}
            fams = [f.lower() for f in (d.get("families") or [d.get("family") or ""])]
            # Embedding models (used for note search) can't chat, so the model switchers hide them.
            embedding = "embed" in m["name"].lower() or any(f.endswith("bert") for f in fams)
            out.append({"name": m["name"], "size_bytes": m.get("size"),
                        "parameter_size": d.get("parameter_size") or None, "chat": not embedding})
        return out

    async def loaded(self, base_url: str) -> list[str]:
        """Models Ollama currently holds in memory."""
        r = await self._get(base_url, "/api/ps")
        return [m["name"] for m in r.json().get("models", [])]

    async def load(self, base_url: str, model: str, keep_alive: str) -> None:
        """Load a model into memory now (an empty request), so the first reply doesn't wait for it."""
        await self.wake(base_url)
        try:
            r = await self._client.post(f"{base_url.rstrip('/')}/api/generate",
                                        json={"model": model, "keep_alive": keep_alive})
        except httpx.ConnectError:
            raise LLMError(self._not_running(base_url))
        except httpx.TimeoutException:
            raise LLMError("Ollama took too long to load the model.")
        if r.status_code != 200:
            raise LLMError(self._explain_error(r, model))

    async def unload(self, base_url: str, model: str) -> None:
        """Ask Ollama to drop a model from memory now (best effort; used when switching models)."""
        try:
            await self._client.post(f"{base_url.rstrip('/')}/api/generate",
                                    json={"model": model, "keep_alive": 0}, timeout=10.0)
        except httpx.HTTPError:
            pass

    async def stream_chat(self, messages: list[dict], opts: ModelOptions,
                          tools: list[dict] | None = None) -> AsyncIterator[ChatChunk]:
        if self.power is None:
            async for ch in self._stream_chat(messages, opts, tools):
                yield ch
            return
        async with self.power.using(opts.base_url):
            async for ch in self._stream_chat(messages, opts, tools):
                yield ch

    async def _stream_chat(self, messages: list[dict], opts: ModelOptions,
                           tools: list[dict] | None = None) -> AsyncIterator[ChatChunk]:
        body = {
            "model": opts.model,
            "messages": messages,
            "stream": True,
            "think": opts.think,
            "keep_alive": opts.keep_alive,
            "options": {"temperature": opts.temperature, "num_predict": opts.max_tokens,
                        "num_ctx": opts.context_length},
        }
        if tools:
            body["tools"] = tools
        try:
            async with self._client.stream("POST", f"{opts.base_url.rstrip('/')}/api/chat", json=body) as r:
                if r.status_code != 200:
                    await r.aread()
                    raise LLMError(self._explain_error(r, opts.model))
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise LLMError(f"Ollama error: {data['error']}")
                    msg = data.get("message", {})
                    yield ChatChunk(content=msg.get("content", ""), thinking=msg.get("thinking", ""),
                                    tool_calls=msg.get("tool_calls") or [], done=data.get("done", False))
        except httpx.ConnectError:
            raise LLMError(self._not_running(opts.base_url))
        except httpx.TimeoutException:
            raise LLMError("Ollama took too long to respond. The model may still be loading; try again.")
        except (httpx.RemoteProtocolError, httpx.ReadError):
            raise LLMError("Ollama stopped while answering (it may have been quit or restarted). Try again.")

    # ---- helpers ----

    async def _get(self, base_url: str, path: str) -> httpx.Response:
        try:
            r = await self._client.get(f"{base_url.rstrip('/')}{path}", timeout=5.0)
            r.raise_for_status()
            return r
        except httpx.ConnectError:
            raise LLMError(self._not_running(base_url))
        except httpx.HTTPError as e:
            raise LLMError(f"Could not reach Ollama: {type(e).__name__}")

    @staticmethod
    def _not_running(base_url: str) -> str:
        return (f"Ollama isn't reachable at {base_url}. Open the Ollama app (or run `ollama serve`). "
                "If it isn't installed, download it from https://ollama.com/download.")

    @staticmethod
    def _explain_error(r: httpx.Response, model: str) -> str:
        try:
            detail = r.json().get("error", "")
        except ValueError:
            detail = r.text[:200]
        if r.status_code == 404 and "not found" in detail:
            return (f"The model '{model}' isn't installed in Ollama. Choose an installed model in Settings, "
                    f"or install it with `ollama pull {model}`.")
        return f"Ollama returned an error ({r.status_code}): {detail}"
