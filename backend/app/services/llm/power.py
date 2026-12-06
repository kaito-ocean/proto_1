"""Idle mode for the local AI: quit Ollama when it hasn't been used for a while, start it again when needed.

- Every real use of the AI (a chat reply, a Telegram message, a scheduled Agent task, insights, note search…)
  goes through `wake()` first: if Ollama isn't running on this Mac, it's started in the background (Ollama.app,
  or `ollama serve` if only the command-line tool is installed) and we wait until it answers.
- The background loop calls `check_idle()` every minute: when idle mode is on, nothing is using the AI right now,
  and the last use was `idle_minutes` ago or more, Ollama is quit completely (app, server and model runners),
  freeing all its memory.
- Status checks (is Ollama reachable? which models?) never start it, so the Dashboard can show "Idle".
- Only an Ollama on this Mac (127.0.0.1 / localhost) is started or stopped; a remote one is left alone.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.services.llm.base import LLMError

log = logging.getLogger("proto_1")

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
START_TIMEOUT = 45.0
# Processes that make up a running Ollama: the menu-bar app, its server and the per-model runners.
PROCESS_PATTERNS = ("Ollama.app/Contents/MacOS/Ollama", "ollama serve", "ollama runner")


def is_local(base_url: str) -> bool:
    return (urlparse(base_url).hostname or "") in LOCAL_HOSTS


def app_path() -> Path | None:
    for p in (Path("/Applications/Ollama.app"), Path.home() / "Applications" / "Ollama.app"):
        if p.exists():
            return p
    return None


def cli_path() -> str | None:
    for p in ("/usr/local/bin/ollama", "/opt/homebrew/bin/ollama", str(Path.home() / ".local/bin/ollama")):
        if os.access(p, os.X_OK):
            return p
    return None


class OllamaPower:
    def __init__(self) -> None:
        self.last_used = time.monotonic()   # backend start counts as a use: 10 idle minutes from launch
        self.active = 0                     # requests in progress right now
        self.stopped_by_idle = False        # we quit it (so the Dashboard says "Idle", not "not running")
        self._lock = asyncio.Lock()

    # ---- using the AI ----

    def touch(self) -> None:
        self.last_used = time.monotonic()

    @asynccontextmanager
    async def using(self, base_url: str):
        """Wrap one use of the AI: starts Ollama if needed and keeps idle mode from stopping it meanwhile."""
        self.active += 1
        self.touch()
        try:
            await self.wake(base_url)
            yield
        finally:
            self.active -= 1
            self.touch()

    async def wake(self, base_url: str) -> None:
        """Make sure Ollama answers; start it if it's on this Mac and not running. Raises LLMError if it can't."""
        self.touch()
        if not is_local(base_url) or await self._reachable(base_url):
            return
        async with self._lock:  # one start at a time (a Telegram message and a scheduled task at once)
            if await self._reachable(base_url):
                return
            log.info("Local AI: starting Ollama (it was idle or off)")
            self._start()
            deadline = time.monotonic() + START_TIMEOUT
            while time.monotonic() < deadline:
                await asyncio.sleep(0.5)
                if await self._reachable(base_url):
                    self.stopped_by_idle = False
                    self.touch()
                    return
        raise LLMError("Couldn't start the local AI (Ollama) automatically. Open the Ollama app, or check that "
                       "it's installed (ollama.com/download).")

    # ---- idle ----

    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_used

    async def check_idle(self, base_url: str, minutes: int, enabled: bool) -> bool:
        """Quit Ollama if idle mode is on and it hasn't been used for `minutes`. True if it was stopped."""
        if not enabled or not is_local(base_url) or self.active or self.idle_seconds() < minutes * 60:
            return False
        if self._lock.locked() or not self._pids():
            return False
        log.info("Local AI: idle for %d min, quitting Ollama (it starts again when needed)", minutes)
        await asyncio.to_thread(self.stop)
        self.stopped_by_idle = True
        return True

    # ---- processes ----

    async def _reachable(self, base_url: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=1.5) as c:
                r = await c.get(f"{base_url.rstrip('/')}/api/version")
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    def _start(self) -> None:
        app = app_path()
        if app is not None:
            # -g: don't bring it to the front; -j: launch hidden. Same as opening it from Finder, in the background.
            subprocess.run(["/usr/bin/open", "-g", "-j", "-a", str(app)], check=False, timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        cli = cli_path()
        if cli is None:
            raise LLMError("Ollama isn't installed. Download it from https://ollama.com/download.")
        subprocess.Popen([cli, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)  # outlives this request

    def _pids(self) -> list[int]:
        pids: set[int] = set()
        for pattern in PROCESS_PATTERNS:
            try:
                out = subprocess.run(["/usr/bin/pgrep", "-u", str(os.getuid()), "-f", pattern],
                                     capture_output=True, text=True, timeout=5).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            pids |= {int(p) for p in out.split() if p.strip().isdigit()}
        pids.discard(os.getpid())
        return sorted(pids)

    def stop(self) -> None:
        """Quit Ollama completely: ask politely (SIGTERM), then force anything still there after a few seconds."""
        for pid in self._pids():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        for _ in range(30):
            if not self._pids():
                return
            time.sleep(0.1)
        for pid in self._pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
