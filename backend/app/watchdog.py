"""Exit when the parent (Swift app) disappears, so a crashed app never leaves an orphan backend."""

import logging
import os
import signal
import threading
import time

log = logging.getLogger(__name__)


def _parent_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0 = "does this process exist?"
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    # Not comparing os.getppid(): in dev mode `uv run` sits between the app and Python.
    return True


def start_parent_watchdog(parent_pid: int, interval: float = 2.0) -> None:
    def run():
        while True:
            time.sleep(interval)
            if not _parent_alive(parent_pid):
                log.warning("Parent process %s is gone; shutting down", parent_pid)
                os.kill(os.getpid(), signal.SIGTERM)  # triggers uvicorn's graceful shutdown
                return

    threading.Thread(target=run, name="parent-watchdog", daemon=True).start()
