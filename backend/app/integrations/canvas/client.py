"""Read-only HTTP client for the Canvas LMS REST API (/api/v1).

- Sends the token in the Authorization header (never in URLs), HTTPS only.
- Follows Canvas pagination (the `Link: <…>; rel="next"` header) so nothing is silently missed, and refuses to
  follow a "next" link to any other host.
- Retries throttling (Canvas answers 403 "Rate Limit Exceeded", sometimes 429), server errors (5xx) and network
  failures with exponential backoff.
- Errors become CanvasError with a `kind` and a message that is safe to show (never the token).
- Only GET is exposed. Nothing in proto_1 can submit, edit, enroll or message through this client.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.integrations.canvas.auth import Auth

log = logging.getLogger(__name__)

_LINK = re.compile(r'<([^>]+)>\s*;\s*rel="?([a-z]+)"?')


class CanvasError(Exception):
    """kind: auth | permission | not_found | rate_limited | network | server | config | unexpected"""

    def __init__(self, message: str, kind: str = "unexpected", status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.status = status


def next_link(header: str | None) -> str | None:
    for url, rel in _LINK.findall(header or ""):
        if rel == "next":
            return url
    return None


class CanvasClient:
    def __init__(self, base_url: str, auth: Auth, *, transport: httpx.AsyncBaseTransport | None = None,
                 max_retries: int = 4, backoff: float = 1.0, max_pages: int = 100, per_page: int = 100):
        self.base_url = base_url.rstrip("/")
        self.auth = auth
        self.max_retries = max_retries
        self.backoff = backoff
        self.max_pages = max_pages
        self.per_page = per_page
        self._host = urlsplit(self.base_url).netloc.lower()
        self._http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(30, connect=10),
                                       headers={"Accept": "application/json", "User-Agent": "proto_1-local-assistant"})
        self.requests = 0  # counted for tests and sync history

    async def aclose(self) -> None:
        await self._http.aclose()

    def _url(self, path: str) -> str:
        if path.startswith("https://"):
            if urlsplit(path).netloc.lower() != self._host:
                raise CanvasError("Canvas returned a link to another site; it was not followed.", "unexpected")
            return path
        return f"{self.base_url}/api/v1/{path.lstrip('/')}"

    async def _send(self, url: str, params: dict | None) -> httpx.Response:
        attempt, refreshed = 0, False
        while True:
            try:
                self.requests += 1
                r = await self._http.get(url, params=params, headers=self.auth.headers())
            except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ReadError) as e:
                if attempt >= self.max_retries:
                    raise CanvasError("Couldn't reach Canvas. Check your internet connection and the Canvas address.",
                                      "network") from e
                attempt += 1
                await self._sleep(attempt)
                continue
            if r.status_code < 400:
                return r
            if r.status_code == 401 and not refreshed and await self.auth.refresh():
                refreshed = True
                continue
            if self._throttled(r) or r.status_code in (500, 502, 503, 504):
                if attempt < self.max_retries:
                    attempt += 1
                    log.warning("Canvas %s on %s; retry %d", r.status_code, _kind(url), attempt)
                    await self._sleep(attempt, r)
                    continue
            raise self._error(r)

    async def _sleep(self, attempt: int, r: httpx.Response | None = None) -> None:
        if self.backoff <= 0:
            return
        delay = self.backoff * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
        if r is not None and r.headers.get("Retry-After", "").isdigit():
            delay = max(delay, float(r.headers["Retry-After"]))
        await asyncio.sleep(min(delay, 60))

    @staticmethod
    def _throttled(r: httpx.Response) -> bool:
        return r.status_code == 429 or (r.status_code == 403 and "rate limit exceeded" in r.text.lower())

    @staticmethod
    def _error(r: httpx.Response) -> CanvasError:
        text = r.text.lower()
        if r.status_code == 401:
            if "expired" in text:
                return CanvasError("Your Canvas access token has expired. Create a new one in Canvas (Account → "
                                   "Settings → New Access Token) and save it in proto_1 Settings → Canvas.", "auth", 401)
            return CanvasError("Canvas rejected the access token (it may be wrong, expired or revoked). Create a new "
                               "one in Canvas → Account → Settings and save it in proto_1 Settings → Canvas.", "auth", 401)
        if CanvasClient._throttled(r):
            return CanvasError("Canvas is limiting requests right now. Try again in a few minutes.", "rate_limited",
                               r.status_code)
        if r.status_code == 403:
            return CanvasError("Canvas says this account isn't allowed to see that (missing permission, or the "
                               "course is closed to students).", "permission", 403)
        if r.status_code == 404:
            return CanvasError("Canvas couldn't find that (it may have been deleted, unpublished, or the address "
                               "isn't a Canvas site).", "not_found", 404)
        if r.status_code >= 500:
            return CanvasError("Canvas is having problems right now. Try again later.", "server", r.status_code)
        return CanvasError(f"Canvas refused the request (HTTP {r.status_code}).", "unexpected", r.status_code)

    @staticmethod
    def _json(r: httpx.Response) -> Any:
        try:
            return r.json()
        except ValueError as e:
            raise CanvasError("Canvas sent a reply that isn't data. Is the address really your school's Canvas?",
                              "config") from e

    # ---------- the only public request methods: read-only ----------

    async def get(self, path: str, params: dict | None = None) -> Any:
        return self._json(await self._send(self._url(path), params))

    async def get_all(self, path: str, params: dict | None = None) -> list:
        """Every page of a list endpoint. Raises instead of returning a silently truncated list."""
        out: list = []
        url: str | None = self._url(path)
        params = {"per_page": self.per_page, **(params or {})}
        for _ in range(self.max_pages):
            r = await self._send(url, params)
            data = self._json(r)
            if not isinstance(data, list):
                raise CanvasError("Canvas sent an unexpected reply for a list.", "unexpected")
            out += data
            url = next_link(r.headers.get("link"))
            if not url:
                return out
            url = self._url(url)
            params = None  # the next link already carries the query
        raise CanvasError(f"Stopped after {self.max_pages} pages from Canvas; the list may be incomplete.",
                          "unexpected")

    async def download(self, url: str, limit: int = 15_000_000) -> tuple[str, bytes]:
        """Download a Canvas file (redirects allowed; httpx drops the Authorization header on other hosts).
        Returns (content_type, bytes)."""
        r = await self._http.get(self._url(url), headers=self.auth.headers(), follow_redirects=True)
        if r.status_code >= 400:
            raise self._error(r)
        if len(r.content) > limit:
            raise CanvasError("That file is too large to read.", "unexpected")
        return r.headers.get("content-type", "").split(";")[0].strip().lower(), r.content

    # ---------- endpoints ----------

    async def me(self) -> dict:
        return await self.get("users/self")

    async def profile(self) -> dict:
        return await self.get("users/self/profile")

    async def courses(self) -> list[dict]:
        return await self.get_all("courses", {
            "enrollment_state": "active",
            "include[]": ["term", "teachers", "public_description", "total_scores"]})  # syllabus: fetched less often

    async def course(self, course_id: int) -> dict:
        return await self.get(f"courses/{int(course_id)}", {
            "include[]": ["term", "teachers", "public_description", "syllabus_body"]})

    async def assignments(self, course_id: int) -> list[dict]:
        return await self.get_all(f"courses/{int(course_id)}/assignments",
                                  {"include[]": ["submission"], "order_by": "due_at"})

    async def assignment(self, course_id: int, assignment_id: int) -> dict:
        return await self.get(f"courses/{int(course_id)}/assignments/{int(assignment_id)}",
                              {"include[]": ["submission"]})

    async def submission(self, course_id: int, assignment_id: int) -> dict:
        return await self.get(f"courses/{int(course_id)}/assignments/{int(assignment_id)}/submissions/self")

    async def calendar_events(self, context_codes: list[str], start: str, end: str) -> list[dict]:
        """Calendar events (type=event) for up to 10 contexts per request (Canvas's limit); batches beyond that."""
        out: list[dict] = []
        for i in range(0, len(context_codes), 10):
            out += await self.get_all("calendar_events", {
                "type": "event", "context_codes[]": context_codes[i:i + 10],
                "start_date": start, "end_date": end})
        return out

    async def sections(self, course_id: int) -> list[dict]:
        return await self.get_all(f"courses/{int(course_id)}/sections")

    async def files(self, course_id: int, search: str) -> list[dict]:
        return await self.get_all(f"courses/{int(course_id)}/files", {"search_term": search})

    async def file(self, file_id: int) -> dict:
        return await self.get(f"files/{int(file_id)}")


def _kind(url: str) -> str:
    """Endpoint type for logs: never ids, query strings or tokens."""
    path = urlsplit(url).path.split("/api/v1/", 1)[-1]
    return "/" + "/".join(p for p in path.split("/") if not p.isdigit())[:60]
