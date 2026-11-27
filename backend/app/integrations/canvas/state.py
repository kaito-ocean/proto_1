"""What the backend keeps in memory for Canvas: base URL, token (never stored in the DB or logged), client, sync.

The Mac app hands over the Keychain copy after each backend start (PUT /api/canvas/credentials); CANVAS_BASE_URL
and CANVAS_API_TOKEN in the environment / backend/.env work when the backend runs on its own.
"""

from __future__ import annotations

import logging

from pydantic import SecretStr
from sqlalchemy import delete

from app.db.models import CanvasAssignment, CanvasCalendarEvent, CanvasCourse, CanvasSyllabus, CanvasSyncRun, Setting
from app.db.session import SessionLocal
from app.integrations.canvas.auth import CanvasConfigError, TokenAuth, clean_token, normalize_base_url
from app.integrations.canvas.client import CanvasClient, CanvasError
from app.integrations.canvas.sync_service import CanvasSync

log = logging.getLogger(__name__)
SETTINGS_KEY = "canvas"  # non-secret: which Canvas site the local copy came from, sync intervals


def canvas_in_schedule(db) -> bool:
    """Owner's choice (Settings → Canvas): Canvas classes and exams count in the schedule and free time."""
    row = db.get(Setting, SETTINGS_KEY)
    return not (row and isinstance(row.value, dict) and row.value.get("in_schedule") is False)


class CanvasState:
    def __init__(self, config, transport=None):
        self.transport = transport                       # tests inject a fake Canvas here
        self.default_sync_minutes = config.canvas_sync_minutes
        self.default_syllabus_hours = config.canvas_syllabus_hours
        self.base_url: str | None = None
        self.client: CanvasClient | None = None
        self.user_name: str | None = None
        self.last_error: str | None = None
        self.sync = CanvasSync(self)
        if config.canvas_base_url and config.canvas_api_token:
            try:
                self._install(normalize_base_url(config.canvas_base_url), clean_token(config.canvas_api_token))
            except CanvasConfigError as e:
                self.last_error = str(e)
                log.warning("CANVAS_BASE_URL / CANVAS_API_TOKEN ignored: %s", e)

    # ---- settings (non-secret, in the DB) ----

    def _settings(self) -> dict:
        try:
            with SessionLocal() as db:
                row = db.get(Setting, SETTINGS_KEY)
                return dict(row.value) if row and isinstance(row.value, dict) else {}
        except Exception:  # DB not initialised yet (startup)
            return {}

    def save_settings(self, **kw) -> dict:
        with SessionLocal() as db:
            row = db.get(Setting, SETTINGS_KEY)
            value = {**(row.value if row and isinstance(row.value, dict) else {}), **kw}
            if row:
                row.value = value
            else:
                db.add(Setting(key=SETTINGS_KEY, value=value))
            db.commit()
            return value

    @property
    def sync_minutes(self) -> int:
        return int(self._settings().get("sync_minutes") or self.default_sync_minutes)

    @property
    def syllabus_hours(self) -> int:
        return int(self._settings().get("syllabus_hours") or self.default_syllabus_hours)

    @property
    def school_mirror(self) -> bool:
        """Copy Canvas courses and assignments into the School page after each sync (default on)."""
        return self._settings().get("school_mirror", True) is not False

    # ---- credentials ----

    @property
    def configured(self) -> bool:
        return self.client is not None

    def _install(self, base_url: str, token: SecretStr) -> None:
        self.base_url = base_url
        self.client = CanvasClient(base_url, TokenAuth(token), transport=self.transport,
                                   backoff=0.0 if self.transport else 1.0)

    async def set_credentials(self, base_url: str, token: SecretStr | str, validate: bool = True) -> dict:
        url, tok = normalize_base_url(base_url), clean_token(token)
        candidate = CanvasClient(url, TokenAuth(tok), transport=self.transport, backoff=0.0, max_retries=1)
        try:
            me = await candidate.me() if validate else None
        finally:
            await candidate.aclose()
        if self.client:
            await self.client.aclose()
        previous = self._settings().get("base_url")
        if previous and previous != url:
            self.clear_local_copy()  # a different Canvas site: never mix its data with the old one
        self.save_settings(base_url=url)
        self._install(url, tok)
        self.user_name = (me or {}).get("name") or self.user_name
        self.last_error = None
        return {"user_name": self.user_name}

    async def clear_credentials(self, forget_data: bool = False) -> None:
        if self.client:
            await self.client.aclose()
        self.client, self.base_url, self.user_name = None, None, None
        if forget_data:
            self.clear_local_copy()

    async def check(self) -> dict:
        """Live connection test (GET /users/self). Never raises."""
        if self.client is None:
            return {"connected": False, "error": None}
        try:
            me = await self.client.me()
            self.user_name, self.last_error = me.get("name"), None
            return {"connected": True, "user_name": self.user_name}
        except CanvasError as e:
            self.last_error = str(e)
            return {"connected": False, "error": str(e), "error_kind": e.kind}

    @staticmethod
    def clear_local_copy() -> None:
        with SessionLocal() as db:
            for model in (CanvasSyllabus, CanvasCalendarEvent, CanvasAssignment, CanvasCourse, CanvasSyncRun):
                db.execute(delete(model))
            db.commit()

    async def aclose(self) -> None:
        if self.client:
            await self.client.aclose()
