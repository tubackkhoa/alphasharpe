"""WhatsApp, through the WhatsApp Business Cloud API.

The deployment's one business number is the bot: ``WHATSAPP_PHONE_NUMBER_ID``
sends with ``WHATSAPP_ACCESS_TOKEN``. Meta checks the webhook address with a
``GET`` carrying ``WHATSAPP_VERIFY_TOKEN`` (``verify``) and signs each ``POST``
with ``WHATSAPP_APP_SECRET`` in ``X-Hub-Signature-256``. Users can't bring a
number of their own.

A business may write freely only within 24 hours of the user's last message;
past that only a template Meta approved may go, here
``WHATSAPP_NOTICE_TEMPLATE`` (``name`` or ``name:language``, with no
variables), which tells the user an update waits for their reply.
``WHATSAPP_API_BASE`` points the client at a stand-in for the Graph API, for
tests.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import mimetypes
import os
import re
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

from src.packs.channels.apps import DEPLOYMENT, Bot, Inbound, InboundFile, SendFailed
from src.packs.channels.apps import whatsapp_format as fmt
from src.packs.channels.config import matches

logger = logging.getLogger(__name__)

_DEFAULT_BASE = "https://graph.facebook.com/v23.0"
_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
_UPLOAD_TIMEOUT = httpx.Timeout(90.0, connect=5.0)

#: Images WhatsApp shows as images, and how large; anything else goes as a document.
_IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})
_IMAGE_MAX = 5 * 1024 * 1024
#: A file the user sent, as large as a turn takes one.
_DOWNLOAD_MAX = 20 * 1024 * 1024
#: The kinds of message that carry a file.
_MEDIA = ("image", "document", "audio", "video", "sticker")
#: Graph API codes that mean slow down.
_RATE_LIMITS = frozenset({4, 80007, 130429, 131056})
#: Where Meta serves the files users send.
_MEDIA_HOSTS = (".fbsbx.com", ".facebook.com", ".whatsapp.net")
#: A link code alone, as the link the app shows fills it in: the gateway's
#: codes are 24 random bytes, URL-safe.
_LINK_CODE = re.compile(r"^[A-Za-z0-9_-]{32}$")


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


class WhatsApp:
    name = "whatsapp"
    label = "WhatsApp"
    text_limit = fmt.LIMIT
    file_limit = 100 * 1024 * 1024
    vault_secret = ""
    reply_window = timedelta(hours=24)

    def __init__(self) -> None:
        # Execution context only: the number's handle, asked once per process.
        self._numbers: dict[str, str] = {}
        self._client: httpx.AsyncClient | None = None

    # -- configuration ----------------------------------------------------

    @staticmethod
    def _base() -> str:
        return (_env("WHATSAPP_API_BASE") or _DEFAULT_BASE).rstrip("/")

    @staticmethod
    def _number_id() -> str:
        return _env("WHATSAPP_PHONE_NUMBER_ID")

    def configured(self) -> bool:
        return all(
            _env(name)
            for name in (
                "WHATSAPP_ACCESS_TOKEN",
                "WHATSAPP_PHONE_NUMBER_ID",
                "WHATSAPP_APP_SECRET",
                "WHATSAPP_VERIFY_TOKEN",
            )
        )

    def deployment_bot(self) -> Bot | None:
        if not self.configured():
            return None
        return Bot(
            DEPLOYMENT, _env("WHATSAPP_ACCESS_TOKEN"), _env("WHATSAPP_APP_SECRET")
        )

    def user_bot(self, token: str) -> Bot:
        raise SendFailed("WhatsApp runs on this server's number only.")

    def verify(self, params: dict[str, str]) -> str | None:
        """The challenge to echo when Meta checks the webhook address with
        the verify token; None to refuse."""
        if params.get("hub.mode") != "subscribe" or not self.configured():
            return None
        if not matches(params.get("hub.verify_token"), _env("WHATSAPP_VERIFY_TOKEN")):
            return None
        return params.get("hub.challenge") or None

    def webhook_ok(self, bot: Bot, headers: dict[str, str], body: bytes = b"") -> bool:
        signature = headers.get("x-hub-signature-256") or ""
        if not bot.secret or not signature.startswith("sha256="):
            return False
        expected = hmac.new(bot.secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature[7:].lower(), expected)

    # -- inbound ----------------------------------------------------------

    def updates(self, payload: dict) -> list[dict]:
        """Each message to this number, with the sender's profile. Delivery
        statuses are not updates; a failed one is logged."""
        out: list[dict] = []
        number_id = self._number_id()
        for entry in payload.get("entry") or []:
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes") or []:
                value = change.get("value") if isinstance(change, dict) else None
                if not isinstance(value, dict) or change.get("field") != "messages":
                    continue
                if (value.get("metadata") or {}).get("phone_number_id") != number_id:
                    continue
                contacts = {
                    c.get("wa_id"): c
                    for c in value.get("contacts") or []
                    if isinstance(c, dict)
                }
                for message in value.get("messages") or []:
                    if isinstance(message, dict):
                        out.append(
                            {
                                "message": message,
                                "contact": contacts.get(message.get("from")) or {},
                            }
                        )
                for status in value.get("statuses") or []:
                    if isinstance(status, dict) and status.get("status") == "failed":
                        errors = status.get("errors") or [{}]
                        logger.warning(
                            "[channels] WhatsApp did not deliver %s: %s %s",
                            status.get("id"),
                            errors[0].get("code"),
                            errors[0].get("title"),
                        )
        return out

    def update_id(self, payload: dict) -> str | None:
        value = (payload.get("message") or {}).get("id")
        return value if isinstance(value, str) and value else None

    def parse(self, payload: dict) -> Inbound | None:
        message = payload.get("message")
        if not isinstance(message, dict) or not message.get("from"):
            return None
        kind = message.get("type")
        if kind == "reaction":
            return None
        text = ""
        files: list[InboundFile] = []
        if kind == "text":
            text = str((message.get("text") or {}).get("body") or "")
        elif kind in _MEDIA and isinstance(message.get(kind), dict):
            media = message[kind]
            text = str(media.get("caption") or "")
            if media.get("id"):
                mime = str(media.get("mime_type") or "application/octet-stream")
                mime = mime.split(";", 1)[0].strip()
                files.append(
                    InboundFile(
                        ref=str(media["id"]),
                        name=str(
                            media.get("filename") or _file_name(kind, mime, message)
                        ),
                        mime=mime,
                    )
                )
        elif kind == "location" and isinstance(message.get("location"), dict):
            place = message["location"]
            where = ", ".join(
                str(place[k]) for k in ("name", "address") if place.get(k)
            )
            text = f"Location: {place.get('latitude')}, {place.get('longitude')}" + (
                f" ({where})" if where else ""
            )
        # A tap on a template's button, or any other kind, carries no words:
        # it still counts as the user writing, which reopens the window.
        if _LINK_CODE.match(text.strip()):
            text = f"/start {text.strip()}"
        sender = str(message["from"])
        name = ((payload.get("contact") or {}).get("profile") or {}).get("name")
        return Inbound(
            update_id=str(message.get("id")),
            chat_id=sender,
            direct=True,
            sender_id=sender,
            username=None,
            display_name=str(name) if name else f"+{sender}",
            text=text,
            files=tuple(files),
            message_id=str(message.get("id")),
        )

    # -- the Graph API ------------------------------------------------------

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
        path: str,
        *,
        json: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """One Graph API call's body. A rate limit is waited out once.
        Raises ``SendFailed``; the token never reaches a log or a message."""
        headers = {"Authorization": f"Bearer {bot.token}"}
        for attempt in range(2):
            try:
                response = await self._http().request(
                    method,
                    f"{self._base()}/{path}",
                    headers=headers,
                    json=json,
                    data=data,
                    files=files,
                    params=params,
                    timeout=_UPLOAD_TIMEOUT if files else _TIMEOUT,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
                raise SendFailed("WhatsApp could not be reached.") from _scrubbed(e)
            except httpx.HTTPError as e:
                raise SendFailed(
                    "The connection to WhatsApp broke.", unknown=True
                ) from _scrubbed(e)
            try:
                body = response.json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            if response.status_code < 400 and "error" not in body:
                return body
            error = body.get("error") if isinstance(body.get("error"), dict) else {}
            if attempt == 0 and (
                response.status_code == 429 or error.get("code") in _RATE_LIMITS
            ):
                await asyncio.sleep(2)
                continue
            details = (error.get("error_data") or {}).get("details")
            description = str(
                details or error.get("message") or f"HTTP {response.status_code}"
            )
            logger.warning(
                "[channels] WhatsApp %s refused (%s): %s",
                path.rsplit("/", 1)[-1],
                error.get("code"),
                description,
            )
            raise SendFailed(
                f"WhatsApp refused it: {description}",
                unknown=response.status_code >= 500,
            )
        raise SendFailed("WhatsApp kept asking to slow down.")

    async def _message(self, bot: Bot, chat_id: str, kind: str, content: dict) -> str:
        result = await self.call(
            bot,
            "POST",
            f"{self._number_id()}/messages",
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": chat_id,
                "type": kind,
                kind: content,
            },
        )
        messages = result.get("messages") or [{}]
        return str(messages[0].get("id") or "")

    # -- outbound -------------------------------------------------------------

    async def send_text(self, bot: Bot, chat_id: str, text: str) -> list[str]:
        return [
            await self._message(bot, chat_id, "text", {"body": part})
            for part in fmt.split(fmt.to_whatsapp(text), self.text_limit)
        ]

    async def send_file(
        self, bot: Bot, chat_id: str, name: str, data: bytes, mime: str
    ) -> str:
        image = mime in _IMAGE_TYPES and len(data) <= _IMAGE_MAX
        # WhatsApp takes text documents only as text/plain; the name keeps
        # what they are (a CSV, markdown).
        upload = (
            "text/plain"
            if mime.startswith("text/")
            or mime in ("application/json", "application/x-yaml")
            else mime
        )
        uploaded = await self.call(
            bot,
            "POST",
            f"{self._number_id()}/media",
            data={"messaging_product": "whatsapp", "type": upload},
            files={"file": (name, data, upload)},
        )
        media_id = uploaded.get("id")
        if not media_id:
            raise SendFailed(f"WhatsApp did not take {name}.")
        if image:
            return await self._message(bot, chat_id, "image", {"id": media_id})
        return await self._message(
            bot, chat_id, "document", {"id": media_id, "filename": name}
        )

    async def send_notice(self, bot: Bot, chat_id: str) -> str:
        template = _env("WHATSAPP_NOTICE_TEMPLATE")
        if not template:
            raise SendFailed("No notice template is set (WHATSAPP_NOTICE_TEMPLATE).")
        name, _, language = template.partition(":")
        return await self._message(
            bot,
            chat_id,
            "template",
            {"name": name.strip(), "language": {"code": language.strip() or "en_US"}},
        )

    async def fetch(self, bot: Bot, file: InboundFile) -> bytes:
        info = await self.call(bot, "GET", file.ref)
        size = info.get("file_size")
        if isinstance(size, int) and size > _DOWNLOAD_MAX:
            raise SendFailed(f"{file.name} is larger than the 20 MB a message takes.")
        url = str(info.get("url") or "")
        if not self._media_host(url):
            raise SendFailed(f"WhatsApp gave no way to download {file.name}.")
        try:
            response = await self._http().get(
                url,
                headers={"Authorization": f"Bearer {bot.token}"},
                timeout=_UPLOAD_TIMEOUT,
            )
        except httpx.HTTPError as e:
            raise SendFailed(
                f"{file.name} could not be downloaded from WhatsApp."
            ) from _scrubbed(e)
        if response.status_code != 200 or len(response.content) > _DOWNLOAD_MAX:
            raise SendFailed(f"{file.name} could not be downloaded from WhatsApp.")
        return response.content

    def _media_host(self, url: str) -> bool:
        """Whether ``url`` is Meta's, so the token may go with it."""
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if host and host == urlsplit(self._base()).hostname:
            return True
        return parts.scheme == "https" and host.endswith(_MEDIA_HOSTS)

    async def typing(self, bot: Bot, chat_id: str) -> None:
        # The Cloud API's typing indicator names a message, not a chat.
        return None

    async def username(self, bot: Bot) -> str:
        """The business number's digits, which ``wa.me`` links name."""
        number_id = self._number_id()
        if number_id not in self._numbers:
            info = await self.call(
                bot, "GET", number_id, params={"fields": "display_phone_number"}
            )
            digits = re.sub(r"\D", "", str(info.get("display_phone_number") or ""))
            if not digits:
                raise SendFailed("The WhatsApp number is unknown.")
            self._numbers[number_id] = digits
        return self._numbers[number_id]

    def link_url(self, username: str, code: str) -> str:
        return f"https://wa.me/{username}?text={code}"

    async def set_webhook(self, bot: Bot, url: str) -> None:
        raise SendFailed("WhatsApp's webhook is set in Meta's app dashboard.")

    async def drop_webhook(self, bot: Bot) -> None:
        raise SendFailed("WhatsApp's webhook is set in Meta's app dashboard.")


def _file_name(kind: str, mime: str, message: dict) -> str:
    extension = mimetypes.guess_extension(mime) or ""
    if mime == "audio/ogg":
        extension = ".ogg"
    tail = re.sub(r"[^A-Za-z0-9]", "", str(message.get("id") or ""))[-8:]
    return f"{kind}_{tail or 'whatsapp'}{extension}"


def _scrubbed(error: Exception) -> Exception:
    """An httpx error without its request."""
    return RuntimeError(type(error).__name__)


WHATSAPP = WhatsApp()
