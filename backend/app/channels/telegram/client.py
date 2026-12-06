"""Minimal Telegram Bot API client.

The bot token is part of every request URL, so errors here never include the URL or the token.
"""

import asyncio
import json
import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)
API = "https://api.telegram.org"


class TelegramError(Exception):
    def __init__(self, message: str, status: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self._token = token
        self._http = httpx.AsyncClient(base_url=f"{API}/bot{token}", transport=transport,
                                       timeout=httpx.Timeout(45, connect=10))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def call(self, method: str, **params: Any) -> Any:
        body = {k: v for k, v in params.items() if v is not None}
        for attempt in range(3):
            try:
                r = await self._http.post(f"/{method}", json=body)
            except httpx.TransportError:  # connection dropped, timed out, reset… (retried)
                if attempt == 2:
                    raise TelegramError("Couldn't reach Telegram. Check the internet connection.")
                await asyncio.sleep(2 * (attempt + 1))
                continue
            try:
                data = r.json()
            except ValueError:
                raise TelegramError(f"Unexpected reply from Telegram ({r.status_code})", r.status_code)
            if data.get("ok"):
                return data.get("result")
            retry = (data.get("parameters") or {}).get("retry_after")
            if r.status_code == 429 and retry and attempt < 2:
                await asyncio.sleep(min(float(retry), 30))
                continue
            desc = data.get("description", "error")
            if r.status_code == 401:
                raise TelegramError("Telegram rejected the bot token. Check it in Settings → Telegram.", 401)
            if r.status_code == 409:
                raise TelegramError("Another program is already receiving this bot's messages (or a webhook is set). "
                                    "Stop the other one, then try again.", 409)
            raise TelegramError(f"Telegram: {desc}", r.status_code, retry)
        raise TelegramError("Telegram is busy; try again shortly.", 429)

    # convenience wrappers
    async def get_me(self) -> dict:
        return await self.call("getMe")

    async def download(self, file_id: str, limit: int = 20_000_000) -> tuple[bytes, str]:
        """A file a user sent (bots may download up to 20 MB). Returns (bytes, telegram file path)."""
        info = await self.call("getFile", file_id=file_id)
        path = info.get("file_path") or ""
        if (info.get("file_size") or 0) > limit:
            raise TelegramError("That file is larger than Telegram lets bots download (20 MB).", 413)
        r = await self._http.get(f"{API}/file/bot{self._token}/{path}")
        if r.status_code != 200:
            raise TelegramError("Couldn't download the file from Telegram.", r.status_code)
        return r.content, path

    async def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        return await self.call("getUpdates", offset=offset, timeout=timeout,
                               allowed_updates=["message", "callback_query", "my_chat_member"])

    async def send(self, chat_id: int, text: str, buttons: list[list[dict]] | None = None, html: bool = True,
                   reply_to: int | None = None) -> dict:
        return await self.call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML" if html else None,
                               link_preview_options={"is_disabled": True},
                               reply_parameters={"message_id": reply_to, "allow_sending_without_reply": True}
                               if reply_to else None,
                               reply_markup={"inline_keyboard": buttons} if buttons else None)

    async def send_photo(self, chat_id: int, png: bytes, caption: str | None = None,
                         reply_to: int | None = None) -> dict:
        """A picture (PNG bytes, uploaded). Caption: Telegram HTML, at most 1024 characters."""
        data = {"chat_id": str(chat_id)}
        if caption:
            data.update(caption=caption[:1024], parse_mode="HTML")
        if reply_to:
            data["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
        for attempt in range(2):
            try:
                r = await self._http.post("/sendPhoto", data=data, files={"photo": ("proto_1.png", png, "image/png")})
                body = r.json()
            except (httpx.TransportError, ValueError):
                if attempt == 1:
                    raise TelegramError("Couldn't send the picture to Telegram.")
                await asyncio.sleep(2)
                continue
            if body.get("ok"):
                return body.get("result")
            raise TelegramError(f"Telegram: {body.get('description', 'error')}", r.status_code)
        raise TelegramError("Couldn't send the picture to Telegram.")

    async def edit(self, chat_id: int, message_id: int, text: str, buttons: list[list[dict]] | None = None) -> None:
        await self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text, parse_mode="HTML",
                        reply_markup={"inline_keyboard": buttons} if buttons else None)

    async def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        await self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)

    async def typing(self, chat_id: int) -> None:
        try:
            await self.call("sendChatAction", chat_id=chat_id, action="typing")
        except TelegramError:
            pass
