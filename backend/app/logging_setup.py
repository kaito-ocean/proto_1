"""Logging: request path, status and timing only — never message content, notes or secrets."""

import logging
import logging.handlers
from pathlib import Path


def setup_logging(log_dir: Path, dev: bool) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(log_dir / "backend.log", maxBytes=2_000_000, backupCount=3)
    file_handler.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers[:] = [file_handler, console]
    root.setLevel(logging.DEBUG if dev else logging.INFO)
    # These log full URLs (query strings can contain search text) or low-level HTTP chatter.
    # Our own middleware logs method, path, status and timing instead.
    # (httpx2 comes with huggingface-hub, used to fetch Whisper models; it logs full URLs incl. tokens at INFO)
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "huggingface_hub", "faster_whisper", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
