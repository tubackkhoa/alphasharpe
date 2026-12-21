"""The reply window of an app that has one (``App.reply_window``; WhatsApp).

Such an app lets a bot write freely only for a while after the user's last
message. Past it, what the gateway would send (an agent's message and its
files, an automation's result) is held (``channel_held``), the user gets the
app's notice that an update is waiting, and the held messages go out when
the user next writes, before that message is handled. One notice serves
every message held after it until the user writes. The window is closed a
little early, so a send that starts just inside it ends inside it too.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from src.packs.channels import backend, store
from src.packs.channels.apps import App, Bot, SendFailed

logger = logging.getLogger(__name__)

#: How much earlier than the app says the window counts as closed.
MARGIN = timedelta(minutes=10)


@dataclass(frozen=True)
class Held:
    """A send kept for the user's next message."""

    #: ``template`` when the user has the notice, ``held`` when none went.
    path: str
    #: Why no notice went, for ``held``.
    why: str | None = None

    def message(self, app: App) -> str:
        hours = int(app.reply_window.total_seconds() // 3600) if app.reply_window else 0
        closed = (
            f"{app.label} takes only a notice more than {hours} hours after the "
            "user's last message"
        )
        if self.path == "template":
            return (
                f"{closed}, so they were told an update is waiting; this is posted "
                "when they reply."
            )
        return (
            f"{closed}, and none could be sent ({self.why}); this is posted when "
            "the user next writes."
        )


async def hold(
    app: App,
    bot: Bot,
    identity: dict[str, Any],
    text: str,
    files: list[dict[str, Any]],
) -> Held | None:
    """Keep ``text`` and ``files`` (workspace paths, each with its
    ``workspace_id``) for the user's next message when the app's window has
    closed, and send the notice when none is out. None while it is open, or
    for an app without one: the caller sends."""
    if app.reply_window is None:
        return None
    held = await store.hold(
        identity["user_id"],
        app.name,
        (app.reply_window - MARGIN).total_seconds(),
        text,
        files,
    )
    if held is None:
        return None
    held_id, notify = held
    if notify:
        try:
            await app.send_notice(bot, identity["chat_id"])
        except SendFailed as e:
            if not e.unknown:
                await store.unnotice(held_id)
                logger.warning("[channels] %s notice not sent: %s", app.name, e.message)
                return Held("held", e.message)
    return Held("template")


async def release(app: App, bot: Bot, identity: dict[str, Any]) -> None:
    """Note that the user just wrote, which opens the window, and send what
    was held for them. A message whose text can't be sent waits, with those
    after it, for the next one."""
    if app.reply_window is None:
        return
    rows = await store.reopen(app.name, bot.id, identity["external_user_id"])
    for i, row in enumerate(rows):
        try:
            await _send(app, bot, identity, row)
        except SendFailed as e:
            logger.warning(
                "[channels] held %s message not sent: %s", app.name, e.message
            )
            await store.hold_again(identity["user_id"], app.name, rows[i:])
            return


async def _send(
    app: App, bot: Bot, identity: dict[str, Any], row: dict[str, Any]
) -> None:
    chat_id = identity["chat_id"]
    user_id = identity["user_id"]
    if (row.get("text") or "").strip():
        await app.send_text(bot, chat_id, row["text"])
    # Past the text, a file that fails is said in the chat, not held again.
    missed: list[str] = []
    home: str | None = None
    for ref in row.get("files") or []:
        path = str(ref.get("path") or "")
        try:
            workspace_id = ref.get("workspace_id")
            if not workspace_id:
                home = home or await backend.home_workspace(user_id)
                workspace_id = home
            data, mime = await backend.download(
                user_id, workspace_id, path, app.file_limit
            )
            await app.send_file(
                bot, chat_id, path.rsplit("/", 1)[-1] or "file", data, mime
            )
        except backend.BackendError as e:
            missed.append(f"{path} could not be sent: {e.message}.")
        except SendFailed as e:
            missed.append(f"{path} could not be sent: {e.message}")
    if missed:
        try:
            await app.send_text(bot, chat_id, "\n".join(missed))
        except SendFailed:
            logger.warning("[channels] %s file failures not said", app.name)
