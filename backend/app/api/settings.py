from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.settings import AISettingsPatch, GeneralSettingsPatch
from app.services import settings as svc

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("")
def get_settings(request: Request, db: Session = Depends(get_db)):
    cfg = request.app.state.config
    return {
        "ai": svc.get_ai(db, cfg),
        "general": svc.get_general(db),
        # Secrets are never returned — only whether one is configured.
        "notion": {"configured": request.app.state.notion.client is not None},
    }


@router.patch("/ai")
def patch_ai(patch: AISettingsPatch, request: Request, db: Session = Depends(get_db)):
    try:
        return svc.update_ai(db, request.app.state.config, patch.model_dump(exclude_unset=True))
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))


@router.patch("/general")
def patch_general(patch: GeneralSettingsPatch, db: Session = Depends(get_db)):
    try:
        return svc.update_general(db, patch.model_dump(exclude_unset=True))
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))


@router.get("/scheduling")
def get_scheduling(db: Session = Depends(get_db)):
    return svc.get_scheduling(db)


@router.patch("/scheduling")
def patch_scheduling(patch: dict, db: Session = Depends(get_db)):
    try:
        return svc.update_scheduling(db, patch)
    except ValidationError as e:
        raise HTTPException(422, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
