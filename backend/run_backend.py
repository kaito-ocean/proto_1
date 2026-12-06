"""Entry point for the packaged (PyInstaller) backend and for development.

Development (set by the Mac app in Debug builds): PROTO_1_RELOAD=1 restarts the server
when Python files change.
"""

import os

import uvicorn

from app.config import get_config
from app.watchdog import start_parent_watchdog


def main() -> None:
    cfg = get_config()
    # Watch the Mac app from this (top-level) process too, so that in reload mode the
    # reloader process also exits if the app is force-quit or crashes.
    if cfg.parent_pid:
        start_parent_watchdog(cfg.parent_pid)
    common = dict(host=cfg.host, port=cfg.port, log_config=None, timeout_graceful_shutdown=5)
    if os.environ.get("PROTO_1_RELOAD") == "1":
        uvicorn.run("app.main:create_app", factory=True, reload=True, reload_dirs=["app"], **common)
    else:
        from app.main import create_app
        uvicorn.run(create_app(cfg), **common)


if __name__ == "__main__":
    # In the packaged app, libraries used for lecture transcription may start helper processes; without this
    # each helper would re-run this file and try to start a second server.
    import multiprocessing
    multiprocessing.freeze_support()
    main()
