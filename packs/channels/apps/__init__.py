"""The chat apps the gateway speaks, each behind one small interface.

The gateway core (linking, turns, sends, settings, automation delivery)
knows an app only through ``App``: how to read an inbound update, send text
and a file to a chat, fetch a file the user sent, and manage a bot. Every
call names the ``Bot`` it goes through: the deployment's, or one a user
brought, which ``bots`` looks up per link. Only direct chats are in scope,
so an app's one chat per user is its direct messages, addressed
``<app>:@me``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
    #: The vault secret a user keeps their own bot's token under.
    vault_secret: str

    def configured(self) -> bool:
        """Whether this deployment can take the app's webhooks at all."""
        ...

    def deployment_bot(self) -> Bot | None:
        """The deployment's bot, when it has one."""
        ...

    def user_bot(self, token: str) -> Bot:
        """A user's bot from its token."""
        ...

    def webhook_ok(self, bot: Bot, headers: dict[str, str]) -> bool:
        """Whether an inbound call carries the bot's secret."""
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

    return {TELEGRAM.name: TELEGRAM}


def get(name: str) -> App | None:
    return all_apps().get(name)


def configured() -> dict[str, App]:
    """The apps this deployment runs."""
    return {name: app for name, app in all_apps().items() if app.configured()}
