"""Telegram bot connection (local Mac-app API only). The bot token arrives from the Keychain on app start and
lives in memory only; responses never include it."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.channels.telegram.bot import TelegramBot, _set_state
from app.channels.telegram.client import TelegramError
from app.db.session import SessionLocal
from app.security import rbac
from app.security.rbac import Principal
from app.services import group_messages

router = APIRouter(prefix="/telegram", tags=["telegram"])


def _bot(request: Request) -> TelegramBot:
    return request.app.state.telegram


class TokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200, pattern=r"^\d+:[A-Za-z0-9_-]+$")
    validate_token: bool = True


class EnabledIn(BaseModel):
    enabled: bool


@router.put("/enabled")
async def set_enabled(data: EnabledIn, request: Request):
    return await _bot(request).set_enabled(data.enabled)


class OwnerOnlyIn(BaseModel):
    owner_only: bool


@router.put("/owner-only")
async def set_owner_only(data: OwnerOnlyIn, request: Request):
    return await _bot(request).set_owner_only(data.owner_only)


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
    with SessionLocal() as db:
        counts = group_messages.counts(db)
    return [{"chat_id": int(k), "title": v.get("title"), "status": v.get("status"), "record": bool(v.get("record")),
             "stored_messages": counts.get(int(k), 0)} for k, v in TelegramBot._groups().items()]


class RecordIn(BaseModel):
    record: bool


@router.put("/groups/{chat_id}/record")
def set_record(chat_id: int, data: RecordIn, request: Request):
    g = TelegramBot._groups().get(str(chat_id))
    if g is None:
        raise HTTPException(404, "Unknown group")
    _bot(request)._save_group(chat_id, g["status"], record=data.record)
    if not data.record:
        with SessionLocal() as db:
            group_messages.forget_group(db, chat_id)  # turning it off also deletes what was kept
    return groups(request)


@router.post("/groups/{chat_id}/allow")
def allow_group(chat_id: int, request: Request):
    if str(chat_id) not in TelegramBot._groups():
        raise HTTPException(404, "Unknown group")
    _bot(request)._save_group(chat_id, "allowed", record=True)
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


class SharingIn(BaseModel):
    schedule: bool
    schedule_in_groups: bool | None = None
    schedule_everyone: bool | None = None


@router.get("/sharing")
def get_sharing():
    with SessionLocal() as db:
        return {"schedule": rbac.schedule_shared(db), "schedule_in_groups": rbac.schedule_in_groups(db),
                "schedule_everyone": rbac.schedule_public(db)}


@router.put("/sharing")
def set_sharing(data: SharingIn):
    with SessionLocal() as db:
        rbac.set_schedule_shared(db, data.schedule, data.schedule_in_groups, data.schedule_everyone)
        on = lambda b: "on" if b else "off"  # noqa: E731
        rbac.log_access(db, Principal.local_owner(),
                        f"admin:share_schedule:{on(data.schedule)}:groups_{on(rbac.schedule_in_groups(db))}"
                        f":everyone_{on(rbac.schedule_public(db))}", True,
                        "owner (Mac app)", rbac.Perm.OWNER_ADMIN)
    return get_sharing()
