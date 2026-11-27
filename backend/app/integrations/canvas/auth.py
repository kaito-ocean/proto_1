"""Canvas authentication.

Today: a personal access token sent as `Authorization: Bearer <token>`. The client only talks to an `Auth`
object, so OAuth2 (Canvas developer keys, refresh tokens) can be added later as another `Auth` class without
touching the client, the sync or the tools.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import SecretStr


class CanvasConfigError(ValueError):
    """The base URL or token is unusable before any request is made. Message is safe to show."""


def normalize_base_url(raw: str) -> str:
    """'school.instructure.com' or 'https://school.instructure.com/' → 'https://school.instructure.com'.

    HTTPS only. Rejects paths (people paste a course link), credentials in the URL, and local/private addresses
    (a token must never be sent anywhere but the school's Canvas)."""
    s = (raw or "").strip()
    if not s:
        raise CanvasConfigError("Enter your school's Canvas address, e.g. https://yourschool.instructure.com")
    if "://" not in s:
        s = "https://" + s
    parts = urlsplit(s)
    if parts.scheme != "https":
        raise CanvasConfigError("The Canvas address must start with https:// (tokens are never sent over plain HTTP).")
    if parts.username or parts.password:
        raise CanvasConfigError("Remove the username/password from the Canvas address.")
    host = (parts.hostname or "").lower()
    if not host or "." not in host:
        raise CanvasConfigError("That doesn't look like a Canvas address. Example: https://yourschool.instructure.com")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None  # a hostname, not an IP
    if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local):
        raise CanvasConfigError("The Canvas address can't be a local or private network address.")
    if host == "localhost" or host.endswith(".local"):
        raise CanvasConfigError("The Canvas address can't be a local address.")
    path = parts.path.rstrip("/")
    if path not in ("", "/api/v1"):
        raise CanvasConfigError("Use only the start of the address (e.g. https://yourschool.instructure.com), "
                                "not a link to a page inside Canvas.")
    port = f":{parts.port}" if parts.port and parts.port != 443 else ""
    return f"https://{host}{port}"


def clean_token(raw: SecretStr | str) -> SecretStr:
    s = (raw.get_secret_value() if isinstance(raw, SecretStr) else raw or "").strip()
    if s.lower().startswith("bearer "):
        s = s[7:].strip()
    if len(s) < 20 or len(s) > 500 or any(c.isspace() for c in s):
        raise CanvasConfigError("That doesn't look like a Canvas access token. Create one in Canvas → Account → "
                                "Settings → Approved Integrations → + New Access Token, and paste the whole token.")
    return SecretStr(s)


class Auth:
    """Adds credentials to a request. Subclasses: TokenAuth now; an OAuth2 class can refresh in `refresh()`."""

    kind = "none"

    def headers(self) -> dict[str, str]:
        return {}

    async def refresh(self) -> bool:
        """Try to obtain fresh credentials after a 401. Return True to retry the request once."""
        return False


@dataclass
class TokenAuth(Auth):
    token: SecretStr
    kind = "personal_access_token"

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token.get_secret_value()}"}

    def __repr__(self) -> str:  # never show the token in logs or tracebacks
        return "TokenAuth(token=***)"
