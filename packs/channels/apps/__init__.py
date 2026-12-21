"""The chat apps the gateway speaks, each behind one small interface.

The gateway core (linking, turns, sends, settings, automation delivery)
knows an app only through ``App``: how to read an inbound update, send text
and a file to a chat, fetch a file the user sent, and manage a bot. Every
call names the ``Bot`` it goes through: the deployment's, or one a user
brought, which ``bots`` looks up per link. Only direct chats are in scope,
so an app's one chat per user is its direct messages, addressed
``<app>:@me``.

An app may limit when a bot can write unasked (``reply_window``): past it
the gateway holds what it would send, posts the app's ``send_notice``, and
sends what it held when the user next writes (``window``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol

#: The id of the deployment's own bot, which has no row of its own.
DEPLOYMENT = ""


@dataclass(frozen=True)
class Bot:
    """One bot of an app: its id (``DEPLOYMENT`` for the deployment's), the
    credential it calls the app with, and the secret its webhook carries."""

    id: str
    token: str = field(repr=False)
    secret: str = field(repr=False)
    username: str | None = None


@dataclass(frozen=True)
class InboundFile:
    """A file the user sent, fetched only when a turn takes it."""

    ref: str
    name: str
    mime: str
    size: int | None = None


@dataclass(frozen=True)
class Inbound:
    """One message the user sent a bot, as the gateway handles it."""

    update_id: str
    chat_id: str
    #: A one-to-one chat with the bot; anything else is out of scope.
    direct: bool
    sender_id: str
    username: str | None
    display_name: str | None
    text: str
    files: tuple[InboundFile, ...] = field(default_factory=tuple)
    message_id: str | None = None


class SendFailed(Exception):
    """A call the app refused or that never reached it."""

    def __init__(self, message: str, *, unknown: bool = False) -> None:
        super().__init__(message)
        self.message = message
        #: The request may have reached the app, so it may have gone out.
        self.unknown = unknown


class App(Protocol):
    #: The address prefix and the key in ``channels.json``.
    name: str
    #: How the user knows it.
    label: str
    #: Bytes one file may be.
    file_limit: int
    #: The vault secret a user keeps their own bot's token under; empty
    #: where a user can't bring a bot of their own.
    vault_secret: str
    #: How long after the user's last message the bot may write freely;
    #: None for no limit.
    reply_window: timedelta | None

    def configured(self) -> bool:
        """Whether this deployment can take the app's webhooks at all."""
        ...

    def deployment_bot(self) -> Bot | None:
        """The deployment's bot, when it has one."""
        ...

    def user_bot(self, token: str) -> Bot:
        """A user's bot from its token."""
        ...

    def webhook_ok(self, bot: Bot, headers: dict[str, str], body: bytes = b"") -> bool:
        """Whether an inbound call (its lowercased headers and raw body)
        carries the bot's secret or signature."""
        ...

    def updates(self, payload: dict) -> list[dict]:
        """The updates one webhook call carries, each recorded and handled
        on its own."""
        ...

    def update_id(self, payload: dict) -> str | None:
        """The id an update is recorded once under; None for one to ignore."""
        ...

    def parse(self, payload: dict) -> Inbound | None:
        """The message an update carries; None for any other update."""
        ...

    async def send_text(self, bot: Bot, chat_id: str, text: str) -> list[str]:
        """Post markdown ``text`` to the chat, split as the app needs, and
        answer the ids of the messages posted."""
        ...

    async def send_file(
        self, bot: Bot, chat_id: str, name: str, data: bytes, mime: str
    ) -> str:
        """Post one file; answers the message id."""
        ...

    async def fetch(self, bot: Bot, file: InboundFile) -> bytes:
        """The bytes of a file the user sent."""
        ...

    async def send_notice(self, bot: Bot, chat_id: str) -> str:
        """Tell the user, past ``reply_window``, that an update waits for
        their reply; answers the message id. Raises ``SendFailed`` where the
        app can't."""
        ...

    async def typing(self, bot: Bot, chat_id: str) -> None:
        """Show the user an answer is being written; best effort."""
        ...

    async def username(self, bot: Bot) -> str:
        """The bot's handle, which link URLs name."""
        ...

    def link_url(self, username: str, code: str) -> str:
        """Where the user opens the app to send the bot a link code."""
        ...

    async def set_webhook(self, bot: Bot, url: str) -> None:
        """Point the app's updates for ``bot`` at ``url``."""
        ...

    async def drop_webhook(self, bot: Bot) -> None: ...


def address(app: str) -> str:
    """The user's direct messages on ``app``."""
    return f"{app}:@me"


def all_apps() -> dict[str, App]:
    """Every app this build speaks, by name, configured or not."""
    from src.packs.channels.apps.telegram import TELEGRAM
    from src.packs.channels.apps.whatsapp import WHATSAPP

    return {TELEGRAM.name: TELEGRAM, WHATSAPP.name: WHATSAPP}


def get(name: str) -> App | None:
    return all_apps().get(name)


def configured() -> dict[str, App]:
    """The apps this deployment runs."""
    return {name: app for name, app in all_apps().items() if app.configured()}
