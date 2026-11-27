import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from app.services.llm.base import ChatChunk, LLMError

TOKEN = "test-token"


class FakeLLM:
    """Stands in for Ollama so API tests are fast and deterministic."""

    def __init__(self):
        self.reply = ["Hello", ", world"]
        self.fail: str | None = None
        self.last_messages = None

    async def stream_chat(self, messages, opts, tools=None):
        self.last_messages = messages
        if self.fail:
            raise LLMError(self.fail)
        for part in self.reply:
            yield ChatChunk(content=part)
        yield ChatChunk(done=True)

    async def list_models(self, base_url):
        if self.fail:
            raise LLMError(self.fail)
        return [{"name": "qwen3.5:9b", "size_bytes": 1, "parameter_size": "9.7B"}]

    async def version(self, base_url):
        if self.fail:
            raise LLMError(self.fail)
        return "test"

    async def aclose(self):
        pass


@pytest.fixture
def client(tmp_path):
    cfg = Config(SUDOAI_DATA_DIR=tmp_path, SUDOAI_AUTH_TOKEN=TOKEN, OLLAMA_MODEL="qwen3.5:9b", _env_file=None)
    app = create_app(cfg)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        yield c
