"""Which bot a link, a webhook or a send goes through.

Each app has the deployment's bot, and a user may bring their own: its token
is a secret in their vault (``App.vault_secret``), read when the bot is
used and never stored here, and ``channel_bots`` names the bot's id, its
handle and its owner. A user's bot serves its owner alone: a link through it
takes only a code its owner made, and its webhook path names the bot by id.
"""

from __future__ import annotations

import os

from src.packs.channels import backend, store
from src.packs.channels.apps import DEPLOYMENT, App, Bot, SendFailed
from src.packs.channels.config import ROUTE_PREFIX


class NoBot(Exception):
    """No bot can serve: none is configured, or a user's has lost its token."""


async def _token(user_id: str, app: App) -> str:
    token = await backend.vault_secret(user_id, app.vault_secret)
    if not token:
        raise NoBot(
            f"Your vault has no {app.vault_secret}: save your own {app.label} bot's "
            "token there, or remove the bot in Settings."
        )
    return token


async def _owned(app: App, row: dict) -> Bot:
    """A registered user bot, its token read from its owner's vault."""
    bot = app.user_bot(await _token(row["user_id"], app))
    if bot.id != row["bot_id"]:
        raise NoBot(
            f"The {app.vault_secret} in your vault is another bot's; connect it again in Settings."
        )
    return Bot(bot.id, bot.token, bot.secret, row["username"])


async def for_link(user_id: str, app: App) -> Bot:
    """The bot a new link goes through: the user's own, else the deployment's."""
    row = await store.bot_of(user_id, app.name)
    if row is not None:
        return await _owned(app, row)
    bot = app.deployment_bot()
    if bot is None:
        raise NoBot(
            f"This server has no {app.label} bot; connect your own in Settings."
        )
    return bot


async def of(app: App, bot_id: str) -> Bot:
    """The bot a stored link or update names."""
    if bot_id == DEPLOYMENT:
        bot = app.deployment_bot()
        if bot is None:
            raise NoBot(f"This server no longer has its {app.label} bot.")
        return bot
    row = await store.bot(app.name, bot_id)
    if row is None:
        raise NoBot(f"That {app.label} bot was removed.")
    return await _owned(app, row)


async def of_webhook(app: App, bot_id: str) -> Bot | None:
    """The bot a webhook path names, or None for one that serves no one."""
    try:
        return await of(app, bot_id)
    except (NoBot, backend.BackendError, SendFailed):
        return None


def webhook_url(app: App, bot_id: str) -> str | None:
    """Where the app posts a user bot's updates: this server's public
    address (``CHANNELS_PUBLIC_URL``) and the bot's id, never its token."""
    base = os.getenv("CHANNELS_PUBLIC_URL", "").strip().rstrip("/")
    return f"{base}{ROUTE_PREFIX}/{app.name}/webhook/{bot_id}" if base else None


async def connect(user_id: str, app: App) -> dict:
    """Register the bot whose token the user keeps in their vault, and point
    its webhook here. Raises ``NoBot`` or ``SendFailed`` saying why not."""
    if not app.vault_secret:
        raise NoBot(f"{app.label} runs on this server's own account only.")
    bot = app.user_bot(await _token(user_id, app))
    url = webhook_url(app, bot.id)
    if url is None:
        raise NoBot(
            "This server has no public address for a bot's webhook (CHANNELS_PUBLIC_URL)."
        )
    username = await app.username(bot)
    if not await store.register_bot(user_id, app.name, bot.id, username):
        raise NoBot(f"@{username} is already connected to another account.")
    try:
        await app.set_webhook(bot, url)
    except SendFailed:
        await store.remove_bot(user_id, app.name)
        raise
    return {"bot_id": bot.id, "username": username}


async def disconnect(user_id: str, app: App) -> bool:
    """Forget the user's own bot and the link through it; its webhook is
    dropped when its token still answers."""
    row = await store.bot_of(user_id, app.name)
    if row is None:
        return False
    try:
        await app.drop_webhook(await _owned(app, row))
    except (NoBot, SendFailed, backend.BackendError):
        pass
    await store.remove_bot(user_id, app.name)
    return True
