"""Telegram, through its Bot API.

The deployment's bot is ``TELEGRAM_BOT_TOKEN``; Telegram posts its updates
to ``/telegram/webhook`` with ``TELEGRAM_WEBHOOK_SECRET`` in
``X-Telegram-Bot-Api-Secret-Token``. A user's own bot (its token in their
vault as ``TELEGRAM_BOT_TOKEN``) posts to ``/telegram/webhook/<bot id>``
with a secret derived from the deployment's for that bot, so neither the
token nor the secret is ever in a URL. Only private chats are answered.
``TELEGRAM_API_BASE`` points the client at a stand-in for the Bot API, for
tests.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
from typing import Any

import httpx

from src.packs.channels.apps import DEPLOYMENT, Bot, Inbound, InboundFile, SendFailed
from src.packs.channels.apps import telegram_format as fmt
from src.packs.channels.config import matches

logger = logging.getLogger(__name__)

_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
_UPLOAD_TIMEOUT = httpx.Timeout(90.0, connect=5.0)

#: Photos Telegram shows as photos; any other file goes as a document.
_PHOTO_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
_PHOTO_MAX = 10 * 1024 * 1024
#: What the Bot API lets a bot download.
_DOWNLOAD_MAX = 20 * 1024 * 1024
#: The longest wait a rate limit may ask for before a send gives up.
_RETRY_AFTER_MAX = 10


class Telegram:
    name = "telegram"
    label = "Telegram"
    text_limit = fmt.LIMIT
    file_limit = 20 * 1024 * 1024
    vault_secret = "TELEGRAM_BOT_TOKEN"
    reply_window = None

    def __init__(self) -> None:
        # Execution context only: bot handles asked once per process.
        self._usernames: dict[str, str] = {}
        self._client: httpx.AsyncClient | None = None

    # -- configuration ----------------------------------------------------

    @staticmethod
    def _secret() -> str:
        return os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()

    @staticmethod
    def _base() -> str:
        return (
            os.getenv("TELEGRAM_API_BASE", "").strip() or "https://api.telegram.org"
        ).rstrip("/")

    def configured(self) -> bool:
        # Every webhook is checked against this secret or one derived from it.
        return bool(self._secret())

    def deployment_bot(self) -> Bot | None:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if not token or not self.configured():
            return None
        username = os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@") or None
        return Bot(DEPLOYMENT, token, self._secret(), username)

    @staticmethod
    def bot_id(token: str) -> str:
        """A token's bot id, the number before its colon: public, unlike the token."""
        head = token.strip().split(":", 1)[0]
        if not head.isdigit():
            raise SendFailed(
                "That isn't a Telegram bot token: it starts with the bot's number and a colon."
            )
        return head

    def user_bot(self, token: str) -> Bot:
        bot_id = self.bot_id(token)
        secret = hmac.new(
            self._secret().encode(), f"telegram:{bot_id}".encode(), hashlib.sha256
        ).hexdigest()
        return Bot(bot_id, token.strip(), secret)

    def webhook_ok(self, bot: Bot, headers: dict[str, str], body: bytes = b"") -> bool:
        return matches(headers.get("x-telegram-bot-api-secret-token"), bot.secret)

    # -- inbound ----------------------------------------------------------

    def updates(self, payload: dict) -> list[dict]:
        return [payload]

    def update_id(self, payload: dict) -> str | None:
        value = payload.get("update_id")
        return (
            str(value)
            if isinstance(value, int) and not isinstance(value, bool)
            else None
        )

    def parse(self, payload: dict) -> Inbound | None:
        message = payload.get("message")
        if not isinstance(message, dict):
            return None
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        if (
            not isinstance(chat, dict)
            or not isinstance(sender, dict)
            or "id" not in sender
        ):
            return None
        if sender.get("is_bot"):
            return None
        text = message.get("text") or message.get("caption") or ""
        files: list[InboundFile] = []
        document = message.get("document")
        if isinstance(document, dict) and document.get("file_id"):
            files.append(
                InboundFile(
                    ref=str(document["file_id"]),
                    name=str(document.get("file_name") or "file"),
                    mime=str(document.get("mime_type") or "application/octet-stream"),
                    size=document.get("file_size"),
                )
            )
        photos = message.get("photo")
        if isinstance(photos, list) and photos:
            largest = max(
                (p for p in photos if isinstance(p, dict) and p.get("file_id")),
                key=lambda p: (
                    p.get("file_size") or p.get("width", 0) * p.get("height", 0)
                ),
                default=None,
            )
            if largest is not None:
                files.append(
                    InboundFile(
                        ref=str(largest["file_id"]),
                        name=f"photo_{message.get('message_id', 'telegram')}.jpg",
                        mime="image/jpeg",
                        size=largest.get("file_size"),
                    )
                )
        names = [sender.get("first_name"), sender.get("last_name")]
        return Inbound(
            update_id=str(payload.get("update_id")),
            chat_id=str(chat.get("id")),
            direct=chat.get("type") == "private",
            sender_id=str(sender["id"]),
            username=sender.get("username"),
            display_name=" ".join(n for n in names if n) or None,
            text=str(text),
            files=tuple(files),
            message_id=str(message["message_id"]) if "message_id" in message else None,
        )

    # -- the Bot API --------------------------------------------------------

    def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(follow_redirects=False)
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    async def call(
        self,
        bot: Bot,
        method: str,
        data: dict[str, Any] | None = None,
        *,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> Any:
        """One Bot API call's ``result``. A rate limit is waited out once,
        when it asks for a short wait. Raises ``SendFailed``; the token never
        reaches a log or a message."""
        url = f"{self._base()}/bot{bot.token}/{method}"
        for attempt in range(2):
            try:
                if files:
                    response = await self._http().post(
                        url,
                        data={k: str(v) for k, v in (data or {}).items()},
                        files=files,
                        timeout=_UPLOAD_TIMEOUT,
                    )
                else:
                    response = await self._http().post(
                        url, json=data or {}, timeout=_TIMEOUT
                    )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
                raise SendFailed("Telegram could not be reached.") from _scrubbed(e)
            except httpx.HTTPError as e:
                raise SendFailed(
                    "The connection to Telegram broke.", unknown=True
                ) from _scrubbed(e)
            try:
                body = response.json()
            except ValueError:
                body = {}
            if body.get("ok") is True:
                return body.get("result")
            retry_after = (body.get("parameters") or {}).get("retry_after")
            if (
                response.status_code == 429
                and attempt == 0
                and isinstance(retry_after, int)
                and retry_after <= _RETRY_AFTER_MAX
            ):
                await asyncio.sleep(retry_after)
                continue
            description = str(body.get("description") or f"HTTP {response.status_code}")
            logger.warning("[channels] Telegram %s refused: %s", method, description)
            raise SendFailed(
                f"Telegram refused it: {description}",
                unknown=response.status_code >= 500,
            )
        raise SendFailed("Telegram kept asking to slow down.")

    # -- outbound -------------------------------------------------------------

    async def send_text(self, bot: Bot, chat_id: str, text: str) -> list[str]:
        ids: list[str] = []
        for part in fmt.split(text, self.text_limit):
            try:
                result = await self.call(
                    bot,
                    "sendMessage",
                    {
                        "chat_id": chat_id,
                        "text": fmt.to_html(part),
                        "parse_mode": "HTML",
                    },
                )
            except SendFailed as e:
                if e.unknown or "parse" not in e.message.lower():
                    raise
                # The markup was refused: the part goes as written.
                result = await self.call(
                    bot, "sendMessage", {"chat_id": chat_id, "text": part}
                )
            ids.append(str((result or {}).get("message_id", "")))
        return ids

    async def send_file(
        self, bot: Bot, chat_id: str, name: str, data: bytes, mime: str
    ) -> str:
        if mime in _PHOTO_TYPES and len(data) <= _PHOTO_MAX:
            try:
                result = await self.call(
                    bot,
                    "sendPhoto",
                    {"chat_id": chat_id},
                    files={"photo": (name, data, mime)},
                )
                return str((result or {}).get("message_id", ""))
            except SendFailed as e:
                if e.unknown:
                    raise
                # A photo Telegram won't show (its size or shape) goes as a file.
        result = await self.call(
            bot,
            "sendDocument",
            {"chat_id": chat_id},
            files={"document": (name, data, mime)},
        )
        return str((result or {}).get("message_id", ""))

    async def fetch(self, bot: Bot, file: InboundFile) -> bytes:
        if file.size and file.size > _DOWNLOAD_MAX:
            raise SendFailed(
                f"{file.name} is larger than the 20 MB a bot can download."
            )
        info = await self.call(bot, "getFile", {"file_id": file.ref})
        path = (info or {}).get("file_path")
        if not path:
            raise SendFailed(f"Telegram gave no way to download {file.name}.")
        try:
            response = await self._http().get(
                f"{self._base()}/file/bot{bot.token}/{path}", timeout=_UPLOAD_TIMEOUT
            )
        except httpx.HTTPError as e:
            raise SendFailed(
                f"{file.name} could not be downloaded from Telegram."
            ) from _scrubbed(e)
        if response.status_code != 200:
            raise SendFailed(f"{file.name} could not be downloaded from Telegram.")
        return response.content

    async def send_notice(self, bot: Bot, chat_id: str) -> str:
        raise SendFailed("Telegram has no reply window to notify past.")

    async def typing(self, bot: Bot, chat_id: str) -> None:
        try:
            await self.call(
                bot, "sendChatAction", {"chat_id": chat_id, "action": "typing"}
            )
        except SendFailed:
            pass

    async def username(self, bot: Bot) -> str:
        if bot.username:
            return bot.username
        key = bot.id or "deployment"
        if key not in self._usernames:
            me = await self.call(bot, "getMe")
            name = str((me or {}).get("username") or "")
            if not name:
                raise SendFailed("The bot's username is unknown.")
            self._usernames[key] = name
        return self._usernames[key]

    def link_url(self, username: str, code: str) -> str:
        return f"https://t.me/{username}?start={code}"

    async def set_webhook(self, bot: Bot, url: str) -> None:
        await self.call(
            bot,
            "setWebhook",
            {"url": url, "secret_token": bot.secret, "allowed_updates": ["message"]},
        )

    async def drop_webhook(self, bot: Bot) -> None:
        await self.call(bot, "deleteWebhook", {})


def _scrubbed(error: Exception) -> Exception:
    """An httpx error without its request URL, which holds the token."""
    return RuntimeError(type(error).__name__)


TELEGRAM = Telegram()
