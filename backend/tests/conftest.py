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
        self.last_tools = None
        # Scripted rounds: each item is either a string (text reply) or a list of (tool_name, args) calls.
        self.script: list | None = None
        self.calls = 0

    async def stream_chat(self, messages, opts, tools=None):
        self.last_messages = [dict(m) for m in messages]
        self.last_tools = tools
        self.calls += 1
        if self.fail:
            raise LLMError(self.fail)
        if self.script is not None:
            step = self.script.pop(0) if self.script else "(script finished)"
            if isinstance(step, str):
                yield ChatChunk(content=step)
            elif isinstance(step, dict):  # {"text": "...", "calls": [(name, args), ...]}
                yield ChatChunk(content=step["text"])
                yield ChatChunk(tool_calls=[{"function": {"name": n, "arguments": a}} for n, a in step["calls"]])
            else:
                yield ChatChunk(tool_calls=[{"function": {"name": n, "arguments": a}} for n, a in step])
            yield ChatChunk(done=True)
            return
        for part in self.reply:
            yield ChatChunk(content=part)
        yield ChatChunk(done=True)

    async def list_models(self, base_url):
        if self.fail:
            raise LLMError(self.fail)
        return [{"name": "qwen3.5:9b", "size_bytes": 1, "parameter_size": "9.7B", "chat": True}]

    async def loaded(self, base_url):
        return list(getattr(self, "in_memory", []))

    async def load(self, base_url, model, keep_alive):
        if self.fail:
            raise LLMError(self.fail)
        self.in_memory = [model]

    async def unload(self, base_url, model):
        self.unloaded = model

    async def version(self, base_url):
        if self.fail:
            raise LLMError(self.fail)
        return "test"

    async def aclose(self):
        pass


@pytest.fixture
def client(tmp_path):
    cfg = Config(PROTO_1_DATA_DIR=tmp_path, PROTO_1_AUTH_TOKEN=TOKEN, OLLAMA_MODEL="qwen3.5:9b", PROTO_1_REMINDERS=False, _env_file=None)
    app = create_app(cfg)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        app.state.llm = FakeLLM()
        yield c
