"""The user's chat-app settings (``channels.json``), as the gateway keeps them.

Stored as written, per app, beside a version; what a reader is answered
fills every linked app's defaults, and a save is checked against the chats
the user has and stored only over the version the writer read. The schema
is the server's (``src/server/agent_files/channels.py``): ``default``, then
per app ``preferred``, ``chats``, ``automation_output`` and
``agent_messages``.
"""

from __future__ import annotations

import copy
from typing import Any

from src.packs.channels import apps
from src.packs.channels.apps import App

DEFAULT = "default"
_APP_KEYS = ("preferred", "chats", "automation_output", "agent_messages")


class Problems(Exception):
    """A save that can't be stored, with each field and why."""

    def __init__(self, problems: list[dict[str, str]]) -> None:
        super().__init__(problems[0]["message"] if problems else "invalid")
        self.problems = problems


def canonical(app: App, address: Any) -> str | None:
    """The chat an address names on ``app``, as the gateway files it, or
    None for one that is not the user's. Only the user's direct messages are
    a chat here: ``<app>``, ``<app>:@me`` or the chat's own id."""
    if not isinstance(address, str):
        return None
    name, _, rest = address.strip().partition(":")
    if name.lower() != app.name:
        return None
    if rest in ("", "@me"):
        return apps.address(app.name)
    return None


def chat_name(app: App, identity: dict[str, Any]) -> str:
    who = identity.get("username")
    return f"{app.label} DM (@{who})" if who else f"{app.label} DM"


def render(stored: dict[str, Any], linked: list[str]) -> dict[str, Any]:
    """The settings as a reader sees them: ``default``, then every linked app
    with its defaults filled."""
    out: dict[str, Any] = {DEFAULT: {"workspace_id": None}}
    default = stored.get(DEFAULT)
    if isinstance(default, dict):
        out[DEFAULT] = {"workspace_id": default.get("workspace_id")}
    for name in linked:
        app = stored.get(name) if isinstance(stored.get(name), dict) else {}
        messages = (
            app.get("agent_messages")
            if isinstance(app.get("agent_messages"), dict)
            else {}
        )
        out[name] = {
            "preferred": app.get("preferred"),
            "chats": copy.deepcopy(app.get("chats") or {}),
            "automation_output": dict(app.get("automation_output") or {}),
            "agent_messages": {
                "enabled": messages.get("enabled", True) is not False,
                "allowed": list(messages.get("allowed") or []),
            },
        }
    return out


def app_settings(stored: dict[str, Any], name: str) -> dict[str, Any]:
    """One app's settings with their defaults filled."""
    return render(stored, [name])[name]


def _check_address(
    app: App, value: Any, field: str, problems: list[dict[str, str]], *, nullable: bool
) -> str | None:
    if value is None and nullable:
        return None
    address = canonical(app, value)
    if address is None:
        problems.append(
            {
                "field": field,
                "message": f"{value!r} is not one of your {app.label} chats; "
                f"use an address from available.json",
            }
        )
    return address


def _workspace(value: Any, field: str, problems: list[dict[str, str]]) -> Any:
    if value is None or isinstance(value, str):
        return value
    problems.append({"field": field, "message": "must be a workspace id or null"})
    return None


def checked(written: dict[str, Any], linked: list[str]) -> dict[str, Any]:
    """``written`` as stored, every address canonical. Raises ``Problems``
    naming every field that can't be."""
    problems: list[dict[str, str]] = []
    out: dict[str, Any] = {}
    for key, value in written.items():
        if key == DEFAULT:
            if not isinstance(value, dict):
                problems.append(
                    {"field": key, "message": "must be an object with workspace_id"}
                )
                continue
            out[key] = {
                "workspace_id": _workspace(
                    value.get("workspace_id"), f"{key}.workspace_id", problems
                )
            }
            continue
        app = apps.get(key)
        if app is None or key not in linked:
            problems.append({"field": key, "message": "not a connected app here"})
            continue
        if not isinstance(value, dict):
            problems.append({"field": key, "message": "must be a JSON object"})
            continue
        for extra in sorted(set(value) - set(_APP_KEYS)):
            problems.append(
                {"field": f"{key}.{extra}", "message": "not a setting here"}
            )
        chats: dict[str, Any] = {}
        for address, binding in (value.get("chats") or {}).items():
            field = f'{key}.chats["{address}"]'
            chat = _check_address(app, address, field, problems, nullable=False)
            if not isinstance(binding, dict):
                problems.append(
                    {"field": field, "message": "must be an object with workspace_id"}
                )
                continue
            if chat is not None:
                chats[chat] = {
                    "workspace_id": _workspace(
                        binding.get("workspace_id"), f"{field}.workspace_id", problems
                    )
                }
        output: dict[str, str] = {}
        for ws, address in (value.get("automation_output") or {}).items():
            chat = _check_address(
                app, address, f"{key}.automation_output.{ws}", problems, nullable=False
            )
            if chat is not None:
                output[ws] = chat
        messages = value.get("agent_messages") or {}
        enabled = messages.get("enabled", True) if isinstance(messages, dict) else True
        if not isinstance(enabled, bool):
            problems.append(
                {
                    "field": f"{key}.agent_messages.enabled",
                    "message": "must be true or false",
                }
            )
        allowed = [
            chat
            for i, address in enumerate(
                messages.get("allowed") or [] if isinstance(messages, dict) else []
            )
            if (
                chat := _check_address(
                    app,
                    address,
                    f"{key}.agent_messages.allowed[{i}]",
                    problems,
                    nullable=False,
                )
            )
        ]
        out[key] = {
            "preferred": _check_address(
                app, value.get("preferred"), f"{key}.preferred", problems, nullable=True
            ),
            "chats": chats,
            "automation_output": output,
            "agent_messages": {
                "enabled": enabled is not False,
                "allowed": list(dict.fromkeys(allowed)),
            },
        }
    if problems:
        raise Problems(problems)
    return out


def changes(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """What a save changes, one line each, for the writer."""
    lines: list[str] = []
    if before.get(DEFAULT, {}).get("workspace_id") != after.get(DEFAULT, {}).get(
        "workspace_id"
    ):
        lines.append(
            f"default workspace: {after[DEFAULT].get('workspace_id') or 'All workspaces'}"
        )
    for key, new in after.items():
        if key == DEFAULT:
            continue
        old = before.get(key) or {}
        if old.get("preferred") != new["preferred"]:
            lines.append(
                f"{key} preferred chat: {new['preferred'] or 'direct messages'}"
            )
        for address in sorted(set(old.get("chats") or {}) | set(new["chats"])):
            was, now = (old.get("chats") or {}).get(address), new["chats"].get(address)
            if now is None:
                lines.append(f"{key} chat {address}: follows default")
            elif was is None or was.get("workspace_id") != now.get("workspace_id"):
                lines.append(
                    f"{key} chat {address}: workspace {now.get('workspace_id') or 'All workspaces'}"
                )
        for ws in sorted(
            set(old.get("automation_output") or {}) | set(new["automation_output"])
        ):
            was, now = (
                (old.get("automation_output") or {}).get(ws),
                new["automation_output"].get(ws),
            )
            if was != now:
                lines.append(
                    f"{key} automation output for workspace {ws}: {now or 'removed'}"
                )
        old_messages = old.get("agent_messages") or {}
        if old_messages.get("enabled") != new["agent_messages"]["enabled"]:
            lines.append(
                f"{key} agent messages: {'on' if new['agent_messages']['enabled'] else 'off'}"
            )
        if list(old_messages.get("allowed") or []) != new["agent_messages"]["allowed"]:
            lines.append(
                f"{key} allowed chats: {', '.join(new['agent_messages']['allowed']) or 'none'}"
            )
    return lines
