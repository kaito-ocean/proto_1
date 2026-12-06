import asyncio
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.integrations.google_calendar.auth import SCOPES, ClientConfig, GoogleAuthError
from app.main import create_app
from tests.conftest import TOKEN, FakeLLM
from tests.fake_google import CLIENT_JSON, FakeGoogle


@pytest.fixture
def fake():
    return FakeGoogle()


@pytest.fixture
def g(tmp_path, fake):
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=TOKEN, PROTO_1_REMINDERS=False, _env_file=None)
    app = create_app(cfg, google_transport=fake.transport)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        yield c


def connect(g, fake):
    assert g.put("/api/google/client", json={"client_json": CLIENT_JSON}).status_code == 200
    url = g.post("/api/google/connect").json()["auth_url"]
    state, code = fake.authorize(url)
    page = g.get("/", params={"state": state, "code": code}, headers={"Authorization": ""})
    return url, page


def test_client_file_validation():
    assert ClientConfig.parse(CLIENT_JSON).client_id.endswith(".apps.googleusercontent.com")
    for bad, msg in [("nope", "valid JSON"), ('{"web": {"client_id": "x"}}', "Web application"),
                     ('{"other": 1}', "no 'installed'"), ('{"installed": {"client_id": "x"}}', "missing")]:
        with pytest.raises(GoogleAuthError, match=msg):
            ClientConfig.parse(bad)


def test_consent_url_is_secure_and_minimal(g, fake):
    g.put("/api/google/client", json={"client_json": CLIENT_JSON})
    url = g.post("/api/google/connect").json()["auth_url"]
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) >= 43  # PKCE
    assert q["access_type"] == "offline" and q["prompt"] == "consent" and len(q["state"]) >= 24
    assert q["scope"].split() == SCOPES  # least privilege: no full 'calendar' scope
    assert q["redirect_uri"].startswith("http://localhost:") and q["redirect_uri"].endswith("/")
    assert "client_secret" not in url


def test_full_connection_and_one_time_keychain_handoff(g, fake, tmp_path):
    _, page = connect(g, fake)
    assert page.status_code == 200 and "connected" in page.text
    st = g.get("/api/google/status").json()
    assert st["connected"] and st["pending_keychain_save"]
    assert st["scopes"] == ["calendar.events", "calendar.calendarlist.readonly", "calendar.freebusy"]
    token = g.post("/api/google/claim").json()["refresh_token"]
    assert token in fake.refresh_tokens
    assert g.post("/api/google/claim").status_code == 404  # only once
    # secrets never appear in status, logs or the database
    assert token not in g.get("/api/google/status").text and "test-secret" not in g.get("/api/google/status").text
    log = (tmp_path / "logs" / "backend.log").read_text()
    assert token not in log and "test-secret" not in log and "code-" not in log
    assert token.encode() not in (tmp_path / "sudoai.db").read_bytes()


def test_callback_rejects_bad_state_denial_and_missing_scopes(g, fake):
    g.put("/api/google/client", json={"client_json": CLIENT_JSON})
    assert "expired or was already used" in g.get("/", params={"state": "forged", "code": "x"}).text
    url = g.post("/api/google/connect").json()["auth_url"]
    state, _ = fake.authorize(url)
    assert "Access wasn&#x27;t granted" in g.get("/", params={"state": state, "error": "access_denied"}).text
    url = g.post("/api/google/connect").json()["auth_url"]
    state, code = fake.authorize(url, scopes="https://www.googleapis.com/auth/calendar.freebusy")
    page = g.get("/", params={"state": state, "code": code})
    assert page.status_code == 400 and "calendar.events" in page.text
    assert not g.get("/api/google/status").json()["connected"]
    # a used state can't be replayed
    assert "already used" in g.get("/", params={"state": state, "code": code}).text


def test_token_refresh_and_revoked_access(g, fake):
    connect(g, fake)
    auth = g.app.state.google
    first = asyncio.run(auth.get_access_token())
    assert asyncio.run(auth.get_access_token()) == first  # cached while valid
    auth.access_expires = 0  # expired
    assert asyncio.run(auth.get_access_token()) != first and fake.refresh_count == 1
    fake.revoke_all()  # user removed access at myaccount.google.com
    auth.access_expires = 0
    with pytest.raises(GoogleAuthError) as e:
        asyncio.run(auth.get_access_token())
    assert e.value.reauth
    st = g.get("/api/google/status").json()
    assert st["needs_reauth"] and not st["connected"] and "Reconnect" in st["error"]


def test_startup_handover_and_disconnect(g, fake):
    connect(g, fake)
    token = g.post("/api/google/claim").json()["refresh_token"]
    g.app.state.google.forget_tokens()  # simulate a fresh backend start
    st = g.put("/api/google/credentials", json={"client_json": CLIENT_JSON, "refresh_token": token}).json()
    assert st["connected"] and not st["pending_keychain_save"]
    assert asyncio.run(g.app.state.google.get_access_token())
    st = g.post("/api/google/disconnect").json()
    assert not st["connected"] and st["client_configured"]  # client file kept, account forgotten
    assert token in fake.revoked
    assert g.delete("/api/google/client").json()["client_configured"] is False


def test_wrong_client_secret_is_reported(g, fake):
    g.put("/api/google/client", json={"client_json": CLIENT_JSON.replace("test-secret", "wrong")})
    url = g.post("/api/google/connect").json()["auth_url"]
    state, code = fake.authorize(url)
    assert "rejected the client file" in g.get("/", params={"state": state, "code": code}).text


def test_connect_requires_client_file(g):
    r = g.post("/api/google/connect")
    assert r.status_code == 400 and "Import your Google client file" in r.json()["detail"]
