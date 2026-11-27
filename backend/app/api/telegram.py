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


@router.get("/groups")
def groups(request: Request):
    return [{"chat_id": int(k), "title": v.get("title"), "status": v.get("status")}
            for k, v in TelegramBot._groups().items()]


@router.post("/groups/{chat_id}/allow")
def allow_group(chat_id: int, request: Request):
    if str(chat_id) not in TelegramBot._groups():
        raise HTTPException(404, "Unknown group")
    _bot(request)._save_group(chat_id, "allowed")
    return groups(request)


@router.delete("/groups/{chat_id}")
async def leave_group(chat_id: int, request: Request):
    bot = _bot(request)
    bot._save_group(chat_id, None)
    if bot.client:
        try:
            await bot.client.call("leaveChat", chat_id=chat_id)
        except TelegramError:
            pass  # already gone
    return groups(request)
