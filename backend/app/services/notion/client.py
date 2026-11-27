"""Thin async client for the official Notion REST API.

- Pinned to API version 2025-09-03 ("data sources" model). Database tables are "data sources";
  rows are pages whose parent is a data source.
- Throttled to ~3 requests/second (Notion's limit on non-Business plans) and retries 429/529
  using Retry-After, plus transient 5xx/network errors with backoff.
- Errors become NotionError with a message that's safe to show (never includes the token).
"""

import asyncio
import logging
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

NOTION_VERSION = "2025-09-03"
BASE_URL = "https://api.notion.com/v1"
MAX_TEXT = 2000  # characters per rich-text item
MAX_BLOCKS = 100  # blocks per append request


class NotionError(Exception):
    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


class NotionClient:
    def __init__(self, token: str, *, transport: httpx.AsyncBaseTransport | None = None,
                 min_interval: float = 0.34, max_retries: int = 4):
        self._client = httpx.AsyncClient(
            base_url=BASE_URL, transport=transport, timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION,
                     "Content-Type": "application/json"})
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---- core request with throttling & retries ----

    async def request(self, method: str, path: str, json: dict | None = None,
                      params: dict | None = None) -> dict[str, Any]:
        attempt = 0
        while True:
            async with self._lock:  # one request at a time, spaced out
                wait = self._min_interval - (time.monotonic() - self._last)
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last = time.monotonic()
                try:
                    r = await self._client.request(method, path, json=json, params=params)
                except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as e:
                    if attempt >= self._max_retries:
                        raise NotionError("Couldn't reach Notion. Check your internet connection.") from e
                    attempt += 1
                    await asyncio.sleep(min(2 ** attempt, 20))
                    continue
            if r.status_code < 400:
                return r.json() if r.content else {}
            if r.status_code in (429, 529, 500, 502, 503, 504) and attempt < self._max_retries:
                attempt += 1
                delay = self._retry_after(r) if r.status_code in (429, 529) else min(2 ** attempt, 20)
                log.warning("Notion %s on %s %s; retrying in %.1fs", r.status_code, method, _path_kind(path), delay)
                await asyncio.sleep(delay)
                continue
            raise self._error(r)

    @staticmethod
    def _retry_after(r: httpx.Response) -> float:
        try:
            return min(float(r.headers.get("Retry-After", "1")), 60.0)
        except ValueError:
            return 1.0

    @staticmethod
    def _error(r: httpx.Response) -> NotionError:
        try:
            body = r.json()
        except ValueError:
            body = {}
        code = body.get("code", "")
        detail = body.get("message", "")
        msg = {
            "unauthorized": "Notion rejected the token. Check it in Settings → Notion (it may have been refreshed or revoked).",
            "restricted_resource": "The integration doesn't have permission for that. Check its capabilities at notion.so/my-integrations.",
            "object_not_found": "Notion couldn't find that page or database. Make sure it's shared with your integration "
                                "(open it in Notion → ••• → Connections → add your integration).",
            "rate_limited": "Notion is rate-limiting requests. Try again in a minute.",
            "conflict_error": "Notion reported a conflicting edit. Try again.",
            "service_unavailable": "Notion is temporarily unavailable. Try again later.",
            "service_overload": "Notion is overloaded right now. Try again later.",
        }.get(code) or (f"Notion rejected the request: {detail}" if detail else f"Notion error ({r.status_code})")
        return NotionError(msg, status=r.status_code, code=code)

    # ---- endpoints ----

    async def me(self) -> dict:
        return await self.request("GET", "/users/me")

    async def search(self, query: str = "", kind: str | None = None, page_size: int = 25) -> list[dict]:
        body: dict[str, Any] = {"page_size": page_size,
                                "sort": {"direction": "descending", "timestamp": "last_edited_time"}}
        if query:
            body["query"] = query
        if kind:
            body["filter"] = {"property": "object", "value": kind}  # "page" | "data_source"
        return (await self.request("POST", "/search", json=body)).get("results", [])

    async def get_page(self, page_id: str) -> dict:
        return await self.request("GET", f"/pages/{page_id}")

    async def get_data_source(self, data_source_id: str) -> dict:
        return await self.request("GET", f"/data_sources/{data_source_id}")

    async def query_data_source(self, data_source_id: str, filter: dict | None = None,
                                page_size: int = 100) -> list[dict]:
        body: dict[str, Any] = {"page_size": page_size}
        if filter:
            body["filter"] = filter
        return (await self.request("POST", f"/data_sources/{data_source_id}/query", json=body)).get("results", [])

    async def create_page(self, parent: dict, properties: dict, children: list[dict] | None = None) -> dict:
        body: dict[str, Any] = {"parent": parent, "properties": properties}
        first, rest = (children or [])[:MAX_BLOCKS], (children or [])[MAX_BLOCKS:]
        if first:
            body["children"] = first
        page = await self.request("POST", "/pages", json=body)
        if rest:
            await self.append_blocks(page["id"], rest)
        return page

    async def update_page(self, page_id: str, properties: dict | None = None, archived: bool | None = None) -> dict:
        body: dict[str, Any] = {}
        if properties is not None:
            body["properties"] = properties
        if archived is not None:
            body["archived"] = archived
        return await self.request("PATCH", f"/pages/{page_id}", json=body)

    async def list_children(self, block_id: str, limit: int = 1000) -> list[dict]:
        out, cursor = [], None
        while len(out) < limit:
            params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            res = await self.request("GET", f"/blocks/{block_id}/children", params=params)
            out += res.get("results", [])
            if not res.get("has_more"):
                break
            cursor = res.get("next_cursor")
        return out[:limit]

    async def append_blocks(self, block_id: str, blocks: list[dict]) -> None:
        for i in range(0, len(blocks), MAX_BLOCKS):
            await self.request("PATCH", f"/blocks/{block_id}/children", json={"children": blocks[i:i + MAX_BLOCKS]})

    async def delete_block(self, block_id: str) -> None:
        await self.request("DELETE", f"/blocks/{block_id}")


def _path_kind(path: str) -> str:
    """Log the endpoint type, not ids (ids aren't secret, but keep logs minimal)."""
    return "/" + path.strip("/").split("/")[0]
