"""OAuth 2.0 for a desktop ("installed") Google client.

Flow (per Google's guide for native apps):
1. start(): make a PKCE verifier + random state, build the consent URL. The Mac app opens it in the
   system browser. Redirect goes to this backend's own loopback address (http://localhost:<port>/).
2. finish(): Google redirects back with ?code&state. We check the state, exchange the code (with the
   PKCE verifier) for tokens, and verify the granted scopes.
3. The refresh token is held in memory and offered ONCE to the Mac app (claim), which stores it in
   the Keychain. On every launch the app hands it back. Access tokens are refreshed automatically.
4. disconnect(): revoke at Google, forget everything in memory.
"""

import base64
import hashlib
import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

# Least privilege: events (read/write, incl. recurring), the calendar list (read-only), free/busy.
# Deliberately NOT the full "calendar" scope (which can delete calendars and change sharing).
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.freebusy",
]
FLOW_TTL = 600  # seconds a sign-in link stays valid


class GoogleAuthError(Exception):
    """Readable error. `reauth` = the user must connect again (revoked / expired)."""

    def __init__(self, message: str, reauth: bool = False):
        super().__init__(message)
        self.reauth = reauth


@dataclass
class ClientConfig:
    client_id: str
    client_secret: str

    @staticmethod
    def parse(raw: str) -> "ClientConfig":
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            raise GoogleAuthError("That file isn't valid JSON. Download the client file again from Google Cloud Console.")
        if "web" in data and "installed" not in data:
            raise GoogleAuthError("This is a Web application client. Create a 'Desktop app' OAuth client instead.")
        inst = data.get("installed")
        if not isinstance(inst, dict):
            raise GoogleAuthError("This doesn't look like a Google OAuth client file (no 'installed' section).")
        cid, secret = str(inst.get("client_id", "")), str(inst.get("client_secret", ""))
        if not cid.endswith(".apps.googleusercontent.com") or not secret:
            raise GoogleAuthError("The client file is missing its client ID or secret.")
        return ClientConfig(cid, secret)

    @property
    def masked_id(self) -> str:
        return self.client_id[:6] + "…" + self.client_id.split("-")[0][-4:] if "-" in self.client_id else "…"


@dataclass
class _Flow:
    verifier: str
    redirect_uri: str
    created: float


@dataclass
class GoogleAuth:
    """In-memory credential holder. Nothing here is ever written to disk by the backend."""

    transport: httpx.AsyncBaseTransport | None = None
    client: ClientConfig | None = None
    refresh_token: str | None = None
    access_token: str | None = None
    access_expires: float = 0.0
    granted_scopes: list[str] = field(default_factory=list)
    needs_reauth: bool = False
    last_error: str | None = None
    unclaimed_refresh_token: str | None = None  # waiting for the Mac app to put it in the Keychain
    _flows: dict[str, _Flow] = field(default_factory=dict)

    # ---- state ----

    @property
    def connected(self) -> bool:
        return self.client is not None and self.refresh_token is not None and not self.needs_reauth

    def status(self) -> dict:
        return {
            "client_configured": self.client is not None,
            "client_id_hint": self.client.masked_id if self.client else None,
            "connected": self.connected,
            "needs_reauth": self.needs_reauth,
            "pending_keychain_save": self.unclaimed_refresh_token is not None,
            "scopes": [s.rsplit("/", 1)[-1] for s in self.granted_scopes],
            "error": self.last_error,
        }

    def set_client(self, config: ClientConfig | None) -> None:
        if self.client and config and self.client.client_id != config.client_id:
            self.forget_tokens()  # tokens belong to a specific client
        self.client = config

    def set_refresh_token(self, token: str | None) -> None:
        self.refresh_token = token or None
        self.access_token, self.access_expires = None, 0.0
        self.needs_reauth, self.last_error = False, None

    def forget_tokens(self) -> None:
        self.refresh_token = self.access_token = self.unclaimed_refresh_token = None
        self.access_expires, self.granted_scopes = 0.0, []
        self.needs_reauth, self.last_error = False, None

    def claim_refresh_token(self) -> str | None:
        token, self.unclaimed_refresh_token = self.unclaimed_refresh_token, None
        return token

    # ---- authorization ----

    def start(self, redirect_uri: str) -> tuple[str, str]:
        if self.client is None:
            raise GoogleAuthError("Import your Google client file first (Settings → Google Calendar).")
        now = time.time()
        self._flows = {s: f for s, f in self._flows.items() if now - f.created < FLOW_TTL}
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(24)
        self._flows[state] = _Flow(verifier, redirect_uri, now)
        params = {
            "client_id": self.client.client_id, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
        }
        return f"{AUTH_URL}?{urlencode(params)}", state

    async def finish(self, state: str, code: str | None, error: str | None) -> None:
        flow = self._flows.pop(state, None)
        if flow is None or time.time() - flow.created > FLOW_TTL:
            raise GoogleAuthError("This sign-in link has expired or was already used. Start again from proto_1.")
        if error:
            raise GoogleAuthError("Access wasn't granted." if error == "access_denied" else f"Google reported: {error}")
        if not code or self.client is None:
            raise GoogleAuthError("Google didn't return an authorization code.")
        data = await self._token_request({
            "grant_type": "authorization_code", "code": code, "redirect_uri": flow.redirect_uri,
            "code_verifier": flow.verifier,
        })
        granted = data.get("scope", "").split()
        missing = [s.rsplit("/", 1)[-1] for s in SCOPES if s not in granted]
        if missing:
            raise GoogleAuthError("Some permissions weren't granted (" + ", ".join(missing) + "). "
                                  "Connect again and leave all calendar checkboxes ticked.")
        if not data.get("refresh_token"):
            raise GoogleAuthError("Google didn't return a long-term token. Connect again.")
        self.set_refresh_token(data["refresh_token"])
        self.unclaimed_refresh_token = data["refresh_token"]
        self.granted_scopes = granted
        self._store_access(data)
        log.info("Google account connected")

    # ---- tokens ----

    async def get_access_token(self, force_refresh: bool = False) -> str:
        if self.client is None:
            raise GoogleAuthError("Google Calendar isn't set up. Import the client file in Settings.")
        if self.refresh_token is None or self.needs_reauth:
            raise GoogleAuthError("Google Calendar isn't connected. Connect it in Settings → Google Calendar.",
                                  reauth=self.needs_reauth)
        if not force_refresh and self.access_token and time.time() < self.access_expires - 60:
            return self.access_token
        data = await self._token_request({"grant_type": "refresh_token", "refresh_token": self.refresh_token})
        self._store_access(data)
        return self.access_token  # type: ignore[return-value]

    def _store_access(self, data: dict) -> None:
        self.access_token = data["access_token"]
        self.access_expires = time.time() + float(data.get("expires_in", 3600))
        if data.get("scope"):
            self.granted_scopes = data["scope"].split()
        self.last_error = None

    async def _token_request(self, form: dict) -> dict:
        assert self.client
        form = {**form, "client_id": self.client.client_id, "client_secret": self.client.client_secret}
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=20) as http:
                r = await http.post(TOKEN_URL, data=form)
        except httpx.HTTPError:
            raise GoogleAuthError("Couldn't reach Google to sign in. Check your internet connection.")
        if r.status_code == 200:
            return r.json()
        try:
            err = r.json().get("error", "")
        except ValueError:
            err = ""
        if err == "invalid_grant":
            # Revoked, expired (e.g. 7-day limit for apps in Testing), password/security change, or too many tokens.
            self.needs_reauth = True
            self.access_token = None
            self.last_error = ("Google access expired or was revoked. Reconnect in Settings → Google Calendar. "
                               "(Apps in 'Testing' mode must reconnect every 7 days.)")
            raise GoogleAuthError(self.last_error, reauth=True)
        if err in ("invalid_client", "unauthorized_client"):
            self.last_error = "Google rejected the client file. Re-download it from Google Cloud Console and import it again."
            raise GoogleAuthError(self.last_error)
        self.last_error = f"Google sign-in failed ({r.status_code} {err})".strip()
        raise GoogleAuthError(self.last_error)

    async def disconnect(self) -> None:
        token = self.refresh_token or self.access_token
        if token:
            try:
                async with httpx.AsyncClient(transport=self.transport, timeout=10) as http:
                    await http.post(REVOKE_URL, data={"token": token})
            except httpx.HTTPError:
                log.warning("Couldn't reach Google to revoke the token; forgetting it locally anyway")
        self.forget_tokens()
