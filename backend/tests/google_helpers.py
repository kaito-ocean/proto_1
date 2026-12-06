import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from tests.conftest import TOKEN, FakeLLM
from tests.fake_google import CLIENT_JSON, FakeGoogle


@pytest.fixture
def fake():
    return FakeGoogle()


@pytest.fixture
def gc(tmp_path, fake):
    """App connected to the fake Google account, time zone America/New_York."""
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=TOKEN, PROTO_1_REMINDERS=False, _env_file=None)
    app = create_app(cfg, google_transport=fake.transport)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        c.patch("/api/settings/general", json={"timezone": "America/New_York"})
        c.put("/api/google/client", json={"client_json": CLIENT_JSON})
        url = c.post("/api/google/connect").json()["auth_url"]
        state, code = fake.authorize(url)
        assert c.get("/", params={"state": state, "code": code}).status_code == 200
        c.post("/api/google/claim")
        yield c
