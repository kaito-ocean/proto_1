"""Ollama provider: talks to the local Ollama server over its HTTP API."""

import json
from collections.abc import AsyncIterator

import httpx

from app.services.llm.base import ChatChunk, LLMError, ModelOptions


class OllamaProvider:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        # Short connect timeout (is Ollama running?), long read timeout (loading a model can take a while).
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=3.0), transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def version(self, base_url: str) -> str:
        r = await self._get(base_url, "/api/version")
        return r.json().get("version", "unknown")

    async def list_models(self, base_url: str) -> list[dict]:
        r = await self._get(base_url, "/api/tags")
        return [
            {"name": m["name"], "size_bytes": m.get("size"),
             "parameter_size": m.get("details", {}).get("parameter_size")}
            for m in r.json().get("models", [])
        ]

    async def stream_chat(self, messages: list[dict], opts: ModelOptions,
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
