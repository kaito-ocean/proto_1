from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services import settings as settings_svc
from app.services.llm.base import LLMError

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/status")
async def status(request: Request, db: Session = Depends(get_db)):
    """Is Ollama reachable, and is the selected model installed?"""
    ai = settings_svc.get_ai(db, request.app.state.config)
    llm = request.app.state.llm
    try:
        version = await llm.version(ai.ollama_url)
        names = [m["name"] for m in await llm.list_models(ai.ollama_url)]
    except LLMError as e:
        return {"reachable": False, "model": ai.model, "model_available": False, "error": str(e)}
    available = ai.model in names or f"{ai.model}:latest" in names
    return {
        "reachable": True, "version": version, "model": ai.model, "model_available": available,
        "error": None if available else
        f"Model '{ai.model}' isn't installed. Pick one of: {', '.join(names) or '(none installed)'}",
    }


@router.get("/models")
async def models(request: Request, db: Session = Depends(get_db)):
    ai = settings_svc.get_ai(db, request.app.state.config)
    try:
        return await request.app.state.llm.list_models(ai.ollama_url)
    except LLMError as e:
        raise HTTPException(503, str(e))
