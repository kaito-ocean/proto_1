"""HTTP client for Google Calendar API v3.

- Adds the OAuth access token (refreshed automatically; one retry on 401 with a fresh token).
- Retries rate limits (429, 403 rateLimitExceeded/userRateLimitExceeded) and server errors (5xx) with
  exponential backoff + jitter, honouring Retry-After. Network failures are retried too.
- Follows pagination (pageToken) and returns the final page so callers can read nextSyncToken.
- Errors become GoogleApiError subclasses with messages safe to show the user (never tokens).
"""

import asyncio
import logging
import random
from typing import Any

import httpx

from app.integrations.google_calendar.auth import GoogleAuth

log = logging.getLogger(__name__)

BASE_URL = "https://www.googleapis.com/calendar/v3"
RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}


class GoogleApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class GoogleNotFound(GoogleApiError):
    pass


class GoogleGone(GoogleApiError):
    """410: sync token expired, or the event was already deleted."""


class GoogleConflict(GoogleApiError):
    """409: e.g. an event with this id already exists (used for duplicate-safe creates)."""


class GoogleCalendarClient:
    def __init__(self, auth: GoogleAuth, transport: httpx.AsyncBaseTransport | None = None,
                 max_retries: int = 4, backoff: float = 0.5):
        self.auth = auth
        self.max_retries = max_retries
        self.backoff = backoff
        self._http = httpx.AsyncClient(base_url=BASE_URL, transport=transport, timeout=httpx.Timeout(30, connect=10))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def request(self, method: str, path: str, params: dict | None = None, json: Any = None) -> dict:
        attempt, refreshed = 0, False
        while True:
            token = await self.auth.get_access_token(force_refresh=refreshed and attempt == 0)
            try:
                r = await self._http.request(method, path, params=params, json=json,
                                             headers={"Authorization": f"Bearer {token}"})
            except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ReadError):
                if attempt >= self.max_retries:
                    raise GoogleApiError("Couldn't reach Google Calendar. Check your internet connection; "
                                         "proto_1 keeps showing the last synced events meanwhile.")
                attempt += 1
                await asyncio.sleep(self._delay(attempt))
                continue
            if r.status_code < 300:
                return r.json() if r.content else {}
            if r.status_code == 401 and not refreshed:
                refreshed, attempt = True, 0  # access token rejected: refresh once and retry
                await self.auth.get_access_token(force_refresh=True)
                continue
            reason = self._reason(r)
            retryable = r.status_code == 429 or r.status_code >= 500 or (r.status_code == 403 and reason in RATE_REASONS)
            if retryable and attempt < self.max_retries:
                attempt += 1
                delay = self._retry_after(r) or self._delay(attempt)
                log.warning("Google %s (%s) on %s; retry %d in %.1fs", r.status_code, reason or "-",
                            path.split("/")[1] if "/" in path else path, attempt, delay)
                await asyncio.sleep(delay)
                continue
            raise self._error(r, reason)

    async def paged(self, path: str, params: dict, max_pages: int = 50) -> tuple[list[dict], dict]:
        """All items across pages, plus the last page (which carries nextSyncToken)."""
        items: list[dict] = []
        page: dict = {}
        token = None
        for _ in range(max_pages):
            page = await self.request("GET", path, params={**params, **({"pageToken": token} if token else {})})
            items += page.get("items", [])
            token = page.get("nextPageToken")
            if not token:
                return items, page
        raise GoogleApiError("Too many results from Google Calendar to sync at once.")

    def _delay(self, attempt: int) -> float:
        return self.backoff * (2 ** (attempt - 1)) + random.uniform(0, self.backoff / 2)

    @staticmethod
    def _retry_after(r: httpx.Response) -> float | None:
        try:
            return min(float(r.headers["Retry-After"]), 60.0)
        except (KeyError, ValueError):
            return None

    @staticmethod
    def _reason(r: httpx.Response) -> str:
        try:
            errs = r.json().get("error", {}).get("errors") or []
            return errs[0].get("reason", "") if errs else ""
        except (ValueError, AttributeError):
            return ""

    @staticmethod
    def _error(r: httpx.Response, reason: str) -> GoogleApiError:
        try:
            message = r.json().get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            message = ""
        s = r.status_code
        if s == 404:
            return GoogleNotFound("That event or calendar wasn't found in Google Calendar (it may have been deleted).", s)
        if s == 410:
            return GoogleGone("That item is gone from Google Calendar.", s)
        if s == 409:
            return GoogleConflict(message or "Conflict in Google Calendar.", s)
        if s == 403 and reason in RATE_REASONS:
            return GoogleApiError("Google Calendar is busy (rate limit). Try again in a minute.", s)
        if s == 403:
            return GoogleApiError("Google Calendar refused this action (you may only have read access to that "
                                  "calendar).", s)
        return GoogleApiError(f"Google Calendar error ({s}): {message or reason or 'unknown'}", s)
