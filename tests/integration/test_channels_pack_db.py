"""The channels pack against real PostgreSQL: its migration chain, the rows
every worker shares (a link code used once and only in time, an update
recorded once, settings saved over the version read, a send recorded once,
an automation finish taken by one caller), and an inbound message that
creates a ``platform=telegram`` thread which the next message continues.

Collected only where the pack runs (``LANGALPHA_TEST_PACK_ROOTS=packs``,
``channels`` in ``LANGALPHA_TEST_PACKS``)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from psycopg.rows import dict_row

import src.packs as packs

if "channels" not in packs.available_packs():
    pytest.skip("the channels pack is not loaded", allow_module_level=True)

from src.packs.channels import backend, inbound, store  # noqa: E402
from src.packs.channels.apps import DEPLOYMENT, Bot, Inbound  # noqa: E402

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.pack("channels"),
]

TABLES = {
    "channel_bots",
    "channel_identities",
    "channel_link_codes",
    "channel_settings",
    "channel_updates",
    "channel_sends",
    "channel_automation_runs",
    "channel_held",
}


async def _sql(query: str, params: tuple = ()) -> list[dict[str, Any]]:
    # One connection at a time: the shared server may have few to spare.
    async with (
        store.get_db_connection() as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        await cur.execute(query, params)
        return await cur.fetchall() if cur.description else []


async def test_the_chain_builds_its_tables(patched_get_db_connection):
    rows = await _sql(
        "SELECT table_name FROM information_schema.tables WHERE table_name LIKE %s",
        ("channel_%",),
    )
    assert TABLES <= {r["table_name"] for r in rows}
    assert await _sql("SELECT version_num FROM alembic_version_channels")


async def test_a_link_code_works_once_and_only_in_time(seed_user):
    user = seed_user["user_id"]
    await store.create_code(user, "telegram", DEPLOYMENT, "a" * 64, 600)
    assert await store.claim_code("telegram", "999", "a" * 64) is None  # another bot's
    assert await store.claim_code("telegram", DEPLOYMENT, "a" * 64) == user
    assert await store.claim_code("telegram", DEPLOYMENT, "a" * 64) is None

    await store.create_code(user, "telegram", DEPLOYMENT, "b" * 64, 600)
    await _sql(
        "UPDATE channel_link_codes SET expires_at = now() - interval '1 second' WHERE code_hash = %s",
        ("b" * 64,),
    )
    assert await store.claim_code("telegram", DEPLOYMENT, "b" * 64) is None

    # A new code retires the user's unused one.
    await store.create_code(user, "telegram", DEPLOYMENT, "c" * 64, 600)
    await store.create_code(user, "telegram", DEPLOYMENT, "d" * 64, 600)
    assert await store.claim_code("telegram", DEPLOYMENT, "c" * 64) is None
    assert await store.claim_code("telegram", DEPLOYMENT, "d" * 64) == user


async def test_an_update_is_recorded_once_and_held_by_one_worker(seed_user):
    assert (
        await store.record_update("telegram", DEPLOYMENT, "1", {"update_id": 1}) is True
    )
    assert (
        await store.record_update("telegram", DEPLOYMENT, "1", {"update_id": 1})
        is False
    )
    held = await store.claim_update("telegram", DEPLOYMENT, "1", 60)
    assert held is not None and held["payload"] == {"update_id": 1}
    assert await store.claim_update("telegram", DEPLOYMENT, "1", 60) is None
    await store.finish_update("telegram", DEPLOYMENT, "1")
    assert await store.claim_update("telegram", DEPLOYMENT, "1", 60) is None


async def test_settings_save_only_over_the_version_read(seed_user):
    user = seed_user["user_id"]
    assert await store.read_settings(user) == (0, {})
    assert await store.save_settings(user, 0, {"telegram": {"preferred": None}}) == 1
    assert await store.save_settings(user, 0, {"telegram": {}}) is None
    assert await store.read_settings(user) == (1, {"telegram": {"preferred": None}})


async def test_a_send_is_recorded_once_and_read_by_its_run(seed_user):
    user = seed_user["user_id"]
    fields = {
        "run_id": "r1",
        "thread_id": None,
        "execution": None,
        "app": "telegram",
        "address": "telegram:@me",
        "chat_id": "42",
    }
    assert await store.begin_send(user, "t:c1", fields) is None
    earlier = await store.begin_send(user, "t:c1", fields)
    assert earlier is not None and earlier["status"] == "sending"
    assert await store.run_wrote_to("r1", "telegram", "42") is False
    await store.finish_send(user, "t:c1", True, {"status": "sent"})
    assert (await store.begin_send(user, "t:c1", fields))["status"] == "done"
    assert await store.run_wrote_to("r1", "telegram", "42") is True


async def test_past_the_window_a_send_is_held_until_the_user_writes(seed_user):
    user = seed_user["user_id"]
    await store.link(
        user,
        "whatsapp",
        DEPLOYMENT,
        "4915112345",
        "4915112345",
        username=None,
        display_name="Ada",
    )
    day = 24 * 3600
    # Linking is a message from the user: the window is open.
    assert await store.hold(user, "whatsapp", day, "now", []) is None
    await _sql(
        "UPDATE channel_identities SET last_inbound_at = now() - interval '25 hours' "
        "WHERE user_id = %s AND app = 'whatsapp'",
        (user,),
    )
    first = await store.hold(user, "whatsapp", day, "one", [{"path": "a.pdf"}])
    assert first is not None and first[1] is True  # this one sends the notice
    second = await store.hold(user, "whatsapp", day, "two", [])
    assert second is not None and second[1] is False  # one notice serves both
    await store.unnotice(first[0])
    third = await store.hold(user, "whatsapp", day, "three", [])
    assert third[1] is True  # the notice did not go, so the next tries again

    taken = await store.reopen("whatsapp", DEPLOYMENT, "4915112345")
    assert [(r["text"], r["files"]) for r in taken] == [
        ("one", [{"path": "a.pdf"}]),
        ("two", []),
        ("three", []),
    ]
    assert await store.reopen("whatsapp", DEPLOYMENT, "4915112345") == []
    assert await store.hold(user, "whatsapp", day, "open again", []) is None

    await store.hold_again(user, "whatsapp", taken[1:])
    assert [
        r["text"] for r in await store.reopen("whatsapp", DEPLOYMENT, "4915112345")
    ] == [
        "two",
        "three",
    ]
    await _sql(
        "UPDATE channel_identities SET last_inbound_at = now() - interval '25 hours' "
        "WHERE user_id = %s AND app = 'whatsapp'",
        (user,),
    )
    await store.hold(user, "whatsapp", day, "dropped with the link", [])
    assert await store.unlink(user, "whatsapp")
    assert await _sql("SELECT 1 FROM channel_held WHERE user_id = %s", (user,)) == []


async def test_one_caller_takes_an_automation_finish(seed_user):
    user = seed_user["user_id"]
    await store.start_automation_run(
        "e1", user, "Brief", None, [{"entry": "telegram", "ok": True}]
    )
    again = await store.start_automation_run("e1", user, "Other", None, [])
    assert again["automation_name"] == "Brief"
    assert await store.claim_finish("e1", 60) is True
    assert await store.claim_finish("e1", 60) is False
    await store.save_finish("e1", [{"entry": "telegram", "via": "agent"}], None)
    assert (await store.automation_run("e1"))["finish"] == [
        {"entry": "telegram", "via": "agent"}
    ]


class _App:
    name = "telegram"
    label = "Telegram"
    reply_window = None

    def __init__(self) -> None:
        self.sent: list[str] = []

    def configured(self) -> bool:
        return True

    async def send_text(self, bot, chat_id, text):
        self.sent.append(text)
        return ["1"]

    async def typing(self, bot, chat_id):
        return None


def _message(text: str, update_id: str) -> Inbound:
    return Inbound(update_id, "42", True, "42", "ada", "Ada", text, (), "7")


async def test_a_message_makes_a_telegram_thread_that_the_next_one_continues(
    seed_workspace, monkeypatch
):
    """The server's side of a turn, as far as threads go: it finds the
    conversation's thread by (platform, external id) or creates it."""
    from src.server.database.conversation import (
        create_thread,
        lookup_thread_by_external_id,
    )

    user = seed_workspace["user_id"]
    workspace = str(seed_workspace["workspace_id"])
    await store.link(
        user, "telegram", DEPLOYMENT, "42", "42", username="ada", display_name="Ada"
    )
    bodies: list[dict[str, Any]] = []

    async def home_workspace(user_id):
        return workspace

    async def turn(user_id, body, thread_id=None):
        bodies.append(body)
        found = await lookup_thread_by_external_id(
            body["platform"], body["external_thread_id"], user_id
        )
        if found is None:
            found = str(uuid.uuid4())
            await create_thread(
                found,
                body["workspace_id"],
                "completed",
                platform=body["platform"],
                external_id=body["external_thread_id"],
            )
        yield backend.Frame(
            "metadata", {"thread_id": found, "run_id": str(uuid.uuid4())}
        )
        yield backend.Frame(
            "message_chunk",
            {"content_type": "text", "content": f"answer {len(bodies)}"},
        )
        yield backend.Frame("run_end", {"outcome": "completed"})

    monkeypatch.setattr(backend, "home_workspace", home_workspace)
    monkeypatch.setattr(backend, "turn", turn)
    app = _App()
    via = inbound.Via(app, Bot(DEPLOYMENT, "1:t", "s"))
    await inbound._handle(via, _message("first", "1"))
    await inbound._handle(via, _message("second", "2"))

    assert app.sent == ["answer 1", "answer 2"]
    assert bodies[0]["external_thread_id"] == bodies[1]["external_thread_id"]
    thread = await lookup_thread_by_external_id(
        "telegram", bodies[0]["external_thread_id"], user
    )
    assert thread is not None
    identity = await store.identity("telegram", DEPLOYMENT, "42")
    assert identity["conversations"]["home"]["thread_id"] == thread
