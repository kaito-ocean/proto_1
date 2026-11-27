"""Entry point for the packaged (PyInstaller) backend and for `uv run python run_backend.py`."""

import uvicorn

from app.config import get_config
from app.main import create_app

if __name__ == "__main__":
    cfg = get_config()
    # timeout_graceful_shutdown: on SIGTERM, give open requests (e.g. a streaming chat) 5 s to finish.
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_config=None, timeout_graceful_shutdown=5)
