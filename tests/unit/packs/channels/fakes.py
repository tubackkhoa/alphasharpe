"""An app and a store held in memory, for the gateway's and inbound's tests."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from src.packs.channels import apps, bots, store
from src.packs.channels.apps import DEPLOYMENT, Bot, SendFailed

USER = "user-1"


class FakeApp:
    name = "telegram"
    label = "Telegram"
    file_limit = 1024
    vault_secret = "TELEGRAM_BOT_TOKEN"
    reply_window = None

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.files: list[tuple[str, str]] = []
        self.notices: list[str] = []
        self.refuse: SendFailed | None = None
        self.refuse_notice: SendFailed | None = None

    def configured(self) -> bool:
        return True

    def deployment_bot(self) -> Bot:
        return Bot(DEPLOYMENT, "1:t", "s", "the_bot")

    async def send_text(self, bot: Bot, chat_id: str, text: str) -> list[str]:
        if self.refuse:
            raise self.refuse
        self.sent.append((bot.id, chat_id, text))
        return ["1"]

    async def send_file(self, bot, chat_id, name, data, mime) -> str:
        self.files.append((chat_id, name))
        return "2"

    async def send_notice(self, bot: Bot, chat_id: str) -> str:
        if self.refuse_notice:
            raise self.refuse_notice
        self.notices.append(chat_id)
        return "3"

    async def typing(self, bot, chat_id) -> None:
        return None

    async def username(self, bot) -> str:
        return "the_bot"

    def link_url(self, username: str, code: str) -> str:
        return f"https://t.me/{username}?start={code}"


class FakeStore:
    """The rows the gateway reads and writes, as dicts."""

    def __init__(self) -> None:
        self.identities: dict[str, dict[str, Any]] = {}
        self.settings: tuple[int, dict[str, Any]] = (0, {})
        self.sends: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.claimed: set[str] = set()
        self.wrote: set[tuple[str, str]] = set()

    def link(
        self, app: str = "telegram", chat_id: str = "42", bot_id: str = DEPLOYMENT
    ) -> None:
        self.identities[app] = {
            "app": app,
            "bot_id": bot_id,
            "external_user_id": chat_id,
            "user_id": USER,
            "chat_id": chat_id,
            "display_name": "Ada",
            "username": "ada",
            "conversations": {},
            "linked_at": datetime.now(UTC),
        }

    async def identities_of(self, user_id):
        return list(self.identities.values()) if user_id == USER else []

    async def identity_of(self, user_id, app):
        return self.identities.get(app) if user_id == USER else None

    async def read_settings(self, user_id):
        return self.settings

    async def save_settings(self, user_id, expected, settings):
        if expected != self.settings[0]:
            return None
        self.settings = (expected + 1, settings)
        return self.settings[0]

    async def begin_send(self, user_id, key, fields):
        if key in self.sends:
            return self.sends[key]
        self.sends[key] = {"status": "sending", "result": None, **fields}
        return None

    async def finish_send(self, user_id, key, has_text, result):
        self.sends[key].update(status="done", result=dict(result), has_text=has_text)
        if has_text:
            self.wrote.add((self.sends[key]["run_id"], self.sends[key]["chat_id"]))

    async def drop_send(self, user_id, key):
        self.sends.pop(key, None)

    async def run_wrote_to(self, run_id, app, chat_id):
        return (run_id, chat_id) in self.wrote

    async def automation_run(self, execution_id):
        return self.runs.get(execution_id)

    async def start_automation_run(
        self, execution_id, user_id, name, thread_id, targets
    ):
        self.runs.setdefault(
            execution_id,
            {
                "user_id": user_id,
                "automation_name": name,
                "targets": targets,
                "finish": None,
            },
        )
        return self.runs[execution_id]

    async def claim_finish(self, execution_id, hold):
        if execution_id in self.claimed:
            return False
        self.claimed.add(execution_id)
        return True

    async def save_finish(self, execution_id, rows, thread_id):
        self.runs[execution_id]["finish"] = rows

    async def execution_wrote_to(self, execution_id):
        return {
            s["address"]
            for s in self.sends.values()
            if s.get("execution") == execution_id and s.get("has_text")
        }


def install(monkeypatch) -> tuple[FakeApp, FakeStore]:
    app, rows = FakeApp(), FakeStore()
    monkeypatch.setattr(apps, "all_apps", lambda: {"telegram": app})
    for name in (
        "identities_of",
        "identity_of",
        "read_settings",
        "save_settings",
        "begin_send",
        "finish_send",
        "drop_send",
        "run_wrote_to",
        "automation_run",
        "start_automation_run",
        "claim_finish",
        "save_finish",
        "execution_wrote_to",
    ):
        monkeypatch.setattr(store, name, getattr(rows, name))

    async def of(found, bot_id):
        return found.deployment_bot()

    monkeypatch.setattr(bots, "of", of)
    return app, rows
