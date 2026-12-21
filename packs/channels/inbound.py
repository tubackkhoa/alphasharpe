"""What a bot does with a message: link an account, run a command, or make
the message a turn and post its answer.

The webhook records each update once (``channel_updates``, per bot) and
answers the app at once; the update is handled after, by the worker that
took it, under a lease it renews while the turn runs. A worker that dies
mid-turn leaves the lease to run out, and the sweeper on any worker takes
the update again: the turn's ``request_key`` comes from the update, so the
server answers the run it already started and the answer is read off that
run's stream.

A conversation is one thread, found again by its external id. Each chat has
two (``conversations`` on the account's row): one in All workspaces, where
the Chief of Staff answers from Home, and one in a workspace. Each starts
over after four hours without a message, on ``/new``, and, for the
workspace one, when the chat's place moves to another workspace.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from src.packs.channels import apps, backend, bots, store, window
from src.packs.channels import settings as channel_settings
from src.packs.channels.apps import App, Bot, Inbound, SendFailed

logger = logging.getLogger(__name__)

#: How long a worker holds an update before another may take it over; the
#: holder renews it at a third of this while the turn runs.
LEASE_SECONDS = 90
#: Times an update is taken before it is left alone.
MAX_ATTEMPTS = 5
#: A conversation idle this long starts over at the next message.
IDLE_RESTART = timedelta(hours=4)
#: How long a link code lives.
CODE_TTL_SECONDS = 15 * 60
_TYPING_EVERY = 5.0
_REQUEST_KEYS = uuid.UUID("6c1f3e0e-6a43-4a4f-9b83-1f0a3c1c9b21")
_COMMAND = re.compile(r"^/([A-Za-z_]+)(?:@\w+)?(?:\s+(.*))?$", re.DOTALL)

#: The delivery rules a turn from each app carries (``ChatRequest.surface_rules``).
SURFACE_RULES = {
    "telegram": (
        "Surface telegram: the user is in a private chat with you on Telegram, most "
        "likely on a phone. Your final answer is posted to that chat unless you sent "
        "text to it with send_message during this turn, so never repeat in it what you "
        "already sent. Write short and plain, the answer first. Telegram shows bold, "
        "italic, code, links, lists and quotes; a table becomes monospace text and math "
        "stays as written. A message over 4,096 characters is split, so attach a file "
        "for detail. A workspace path written as a link does not open there."
    ),
    "whatsapp": (
        "Surface whatsapp: the user is in a chat with you on WhatsApp, most likely on "
        "a phone. Your final answer is posted to that chat unless you sent text to it "
        "with send_message during this turn, so never repeat in it what you already "
        "sent. Write short and plain, the answer first. WhatsApp shows bold, italic, "
        "strikethrough, code, lists and quotes; a heading becomes a bold line, a table "
        "monospace text, a link its text and address, and math stays as written. A "
        "message over 4,096 characters is split, so attach a file for detail. A "
        "workspace path written as a link does not open there."
    ),
}

_HELP = (
    "Send a message and the agent answers here.\n\n"
    "/new starts a new conversation (text after it runs there)\n"
    "/workspace shows or changes the workspace this chat runs in\n"
    "/stop stops the answer that is running"
)

#: Execution context only: the handlers this worker runs, so a shutdown can
#: stop them and leave their updates to the sweeper.
_RUNNING: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class Via:
    """The app and the bot a message came through, which every answer to it
    goes back through."""

    app: App
    bot: Bot

    async def say(self, chat_id: str, text: str) -> None:
        try:
            await self.app.send_text(self.bot, chat_id, text)
        except SendFailed as e:
            logger.warning(
                "[channels] could not answer in %s: %s", self.app.name, e.message
            )


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def new_code(user_id: str, app: App) -> dict[str, Any]:
    """A one-time code linking the user's account on ``app``, as the link
    the user opens: through their own bot when they have one, else the
    deployment's. Raises ``bots.NoBot`` or ``SendFailed``."""
    bot = await bots.for_link(user_id, app)
    username = await app.username(bot)
    code = secrets.token_urlsafe(24)
    expires_at = await store.create_code(
        user_id, app.name, bot.id, hash_code(code), CODE_TTL_SECONDS
    )
    return {
        "url": app.link_url(username, code),
        "bot": username,
        "expires_at": expires_at.isoformat(),
    }


# -- the webhook -------------------------------------------------------------------


async def receive(app: App, bot: Bot, payload: dict[str, Any]) -> None:
    """Record each update a webhook call carries and hand it to a handler;
    a redelivered one is recorded already and starts nothing."""
    for update in app.updates(payload):
        update_id = app.update_id(update)
        if update_id is None:
            continue
        if await store.record_update(app.name, bot.id, update_id, update):
            schedule(app.name, bot.id, update_id)


def schedule(app_name: str, bot_id: str, update_id: str) -> None:
    task = asyncio.create_task(handle(app_name, bot_id, update_id))
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)


async def stop_all() -> None:
    """Stop this worker's handlers; their leases run out and the sweeper on
    a worker still running takes their updates again."""
    for task in list(_RUNNING):
        task.cancel()
    if _RUNNING:
        await asyncio.gather(*_RUNNING, return_exceptions=True)


async def handle(app_name: str, bot_id: str, update_id: str) -> None:
    app = apps.get(app_name)
    if app is None or not app.configured():
        return
    bot = await bots.of_webhook(app, bot_id)
    if bot is None:
        await store.finish_update(app_name, bot_id, update_id)
        return
    row = await store.claim_update(app_name, bot_id, update_id, LEASE_SECONDS)
    if row is None:
        return
    renewer = asyncio.create_task(_renew(app_name, bot_id, update_id))
    try:
        message = app.parse(row["payload"])
        if message is not None and message.direct:
            await _handle(Via(app, bot), message)
    except asyncio.CancelledError:
        raise
    except Exception:
        # Left running: its lease runs out and the sweeper tries it again.
        logger.exception("[channels] %s update %s failed", app_name, update_id)
        return
    finally:
        renewer.cancel()
    await store.finish_update(app_name, bot_id, update_id)


async def _renew(app_name: str, bot_id: str, update_id: str) -> None:
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        try:
            await store.renew_update(app_name, bot_id, update_id, LEASE_SECONDS)
        except Exception:
            logger.warning(
                "[channels] lease renewal failed for %s", update_id, exc_info=True
            )


async def sweep() -> None:
    """Take again the updates no worker is handling."""
    for app_name, bot_id, update_id in await store.stranded_updates(MAX_ATTEMPTS):
        schedule(app_name, bot_id, update_id)


# -- one message ---------------------------------------------------------------------


def _command(text: str) -> tuple[str | None, str]:
    match = _COMMAND.match(text.strip())
    if match is None:
        return None, text
    return match.group(1).lower(), (match.group(2) or "").strip()


async def _handle(via: Via, message: Inbound) -> None:
    command, rest = _command(message.text)
    if command == "start" and rest:
        await _link(via, message, rest)
        return
    identity = await store.identity(via.app.name, via.bot.id, message.sender_id)
    if identity is None:
        await via.say(
            message.chat_id,
            "This chat isn't linked to an account yet. In the app, open Settings, then "
            f"Chat apps, and choose Link next to {via.app.label}.",
        )
        return
    # The user wrote: what an app's reply window held for them goes first.
    await window.release(via.app, via.bot, identity)
    if command in ("start", "help"):
        await via.say(message.chat_id, f"Your account is linked. {_HELP}")
        return
    if command in ("new", "reset"):
        await _new_conversation(via, identity)
        if rest:
            await _run(via, identity, message, rest)
        else:
            await via.say(
                message.chat_id, "New conversation. Your next message starts it."
            )
        return
    if command == "workspace":
        await _workspace(via, identity, message, rest)
        return
    if command in ("stop", "cancel"):
        await _stop(via, identity, message)
        return
    await _run(via, identity, message, message.text)


async def _link(via: Via, message: Inbound, code: str) -> None:
    user_id = await store.claim_code(via.app.name, via.bot.id, hash_code(code))
    if user_id is None:
        await via.say(
            message.chat_id,
            "That link has expired or was already used. Open Settings in the app and link "
            f"{via.app.label} again.",
        )
        return
    await store.link(
        user_id,
        via.app.name,
        via.bot.id,
        message.sender_id,
        message.chat_id,
        username=message.username,
        display_name=message.display_name,
    )
    await via.say(message.chat_id, f"Linked. {_HELP}")


# -- where a message runs --------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


async def _place(user_id: str, app: App) -> str | None:
    """The workspace a new conversation in the user's chat starts in: the
    chat's own, else the account default; None is All workspaces."""
    _, stored = await store.read_settings(user_id)
    binding = channel_settings.app_settings(stored, app.name)["chats"].get(
        apps.address(app.name)
    )
    if isinstance(binding, dict) and "workspace_id" in binding:
        return binding.get("workspace_id")
    default = stored.get(channel_settings.DEFAULT)
    return default.get("workspace_id") if isinstance(default, dict) else None


def _pick(
    conversations: dict[str, Any], workspace_id: str | None, now: datetime
) -> dict[str, Any]:
    """The conversation a message in ``workspace_id`` goes to, started over
    where the rules say; marks it the chat's current one."""
    kind = "workspace" if workspace_id else "home"
    entry = conversations.get(kind)
    fresh = (
        not isinstance(entry, dict)
        or entry.get("workspace_id") != workspace_id
        or now - datetime.fromisoformat(entry["last_at"]) > IDLE_RESTART
    )
    if fresh:
        entry = {
            "key": uuid.uuid4().hex,
            "workspace_id": workspace_id,
            "thread_id": None,
        }
    entry = {**entry, "last_at": now.isoformat()}
    return {**conversations, kind: entry, "current": kind}


async def _conversations(
    via: Via, identity: dict[str, Any], change
) -> dict[str, Any] | None:
    return await store.update_conversations(
        via.app.name, via.bot.id, identity["external_user_id"], change
    )


async def _new_conversation(via: Via, identity: dict[str, Any]) -> None:
    kind = "workspace" if await _place(identity["user_id"], via.app) else "home"
    await _conversations(via, identity, lambda c: {**c, kind: None})


async def _workspace(
    via: Via, identity: dict[str, Any], message: Inbound, choice: str
) -> None:
    app = via.app
    user_id = identity["user_id"]
    listed = await backend.workspaces(user_id)
    place = await _place(user_id, app)
    names = {w["workspace_id"]: w["name"] for w in listed}
    if not choice:
        lines = [
            f"This chat runs in {names.get(place, 'All workspaces') if place else 'All workspaces'}.",
            "",
        ]
        lines.append(f"0. All workspaces{' (current)' if not place else ''}")
        lines += [
            f"{i}. {w['name']}{' (current)' if w['workspace_id'] == place else ''}"
            for i, w in enumerate(listed, 1)
        ]
        lines += ["", "Send /workspace with a number or a name to move this chat."]
        await via.say(message.chat_id, "\n".join(lines))
        return
    picked: str | None
    if choice.isdigit():
        index = int(choice)
        if index > len(listed):
            await via.say(
                message.chat_id,
                f"There is no workspace {index}. Send /workspace to see the list.",
            )
            return
        picked = None if index == 0 else listed[index - 1]["workspace_id"]
    elif choice.lower() in ("all", "all workspaces", "home"):
        picked = None
    else:
        exact = [w for w in listed if w["name"].lower() == choice.lower()]
        close = exact or [
            w for w in listed if w["name"].lower().startswith(choice.lower())
        ]
        if len(close) != 1:
            why = (
                "No workspace is called that"
                if not close
                else "More than one workspace starts with that"
            )
            await via.say(message.chat_id, f"{why}. Send /workspace to see the list.")
            return
        picked = close[0]["workspace_id"]
    label = names.get(picked, "All workspaces") if picked else "All workspaces"
    if picked == place:
        await via.say(message.chat_id, f"This chat already runs in {label}.")
        return
    address = apps.address(app.name)

    def bind(stored: dict[str, Any]) -> dict[str, Any]:
        app_settings = dict(stored.get(app.name) or {})
        app_settings["chats"] = {
            **(app_settings.get("chats") or {}),
            address: {"workspace_id": picked},
        }
        return {**stored, app.name: app_settings}

    await store.change_settings(user_id, bind)
    if picked:
        # A move into a workspace always starts a conversation there.
        await _conversations(via, identity, lambda c: {**c, "workspace": None})
        await via.say(
            message.chat_id,
            f"This chat now runs in {label}. Your next message starts a new conversation there.",
        )
    else:
        await via.say(message.chat_id, "This chat now runs in All workspaces.")


async def _stop(via: Via, identity: dict[str, Any], message: Inbound) -> None:
    conversations = identity.get("conversations") or {}
    entry = conversations.get(conversations.get("current") or "")
    thread_id = entry.get("thread_id") if isinstance(entry, dict) else None
    stopped = bool(thread_id) and await backend.cancel(identity["user_id"], thread_id)
    await via.say(message.chat_id, "Stopped." if stopped else "Nothing is running.")


# -- a turn ----------------------------------------------------------------------------


async def _attachments(
    via: Via, message: Inbound
) -> tuple[list[dict[str, Any]], list[str]]:
    """The files as the turn request takes them, and a line for each that
    could not be fetched."""
    context: list[dict[str, Any]] = []
    missed: list[str] = []
    for file in message.files:
        try:
            data = await via.app.fetch(via.bot, file)
        except SendFailed as e:
            missed.append(e.message)
            continue
        kind = (
            "pdf"
            if file.mime == "application/pdf"
            else "image"
            if file.mime.startswith("image/")
            else "file"
        )
        context.append(
            {
                "type": kind,
                "data": f"data:{file.mime};base64,{base64.b64encode(data).decode()}",
                "description": file.name,
            }
        )
    return context, missed


async def _run(via: Via, identity: dict[str, Any], message: Inbound, text: str) -> None:
    app = via.app
    user_id = identity["user_id"]
    chat_id = identity["chat_id"]
    place = await _place(user_id, app)
    now = _now()
    waiting: list[Any] = []

    def pick(conversations: dict[str, Any]) -> dict[str, Any]:
        out = _pick(conversations, place, now)
        entry = dict(out[out["current"]])
        # Any message settles a waiting question: text answers it, and a
        # message with files runs on its own, which closes it.
        waiting.append(entry.pop("pending", None))
        return {**out, out["current"]: entry}

    stored = await _conversations(via, identity, pick)
    if stored is None:
        return
    entry = stored[stored["current"]]
    context, missed = await _attachments(via, message)
    if missed:
        await via.say(chat_id, "\n".join(missed))
    if not text.strip() and not context:
        return
    body: dict[str, Any] = {
        "workspace_id": place or await backend.home_workspace(user_id),
        "platform": app.name,
        "external_thread_id": f"{chat_id}:{entry['key']}",
        "request_key": str(
            uuid.uuid5(_REQUEST_KEYS, f"{app.name}:{via.bot.id}:{message.update_id}")
        ),
        "surface_rules": SURFACE_RULES.get(app.name),
    }
    pending = waiting[-1] if waiting else None
    if pending and entry.get("thread_id") and not context:
        await _answer(
            via,
            identity,
            chat_id,
            {**body, **_resume(pending, text.strip())},
            entry["thread_id"],
        )
        return
    body["messages"] = [{"role": "user", "content": text.strip() or "(files attached)"}]
    if context:
        body["additional_context"] = context
    await _answer(via, identity, chat_id, body)


def _resume(pending: dict[str, Any], text: str) -> dict[str, Any]:
    """The request that answers a waiting question with ``text``: an option
    by its number, else the words themselves."""
    options = pending.get("options") or []
    answer = (
        options[int(text) - 1]
        if text.isdigit() and 0 < int(text) <= len(options)
        else text
    )
    return {
        "messages": [],
        "hitl_response": {
            pending["interrupt_id"]: {
                "decisions": [{"type": "approve", "message": answer}]
            }
        },
    }


#: The server's error for a conversation's thread another request created first.
_CREATE_RACE = "external_id_conflict"
#: How long the losing request waits before it is sent again.
_RACE_PAUSE = 1.5


async def _typing(via: Via, chat_id: str) -> None:
    while True:
        await via.app.typing(via.bot, chat_id)
        await asyncio.sleep(_TYPING_EVERY)


async def _answer(
    via: Via,
    identity: dict[str, Any],
    chat_id: str,
    body: dict[str, Any],
    thread_id: str | None = None,
    retry: bool = True,
) -> None:
    """Run the turn and post what the user should read: its answer, unless
    the agent already wrote to this chat during it, and any question it
    stopped to ask. A stopped turn posts nothing; ``/stop`` said so.

    Two messages that start a conversation at once (an album is several)
    both create its thread; the server refuses the second, which is sent
    again once the first's thread exists, and joins it."""
    typing = asyncio.create_task(_typing(via, chat_id))
    run_id = None
    chunks: list[str] = []
    asked: list[str] = []
    pending: dict[str, Any] | None = None
    error: str | None = None
    outcome: str | None = None
    steered = raced = False
    message_id = None
    try:
        async for frame in backend.turn(identity["user_id"], body, thread_id):
            data = frame.data
            if data.get("thread_id") and thread_id is None:
                thread_id = str(data["thread_id"])
                await _remember(
                    via, identity, body["external_thread_id"], thread_id=thread_id
                )
            if frame.event == "metadata" and data.get("run_id"):
                run_id = str(data["run_id"])
            elif frame.event in ("steered", "steering_accepted"):
                steered = True
            elif (
                frame.event == "message_chunk"
                and data.get("content_type", "text") == "text"
            ):
                # Each model message the turn writes is a paragraph of its own.
                if chunks and data.get("id") != message_id:
                    chunks.append("\n\n")
                message_id = data.get("id")
                chunks.append(str(data.get("content") or ""))
            elif frame.event == "interrupt":
                text, question = _question(data)
                asked.append(text)
                pending = question or pending
            elif frame.event == "error":
                if data.get("error_type") == _CREATE_RACE and retry:
                    raced = True
                error = str(
                    data.get("message") or data.get("error") or "The answer failed."
                )
            elif frame.event == "run_end":
                outcome = data.get("outcome")
    except backend.BackendError as e:
        error = _refusal(e)
    finally:
        typing.cancel()
    if raced:
        await asyncio.sleep(_RACE_PAUSE)
        again = {
            **body,
            "request_key": str(
                uuid.uuid5(_REQUEST_KEYS, f"{body['request_key']}:again")
            ),
        }
        await _answer(via, identity, chat_id, again, None, retry=False)
        return
    if (steered and not chunks) or outcome == "cancelled":
        return
    if error:
        await via.say(chat_id, f"Something went wrong: {error}")
        return
    answer = "".join(chunks).strip()
    if run_id and await store.run_wrote_to(run_id, via.app.name, chat_id):
        answer = ""
    final = "\n\n".join(part for part in (answer, *asked) if part)
    if pending is not None:
        await _remember(via, identity, body["external_thread_id"], pending=pending)
    if final:
        await via.say(chat_id, final)


def _question(data: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """What an interrupt asks the user, and, for a question the chat can
    answer, what the answer resumes. An approval waits in the app."""
    requests = [r for r in data.get("action_requests") or [] if isinstance(r, dict)]
    asks = [
        r
        for r in requests
        if r.get("type") == "ask_user_question" and r.get("question")
    ]
    if len(asks) != 1 or len(requests) != 1 or not data.get("interrupt_id"):
        return (
            "The agent is waiting for you in the app, to approve or answer something there.",
            None,
        )
    ask = asks[0]
    options = [str(o) for o in ask.get("options") or []]
    lines = [str(ask["question"]), *(f"{i}. {o}" for i, o in enumerate(options, 1))]
    if options:
        lines.append("Reply with a number or your own answer.")
    return "\n".join(lines), {
        "interrupt_id": str(data["interrupt_id"]),
        "options": options,
    }


def _refusal(e: backend.BackendError) -> str:
    detail = e.detail
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("detail") or e.message)
    if isinstance(detail, str) and detail:
        return detail
    return e.message


async def _remember(
    via: Via, identity: dict[str, Any], external_id: str, **fields: Any
) -> None:
    """Note ``fields`` (its thread, a question waiting) on the conversation
    the external id names, if it is still one of the chat's."""
    key = external_id.rsplit(":", 1)[-1]

    def change(conversations: dict[str, Any]) -> dict[str, Any]:
        out = dict(conversations)
        for kind in ("home", "workspace"):
            entry = out.get(kind)
            if isinstance(entry, dict) and entry.get("key") == key:
                out[kind] = {**entry, **fields}
        return out

    await _conversations(via, identity, change)
