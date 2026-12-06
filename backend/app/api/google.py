"""Google account connection. Secrets pass through here in memory only; responses never include them,
except the one-time hand-off of a new refresh token to the Mac app for the Keychain."""

import html

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.integrations.google_calendar.auth import ClientConfig, GoogleAuth, GoogleAuthError

router = APIRouter(prefix="/google", tags=["google"])
callback_router = APIRouter()  # public: Google's redirect lands here (validated by state + PKCE)


def _auth(request: Request) -> GoogleAuth:
    return request.app.state.google


class ClientIn(BaseModel):
    client_json: str = Field(min_length=10, max_length=20_000)


class CredentialsIn(BaseModel):
    client_json: str = Field(min_length=10, max_length=20_000)
    refresh_token: str | None = Field(default=None, max_length=2000)


@router.get("/status")
def status(request: Request):
    return _auth(request).status()


@router.put("/client")
def set_client(data: ClientIn, request: Request):
    try:
        _auth(request).set_client(ClientConfig.parse(data.client_json))
    except GoogleAuthError as e:
        raise HTTPException(422, str(e))
    return _auth(request).status()


@router.delete("/client")
async def remove_client(request: Request):
    auth = _auth(request)
    await auth.disconnect()
    auth.set_client(None)
    return auth.status()


@router.put("/credentials")
def hand_over(data: CredentialsIn, request: Request):
    """Called by the Mac app at startup with what it keeps in the Keychain. No network calls."""
    auth = _auth(request)
    try:
        auth.set_client(ClientConfig.parse(data.client_json))
    except GoogleAuthError as e:
        raise HTTPException(422, str(e))
    if data.refresh_token:
        auth.set_refresh_token(data.refresh_token)
    return auth.status()


@router.post("/connect")
def connect(request: Request):
    """Returns Google's consent URL; the Mac app opens it in the browser."""
    port = request.url.port or request.app.state.config.port
    try:
        url, _ = _auth(request).start(f"http://localhost:{port}/")
    except GoogleAuthError as e:
        raise HTTPException(400, str(e))
    return {"auth_url": url}


@router.post("/claim")
def claim(request: Request):
    """One-time hand-off of a newly issued refresh token to the Mac app (which stores it in the Keychain)."""
    token = _auth(request).claim_refresh_token()
    if token is None:
        raise HTTPException(404, "Nothing to claim")
    return {"refresh_token": token}


@router.post("/disconnect")
async def disconnect(request: Request):
    await _auth(request).disconnect()
    on_disconnect = getattr(request.app.state, "on_google_disconnect", None)
    if on_disconnect:
        on_disconnect()
    return _auth(request).status()


def _page(title: str, body: str, ok: bool) -> HTMLResponse:
    color = "#3fb950" if ok else "#f0883e"
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><title>proto_1 · {html.escape(title)}</title>
<style>body{{font:16px -apple-system,system-ui,sans-serif;background:#1e222a;color:#e6e6e6;display:grid;place-items:center;height:100vh;margin:0}}
.card{{max-width:460px;padding:32px;border:1px solid #ffffff22;border-radius:14px;text-align:center}}
h1{{font-size:22px;color:{color};margin:0 0 12px}}p{{color:#b8bcc4;line-height:1.5}}</style></head>
<body><div class="card"><h1>{html.escape(title)}</h1><p>{html.escape(body)}</p></div></body></html>""",
                        status_code=200 if ok else 400)


@callback_router.get("/", include_in_schema=False)
async def oauth_callback(request: Request, state: str | None = None, code: str | None = None,
                         error: str | None = None):
    if state is None:
        return HTMLResponse("proto_1 backend", status_code=404)
    try:
        await _auth(request).finish(state, code, error)
    except GoogleAuthError as e:
        return _page("Couldn't connect Google Calendar", str(e), ok=False)
    return _page("Google Calendar connected", "You can close this tab and return to proto_1.", ok=True)
