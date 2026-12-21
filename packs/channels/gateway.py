"""The ``/agent/*`` calls the server makes, answered in the shapes its client
code reads (``src/tools/messaging/tools.py``, ``services/channel_settings``,
``services/automations/``, ``services/automation_delivery``,
``services/app_cli``).

Only the user's direct messages with each app's bot are chats here, so every
address resolves to ``<app>:@me`` or to nothing.
"""

from __future__ import annotations

import logging
from typing import Any

from src.packs.channels import apps, backend, bots, store, window
from src.packs.channels import settings as channel_settings
from src.packs.channels.apps import App, Bot, SendFailed

logger = logging.getLogger(__name__)

#: A send's files in all, as the server's tool describes it.
SEND_MAX_BYTES = 50 * 1024 * 1024
#: How long one finish may hold a run before another may take it over.
FINISH_HOLD_SECONDS = 60


class Answer(Exception):
    """A non-200 answer: its status and JSON body."""

    def __init__(self, status: int, body: dict[str, Any]) -> None:
        super().__init__(body.get("message") or str(status))
        self.status = status
        self.body = body


def _app_of(address: str | None) -> str:
    return (address or "").strip().partition(":")[0].lower()


def _not_here(name: str) -> str:
    label = (
        apps.get(name).label if apps.get(name) else (name.capitalize() or "That app")
    )
    return f"{label} isn't available on this server."


def _not_linked(app: App) -> str:
    return f"{app.label} isn't linked to your account; link it in Settings, under Chat apps."


async def _linked(user_id: str) -> dict[str, dict[str, Any]]:
    """The user's linked accounts, by app, on the apps this deployment runs."""
    running = apps.configured()
    return {
        row["app"]: row
        for row in await store.identities_of(user_id)
        if row["app"] in running
    }


# -- targets ---------------------------------------------------------------------


async def targets(user_id: str, turn_platform: str | None) -> dict[str, Any]:
    linked = await _linked(user_id)
    _, stored = await store.read_settings(user_id)
    here = turn_platform if turn_platform in linked else None
    out: dict[str, Any] = {
        "current": {"address": apps.address(here)} if here else None,
        "targets": [],
        "unavailable": [],
    }
    for name, app in apps.configured().items():
        identity = linked.get(name)
        if identity is None:
            out["unavailable"].append(
                {"platform": name, "reason": "not_linked", "message": _not_linked(app)}
            )
            continue
        app_settings = channel_settings.app_settings(stored, name)
        if not app_settings["agent_messages"]["enabled"] and name != here:
            out["unavailable"].append(
                {
                    "platform": name,
                    "reason": "disabled",
                    "message": f"The user turned off messages from you on {app.label}.",
                }
            )
            continue
        dm = apps.address(name)
        out["targets"].append(
            {
                "address": dm,
                "kind": "dm",
                "name": channel_settings.chat_name(app, identity),
                "preferred": app_settings["preferred"] in (None, dm),
            }
        )
    return out


# -- send ------------------------------------------------------------------------


def _failed(
    code: str, message: str, address: str | None = None, current: bool = False
) -> dict[str, Any]:
    return {
        "status": "failed",
        "code": code,
        "message": message,
        "address": address,
        "current": current,
        "duplicate": False,
        "files": [],
    }


async def _run_targets(user_id: str, execution_id: str | None) -> set[str]:
    """The addresses an automation run may send to, by its start."""
    if not execution_id:
        return set()
    run = await store.automation_run(execution_id)
    if run is None or run["user_id"] != user_id:
        return set()
    return {
        t["address"] for t in run["targets"] or [] if t.get("ok") and t.get("address")
    }


async def send(user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    turn_platform = body.get("turn_platform")
    target = body.get("target")
    name = _app_of(target) if target else (turn_platform or "")
    app = apps.get(name)
    if target is None and (app is None or not app.configured()):
        return _failed(
            "no_conversation",
            "This turn is not in a messaging conversation; pass a target from "
            "list_message_targets. Nothing was sent.",
        )
    if app is None or not app.configured():
        return _failed("unavailable", f"{_not_here(name)} Nothing was sent.")
    address = channel_settings.canonical(app, target if target else name)
    if address is None:
        return _failed(
            "not_allowed",
            f"Only the user's direct messages can be reached on {app.label}, as "
            f"{apps.address(app.name)}. Nothing was sent.",
        )
    current = turn_platform == app.name
    identity = await store.identity_of(user_id, app.name)
    if identity is None:
        return _failed("not_linked", f"{_not_linked(app)} Nothing was sent.", address)
    _, stored = await store.read_settings(user_id)
    execution_id = body.get("automation_execution_id")
    run_target = address in await _run_targets(user_id, execution_id)
    if (
        not current
        and not run_target
        and not channel_settings.app_settings(stored, app.name)["agent_messages"][
            "enabled"
        ]
    ):
        return _failed(
            "disabled",
            f"The user turned off messages from you on {app.label}. Nothing was sent.",
            address,
        )

    text = body.get("text") or ""
    refs = [f for f in body.get("files") or [] if isinstance(f, dict)]
    call_id = body.get("tool_call_id")
    key = f"{body.get('thread_id')}:{call_id}" if call_id else None
    if key is not None:
        earlier = await store.begin_send(
            user_id,
            key,
            {
                "run_id": body.get("run_id"),
                "thread_id": body.get("thread_id"),
                "execution": execution_id if run_target else None,
                "app": app.name,
                "address": address,
                "chat_id": identity["chat_id"],
            },
        )
        if earlier is not None:
            if earlier["status"] == "done" and isinstance(earlier["result"], dict):
                return {**earlier["result"], "duplicate": True}
            return {
                "status": "unknown",
                "code": "in_flight",
                "message": "An earlier attempt of this call is still delivering it. Don't send it again.",
                "address": address,
                "current": current,
                "duplicate": False,
                "files": [],
            }

    result = await _deliver(app, identity, user_id, body, text, refs, address, current)
    if key is not None:
        if result["status"] == "failed":
            await store.drop_send(user_id, key)
        else:
            await store.finish_send(user_id, key, result.pop("_text_sent"), result)
    result.pop("_text_sent", None)
    if body.get("new_thread") and result["status"] != "failed":
        result["message"] += (
            f" {app.label} direct messages have no threads, so new_thread changed nothing."
        )
    return result


async def _deliver(
    app: App,
    identity: dict[str, Any],
    user_id: str,
    body: dict[str, Any],
    text: str,
    refs: list[dict[str, Any]],
    address: str,
    current: bool,
) -> dict[str, Any]:
    chat_id = identity["chat_id"]
    text_sent = False
    try:
        bot = await bots.of(app, identity["bot_id"])
    except (bots.NoBot, backend.BackendError) as e:
        message = (
            e.args[0]
            if isinstance(e, bots.NoBot)
            else "The bot's token could not be read."
        )
        return {
            **_failed("unavailable", f"{message} Nothing was sent.", address, current),
            "_text_sent": False,
        }
    if text.strip() or refs:
        held = await window.hold(
            app,
            bot,
            identity,
            text,
            [
                {
                    "path": str(r.get("path") or ""),
                    "workspace_id": r.get("workspace_id") or body.get("workspace_id"),
                }
                for r in refs
            ],
        )
        if held is not None:
            return {
                "status": "sent",
                "code": None,
                "message": held.message(app),
                "address": address,
                "current": current,
                "duplicate": False,
                "files": [
                    {"path": r.get("path"), "status": "sent", "reason": None}
                    for r in refs
                ],
                "path": held.path,
                "_text_sent": bool(text.strip()),
            }
    if text.strip():
        try:
            await app.send_text(bot, chat_id, text)
            text_sent = True
        except SendFailed as e:
            files = [
                {"path": r.get("path"), "status": "not_sent", "reason": None}
                for r in refs
            ]
            status = "unknown" if e.unknown else "failed"
            message = f"{e.message} " + (
                "Whether the text went out is unknown."
                if e.unknown
                else "Nothing was sent."
            )
            return {
                "status": status,
                "code": "unavailable",
                "message": message,
                "address": address,
                "current": current,
                "duplicate": False,
                "files": files,
                "_text_sent": e.unknown,
            }
    files: list[dict[str, Any]] = []
    total = 0
    home: str | None = None
    for ref in refs:
        path = str(ref.get("path") or "")
        workspace_id = ref.get("workspace_id") or body.get("workspace_id")
        try:
            if not workspace_id:
                home = home or await backend.home_workspace(user_id)
                workspace_id = home
            data, mime = await backend.download(
                user_id, workspace_id, path, app.file_limit
            )
            total += len(data)
            if total > SEND_MAX_BYTES:
                files.append(
                    {
                        "path": path,
                        "status": "failed",
                        "reason": "past the 50 MB a send holds",
                    }
                )
                continue
            await app.send_file(
                bot, chat_id, path.rsplit("/", 1)[-1] or "file", data, mime
            )
            files.append({"path": path, "status": "sent", "reason": None})
        except backend.BackendError as e:
            files.append({"path": path, "status": "failed", "reason": e.message})
        except SendFailed as e:
            files.append({"path": path, "status": "failed", "reason": e.message})
    went = text_sent or any(f["status"] == "sent" for f in files)
    missed = [f for f in files if f["status"] != "sent"]
    if not went:
        status, code, message = (
            "failed",
            "file_error",
            "No file could be sent; nothing was sent.",
        )
    elif missed:
        status, code = "partial", "file_error"
        message = f"{'The text went; ' if text_sent else ''}{len(missed)} of {len(files)} files did not."
    else:
        status, code = "sent", None
        message = "Sent to this conversation." if current else f"Sent to {app.label}."
    out = {
        "status": status,
        "code": code,
        "message": message,
        "address": address,
        "current": current,
        "duplicate": False,
        "files": files,
        "_text_sent": text_sent,
    }
    if app.reply_window is not None:
        out["path"] = "window"
    return out


# -- settings ----------------------------------------------------------------------


async def read_settings(user_id: str) -> dict[str, Any]:
    linked = await _linked(user_id)
    version, stored = await store.read_settings(user_id)
    return {
        "version": str(version),
        "settings": channel_settings.render(stored, sorted(linked)),
    }


async def save_settings(user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    version, written = body.get("version"), body.get("settings")
    if (
        not isinstance(written, dict)
        or not isinstance(version, str)
        or not version.isdigit()
    ):
        raise Answer(
            400,
            {
                "code": "invalid",
                "message": "Send the version read and the settings.",
                "problems": [],
            },
        )
    linked = sorted(await _linked(user_id))
    current, stored = await store.read_settings(user_id)
    if int(version) != current:
        raise Answer(
            409,
            {"code": "stale", "message": "The settings changed since they were read."},
        )
    try:
        cleaned = channel_settings.checked(written, linked)
    except channel_settings.Problems as e:
        raise Answer(
            400, {"code": "invalid", "message": "Not saved.", "problems": e.problems}
        ) from e
    before = channel_settings.render(stored, linked)
    after = {**stored, **cleaned}
    lines = channel_settings.changes(before, channel_settings.render(after, linked))
    if not lines:
        return {"version": str(current), "changes": []}
    saved = await store.save_settings(user_id, current, after)
    if saved is None:
        raise Answer(409, {"code": "stale", "message": "Another save landed first."})
    return {"version": str(saved), "changes": lines}


async def available(user_id: str) -> dict[str, Any]:
    linked = await _linked(user_id)
    return {
        "apps": {
            name: {
                "chats": [
                    {
                        "address": apps.address(name),
                        "name": channel_settings.chat_name(apps.get(name), identity),
                        "kind": "dm",
                    }
                ],
                "complete": True,
                "error": None,
            }
            for name, identity in sorted(linked.items())
        }
    }


# -- automations -------------------------------------------------------------------


def _default_chat(
    stored: dict[str, Any], app: App, workspace_id: str | None
) -> dict[str, Any]:
    """Where an entry naming only ``app`` lands for a run in ``workspace_id``."""
    app_settings = channel_settings.app_settings(stored, app.name)
    if workspace_id and (
        address := app_settings["automation_output"].get(workspace_id)
    ):
        return {"address": address, "via": "workspace"}
    if app_settings["preferred"]:
        return {"address": app_settings["preferred"], "via": "preferred"}
    return {"address": apps.address(app.name), "via": "dm"}


async def automation_targets(user_id: str, workspace_id: str | None) -> dict[str, Any]:
    linked = await _linked(user_id)
    _, stored = await store.read_settings(user_id)
    out: dict[str, Any] = {}
    for name, identity in sorted(linked.items()):
        app = apps.get(name)
        chat = channel_settings.chat_name(app, identity)
        default = _default_chat(stored, app, workspace_id)
        out[name] = {
            "chats": [{"address": apps.address(name), "name": chat, "kind": "dm"}],
            "default": {**default, "name": chat},
            "error": None,
        }
    return {"apps": out}


async def set_automation_output(user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    workspace_id, platform, address = (
        body.get("workspace_id"),
        body.get("platform"),
        body.get("address"),
    )
    linked = await _linked(user_id)
    app = apps.get(str(platform or ""))
    if not workspace_id or not isinstance(workspace_id, str):
        raise Answer(
            400,
            {
                "code": "invalid",
                "message": "Not saved.",
                "problems": [{"field": "workspace_id", "message": "missing"}],
            },
        )
    if app is None or app.name not in linked:
        message = (
            _not_linked(app)
            if app is not None and app.configured()
            else _not_here(str(platform or ""))
        )
        raise Answer(
            400,
            {
                "code": "invalid",
                "message": message,
                "problems": [{"field": "platform", "message": message}],
            },
        )
    chat = None
    if address is not None:
        chat = channel_settings.canonical(app, address)
        if chat is None:
            message = f"Only your direct messages can be reached on {app.label}."
            raise Answer(
                400,
                {
                    "code": "invalid",
                    "message": message,
                    "problems": [{"field": "address", "message": message}],
                },
            )

    def change(stored: dict[str, Any]) -> dict[str, Any]:
        app_settings = dict(stored.get(app.name) or {})
        output = dict(app_settings.get("automation_output") or {})
        if chat is None:
            output.pop(workspace_id, None)
        else:
            output[workspace_id] = chat
        app_settings["automation_output"] = output
        return {**stored, app.name: app_settings}

    await store.change_settings(user_id, change)
    name = channel_settings.chat_name(app, linked[app.name]) if chat else None
    return {"address": chat, "name": name}


async def _resolve(
    user_id: str,
    entry: str,
    workspace_id: str | None,
    linked: dict[str, dict[str, Any]],
    stored: dict[str, Any],
) -> dict[str, Any]:
    """One delivery entry: the chat it reaches, or why it reaches none."""
    name = _app_of(entry)
    app = apps.get(name)
    refused = {"entry": entry, "address": None, "name": None, "ok": False}
    if app is None or not app.configured():
        return {**refused, "message": _not_here(name)}
    identity = linked.get(name)
    if identity is None:
        return {**refused, "message": _not_linked(app)}
    if ":" in entry:
        address = channel_settings.canonical(app, entry)
        if address is None:
            return {
                **refused,
                "message": f"Only your direct messages can be reached on {app.label}.",
            }
    else:
        address = _default_chat(stored, app, workspace_id)["address"]
    return {
        "entry": entry,
        "address": address,
        "name": channel_settings.chat_name(app, identity),
        "ok": True,
        "message": None,
    }


async def check_target(user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    linked = await _linked(user_id)
    _, stored = await store.read_settings(user_id)
    found = await _resolve(
        user_id, str(body.get("address") or ""), None, linked, stored
    )
    return {k: found[k] for k in ("ok", "address", "name", "message")}


async def start_run(user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    execution_id = str(body.get("execution_id") or "")
    if not execution_id:
        raise Answer(400, {"code": "invalid", "message": "execution_id is missing."})
    earlier = await store.automation_run(execution_id)
    if earlier is not None:
        if earlier["user_id"] != user_id:
            raise Answer(404, {"code": "not_found", "message": "No such run."})
        return {"targets": earlier["targets"]}
    linked = await _linked(user_id)
    _, stored = await store.read_settings(user_id)
    workspace_id = body.get("workspace_id")
    entries = [e for e in body.get("entries") or [] if isinstance(e, str) and e]
    resolved = [
        await _resolve(user_id, e, workspace_id, linked, stored)
        for e in dict.fromkeys(entries)
    ]
    run = await store.start_automation_run(
        execution_id,
        user_id,
        str(body.get("automation_name") or ""),
        body.get("thread_id"),
        resolved,
    )
    return {"targets": run["targets"]}


def _notice(name: str, status: str) -> str:
    what = f'Automation "{name}"' if name else "An automation"
    return f"{what} {'was stopped' if status == 'stopped' else 'failed'} before it finished."


async def finish_run(
    user_id: str, execution_id: str, body: dict[str, Any]
) -> dict[str, Any]:
    run = await store.automation_run(execution_id)
    if run is None or run["user_id"] != user_id:
        raise Answer(404, {"code": "not_found", "message": "No such run."})
    if run["finish"] is not None:
        return {"targets": run["finish"]}
    targets = run["targets"] or []
    if not await store.claim_finish(execution_id, FINISH_HOLD_SECONDS):
        # Another finish is posting: its rows read as still posting.
        return {
            "targets": [
                {
                    "entry": t["entry"],
                    "address": t.get("address"),
                    "name": t.get("name"),
                    "reached": False,
                    "via": None,
                    "error": None if t.get("ok") else t.get("message"),
                }
                for t in targets
            ]
        }
    status = body.get("status")
    final_text = body.get("final_text") or ""
    wrote = await store.execution_wrote_to(execution_id)
    linked = await _linked(user_id)
    rows: list[dict[str, Any]] = []
    posted: dict[str, tuple[str | None, str | None]] = {}
    for t in targets:
        row = {
            "entry": t["entry"],
            "address": t.get("address"),
            "name": t.get("name"),
            "reached": False,
            "via": None,
            "error": None,
        }
        if not t.get("ok"):
            rows.append({**row, "error": t.get("message") or "Not delivered."})
            continue
        address = t["address"]
        row["reached"] = address in wrote
        if status == "completed" and row["reached"]:
            row["via"] = "agent"
            rows.append(row)
            continue
        text = (
            final_text
            if status == "completed"
            else _notice(run["automation_name"], status)
        )
        if status == "completed" and not final_text.strip():
            rows.append({**row, "error": "The run ended with no answer to post."})
            continue
        if address not in posted:
            posted[address] = await _post(linked, address, text)
        via, error, path = posted[address]
        rows.append(
            {
                **row,
                "via": via
                if via is None
                else ("fallback" if status == "completed" else "notice"),
                "error": error,
                **({"path": path} if path else {}),
            }
        )
    await store.save_finish(execution_id, rows, body.get("thread_id"))
    return {"targets": rows}


async def _post(
    linked: dict[str, dict[str, Any]], address: str, text: str
) -> tuple[str | None, str | None, str | None]:
    """Post ``text`` to an address; answers (``"posted"``, None, path) or
    (None, why, None). The path is the reply window's, for an app with one:
    ``window`` when it went, ``template`` or ``held`` when it waits for the
    user's reply."""
    app = apps.get(_app_of(address))
    identity = linked.get(app.name) if app else None
    if app is None or identity is None:
        return None, "The chat is no longer linked.", None
    try:
        bot: Bot = await bots.of(app, identity["bot_id"])
        held = await window.hold(app, bot, identity, text, [])
        if held is not None:
            return "posted", None, held.path
        await app.send_text(bot, identity["chat_id"], text)
    except bots.NoBot as e:
        return None, str(e), None
    except backend.BackendError:
        return None, "The bot's token could not be read.", None
    except SendFailed as e:
        return None, e.message, None
    return "posted", None, "window" if app.reply_window is not None else None


def cli(app_name: str) -> dict[str, Any]:
    app = apps.get(app_name)
    label = app.label if app else app_name
    return {
        "exit_code": 2,
        "stdout": "",
        "stderr": f"{label} has no `la {app_name}` commands here; use send_message to message the user.\n",
    }
