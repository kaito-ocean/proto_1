"""Telegram bot connection (local Mac-app API only). The bot token arrives from the Keychain on app start and
lives in memory only; responses never include it."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.channels.telegram.bot import TelegramBot, _set_state
from app.channels.telegram.client import TelegramError

router = APIRouter(prefix="/telegram", tags=["telegram"])


def _bot(request: Request) -> TelegramBot:
    return request.app.state.telegram


class TokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200, pattern=r"^\d+:[A-Za-z0-9_-]+$")
    validate_token: bool = True


class PauseIn(BaseModel):
    paused: bool


@router.get("/status")
def status(request: Request):
    return _bot(request).status()


@router.put("/token")
async def set_token(data: TokenIn, request: Request):
    try:
        return await _bot(request).set_token(data.token, validate=data.validate_token)
    except TelegramError as e:
        raise HTTPException(422, "Telegram didn't accept that token. Copy it again from @BotFather."
                            if e.status == 401 else str(e))


@router.delete("/token")
async def clear_token(request: Request):
    return await _bot(request).set_token(None)


@router.put("/pause")
def pause(data: PauseIn, request: Request):
    _set_state(paused=data.paused)
    return _bot(request).status()
