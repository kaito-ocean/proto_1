"""Idle mode for the local AI: quit after N idle minutes, start again when something needs it.
No real Ollama is started or stopped here: process control and reachability are replaced with fakes."""

import asyncio

import httpx
import pytest

from app.services.llm import power as power_mod
from app.services.llm.base import LLMError, ModelOptions
from app.services.llm.ollama import OllamaProvider

LOCAL = "http://127.0.0.1:11434"


class FakeOllama:
    """Pretend Ollama: `running` flips when started/stopped."""

    def __init__(self, running=True, starts=True):
        self.running, self.starts = running, starts
        self.started = self.stopped = 0


@pytest.fixture
def fake(monkeypatch):
    f = FakeOllama()

    async def reachable(self, base_url):
        return f.running

    def start(self):
        f.started += 1
        f.running = f.starts

    def stop(self):
        f.stopped += 1
        f.running = False

    monkeypatch.setattr(power_mod.OllamaPower, "_reachable", reachable)
    monkeypatch.setattr(power_mod.OllamaPower, "_start", start)
    monkeypatch.setattr(power_mod.OllamaPower, "stop", stop)
    monkeypatch.setattr(power_mod.OllamaPower, "_pids", lambda self: [123] if f.running else [])
    monkeypatch.setattr(power_mod, "START_TIMEOUT", 2.0)
    return f


def run(coro):
    return asyncio.run(coro)


def test_stops_only_after_the_idle_time(fake):
    p = power_mod.OllamaPower()
    assert run(p.check_idle(LOCAL, 10, True)) is False            # just used
    p.last_used -= 9 * 60
    assert run(p.check_idle(LOCAL, 10, True)) is False            # 9 minutes: not yet
    p.last_used -= 60
    assert run(p.check_idle(LOCAL, 10, False)) is False           # idle mode off: never
    assert run(p.check_idle("http://192.168.1.5:11434", 10, True)) is False  # not on this Mac: never
    assert run(p.check_idle(LOCAL, 10, True)) is True and fake.stopped == 1 and p.stopped_by_idle
    assert run(p.check_idle(LOCAL, 10, True)) is False            # already stopped


def test_never_stops_while_in_use(fake):
    p = power_mod.OllamaPower()

    async def scenario():
        async with p.using(LOCAL):
            p.last_used -= 3600                                    # a very long reply
            return await p.check_idle(LOCAL, 10, True)
    assert run(scenario()) is False and fake.stopped == 0


def test_wakes_when_needed(fake):
    fake.running = False
    p = power_mod.OllamaPower()
    p.stopped_by_idle = True
    run(p.wake(LOCAL))
    assert fake.started == 1 and fake.running and not p.stopped_by_idle
    run(p.wake(LOCAL))
    assert fake.started == 1                                       # already running: nothing to do


def test_wake_gives_a_clear_error_when_it_cant_start(fake):
    fake.running, fake.starts = False, False
    with pytest.raises(LLMError, match="Couldn't start the local AI"):
        run(power_mod.OllamaPower().wake(LOCAL))


def test_a_chat_starts_ollama_but_a_status_check_does_not(fake):
    fake.running = False

    def handler(request):
        if request.url.path == "/api/chat":
            return httpx.Response(200, text='{"message": {"content": "hi"}, "done": true}\n')
        return httpx.Response(200, json={"version": "0.1", "models": []})
    llm = OllamaProvider(transport=httpx.MockTransport(handler), power=power_mod.OllamaPower())

    async def scenario():
        await llm.version(LOCAL)                                   # status check
        assert fake.started == 0
        out = [c.content async for c in llm.stream_chat([{"role": "user", "content": "hey"}],
                                                        ModelOptions(model="m", base_url=LOCAL))]
        await llm.aclose()
        return out
    assert run(scenario()) == ["hi"] and fake.started == 1 and llm.power.active == 0


def test_status_says_idle_instead_of_an_error(client, monkeypatch):
    monkeypatch.setattr(power_mod, "app_path", lambda: "/Applications/Ollama.app")
    client.app.state.llm.fail = "Ollama isn't reachable"

    async def boom(*a, **k):
        raise LLMError("Ollama isn't reachable")
    monkeypatch.setattr(client.app.state.llm, "version", boom, raising=False)
    s = client.get("/api/ai/status").json()
    assert s["reachable"] is False and s["idle"] is True and s["error"] is None and s["idle_minutes"] == 10
    client.patch("/api/settings/ai", json={"idle_stop": False})
    s = client.get("/api/ai/status").json()
    assert s["idle"] is False and s["error"]
    assert client.patch("/api/settings/ai", json={"idle_minutes": 0}).status_code == 422
