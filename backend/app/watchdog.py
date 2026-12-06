"""Exit when the Mac app disappears, so a crashed app never leaves an orphan backend.

Two signals mean "orphaned":
- the app's process (PROTO_1_PARENT_PID) no longer exists, or
- our own parent process changed (it died and we were re-parented to launchd).
"""

import logging
import os
import signal
import threading
import time

log = logging.getLogger(__name__)
_started = False


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0 = "does this process exist?"
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_parent_watchdog(parent_pid: int, interval: float = 1.0) -> None:
    global _started
    if _started:  # main process and lifespan may both call this
        return
    _started = True
    original_ppid = os.getppid()

    def run():
        while True:
            time.sleep(interval)
            if not _alive(parent_pid) or os.getppid() != original_ppid:
                log.warning("Parent process is gone; shutting down")
                os.kill(os.getpid(), signal.SIGTERM)  # triggers uvicorn's graceful shutdown
                time.sleep(10)
                os._exit(1)  # graceful shutdown hung; don't linger

    threading.Thread(target=run, name="parent-watchdog", daemon=True).start()
