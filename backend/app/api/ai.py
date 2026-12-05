from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services import settings as settings_svc
from app.services.settings import _load, _save
from app.services.llm import power as power_svc
from app.services.llm.base import LLMError, ModelOptions

import json
import os
from pathlib import Path
from urllib.parse import urlparse

router = APIRouter(prefix="/ai", tags=["ai"])
MODELS_CACHE = "ai_models_cache"


@router.get("/status")
async def status(request: Request, db: Session = Depends(get_db)):
    """Is Ollama reachable, and is the selected model installed?"""
    ai = settings_svc.get_ai(db, request.app.state.config)
    llm = request.app.state.llm
    try:
        version = await llm.version(ai.ollama_url)
        names = [m["name"] for m in await llm.list_models(ai.ollama_url)]
    except LLMError as e:
        # Idle mode: Ollama is off on purpose and starts by itself when something needs it.
        idle = ai.idle_stop and power_svc.is_local(ai.ollama_url) and bool(power_svc.app_path() or power_svc.cli_path())
        return {"reachable": False, "model": ai.model, "model_available": False, "idle": idle,
                "idle_stop": ai.idle_stop, "idle_minutes": ai.idle_minutes,
                "error": None if idle else str(e)}
    available = ai.model in names or f"{ai.model}:latest" in names
    loaded_fn = getattr(llm, "loaded", None)
    try:
        loaded = await loaded_fn(ai.ollama_url) if loaded_fn else []
    except LLMError:
        loaded = []
    return {
        "reachable": True, "version": version, "model": ai.model, "model_available": available, "loaded": loaded,
        "idle": False, "idle_stop": ai.idle_stop, "idle_minutes": ai.idle_minutes,
        "idle_stops_in_seconds": _stops_in(llm, ai),
        "error": None if available else
        f"Model '{ai.model}' isn't installed. Pick one of: {', '.join(names) or '(none installed)'}",
    }


def _stops_in(llm, ai) -> int | None:
    """Seconds until idle mode quits Ollama (None if idle mode is off, it's busy, or it isn't on this Mac)."""
    power = getattr(llm, "power", None)
    if power is None or not ai.idle_stop or power.active or not power_svc.is_local(ai.ollama_url):
        return None
    return max(0, int(ai.idle_minutes * 60 - power.idle_seconds()))


@router.get("/models")
async def models(request: Request, db: Session = Depends(get_db)):
    ai = settings_svc.get_ai(db, request.app.state.config)
    try:
        models = await request.app.state.llm.list_models(ai.ollama_url)
    except LLMError as e:
        # Ollama is off: answer with the models it had last time, so a model can still be chosen before starting.
        cached = _load(db, MODELS_CACHE).get("models") or _installed_on_disk(ai.ollama_url)
        if cached:
            return cached
        raise HTTPException(503, str(e))
    if _load(db, MODELS_CACHE).get("models") != models:
        _save(db, MODELS_CACHE, {"models": models})
    return models


@router.post("/load")
async def load(request: Request, db: Session = Depends(get_db)):
    """Load the chosen model into memory (used right after starting Ollama from the dashboard)."""
    ai = settings_svc.get_ai(db, request.app.state.config)
    loader = getattr(request.app.state.llm, "load", None)
    if loader is not None:
        try:
            await loader(ai.ollama_url, ai.model, ModelOptions.keep_alive)
        except LLMError as e:
            raise HTTPException(503, str(e))
    return await status(request, db)


def _installed_on_disk(base_url: str, root: Path | None = None) -> list[dict]:
    """Models in Ollama's local model folder (read-only), for when Ollama is off and nothing is remembered yet.
    Only for an Ollama on this Mac."""
    if urlparse(base_url).hostname not in ("127.0.0.1", "localhost", "::1"):
        return []
    root = root or Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    lib = root / "manifests" / "registry.ollama.ai" / "library"
    out = []
    try:
        for tag_file in sorted(lib.glob("*/*")):
            try:
                manifest = json.loads(tag_file.read_text())
            except (OSError, ValueError):
                continue
            name = f"{tag_file.parent.name}:{tag_file.name}"
            size = sum(int(layer.get("size") or 0) for layer in manifest.get("layers", []))
            out.append({"name": name, "size_bytes": size or None, "parameter_size": None,
                        "chat": "embed" not in name.lower()})
    except OSError:
        return []
    return out
