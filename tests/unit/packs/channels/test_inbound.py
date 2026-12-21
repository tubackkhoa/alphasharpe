"""A message to the bot: linked by its code, made a turn in the chat's
conversation, and answered unless the agent already wrote to the chat."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.packs.channels import backend, inbound, store
from src.packs.channels.apps import DEPLOYMENT, Bot, Inbound
from src.packs.channels.apps.telegram import Telegram

from .fakes import USER, install

pytestmark = pytest.mark.pack("channels")


def run(coro):
    return asyncio.run(coro)


def message(text: str, update_id: str = "1") -> Inbound:
    return Inbound(
        update_id=update_id,
        chat_id="42",
        direct=True,
        sender_id="42",
        username="ada",
        display_name="Ada",
        text=text,
        files=(),
        message_id="7",
    )


@pytest.fixture
def world(monkeypatch):
    app, rows = install(monkeypatch)
    via = inbound.Via(app, app.deployment_bot())
    turns: list[dict[str, Any]] = []
    frames: list[list[backend.Frame]] = []

    async def identity(app_name, bot_id, external_user_id):
        found = rows.identities.get(app_name)
        return found if found and found["bot_id"] == bot_id else None

    async def update_conversations(app_name, bot_id, external_user_id, change):
        row = rows.identities[app_name]
        row["conversations"] = change(dict(row["conversations"]))
        return row["conversations"]

    async def home_workspace(user_id):
        return "home-ws"

    async def turn(user_id, body, thread_id=None):
        turns.append({"user_id": user_id, "thread_id": thread_id, **body})
        for frame in frames.pop(0) if frames else []:
            yield frame

    monkeypatch.setattr(store, "identity", identity)
    monkeypatch.setattr(store, "update_conversations", update_conversations)
    monkeypatch.setattr(backend, "home_workspace", home_workspace)
    monkeypatch.setattr(backend, "turn", turn)
    return app, rows, via, turns, frames


def answer(
    text: str, run_id: str = "r1", thread_id: str = "th-1"
) -> list[backend.Frame]:
    return [
        backend.Frame("metadata", {"thread_id": thread_id, "run_id": run_id}),
        backend.Frame(
            "message_chunk",
            {"thread_id": thread_id, "content_type": "reasoning", "content": "hmm"},
        ),
        backend.Frame(
            "message_chunk",
            {"thread_id": thread_id, "content_type": "text", "content": text},
        ),
        backend.Frame("run_end", {"thread_id": thread_id, "outcome": "completed"}),
    ]


# -- linking --------------------------------------------------------------------------------


def test_an_unlinked_sender_is_told_how_to_link(world):
    app, _, via, turns, _ = world
    run(inbound._handle(via, message("hello")))
    assert "isn't linked" in app.sent[-1][2]
    assert turns == []


def test_a_code_links_once(world, monkeypatch):
    app, rows, via, _, _ = world
    codes = {inbound.hash_code("good"): USER}
    linked = []

    async def claim_code(app_name, bot_id, code_hash):
        assert bot_id == DEPLOYMENT
        return codes.pop(code_hash, None)

    async def link(user_id, app_name, bot_id, external_user_id, chat_id, **who):
        linked.append((user_id, app_name, bot_id, external_user_id, chat_id, who))

    monkeypatch.setattr(store, "claim_code", claim_code)
    monkeypatch.setattr(store, "link", link)
    run(inbound._handle(via, message("/start good")))
    assert linked == [
        (
            USER,
            "telegram",
            DEPLOYMENT,
            "42",
            "42",
            {"username": "ada", "display_name": "Ada"},
        )
    ]
    assert app.sent[-1][2].startswith("Linked.")
    run(inbound._handle(via, message("/start good")))
    assert "expired or was already used" in app.sent[-1][2]
    assert len(linked) == 1


def test_a_redelivered_update_starts_nothing(monkeypatch):
    install(monkeypatch)
    seen: set[str] = set()
    scheduled = []

    async def record_update(app_name, bot_id, update_id, payload):
        new = update_id not in seen
        seen.add(update_id)
        return new

    monkeypatch.setattr(store, "record_update", record_update)
    monkeypatch.setattr(inbound, "schedule", lambda *a: scheduled.append(a))
    tg, bot = Telegram(), Bot(DEPLOYMENT, "1:t", "s")
    payload = {"update_id": 5, "message": {}}
    run(inbound.receive(tg, bot, payload))
    run(inbound.receive(tg, bot, payload))
    assert scheduled == [("telegram", DEPLOYMENT, "5")]


# -- turns ------------------------------------------------------------------------------------


def test_a_message_becomes_a_turn_and_its_answer_is_posted(world):
    app, rows, via, turns, frames = world
    rows.link()
    frames.append(answer("pong"))
    run(inbound._handle(via, message("ping", update_id="10")))
    body = turns[0]
    assert body["platform"] == "telegram"
    assert body["workspace_id"] == "home-ws"
    assert body["external_thread_id"].startswith("42:")
    assert body["messages"] == [{"role": "user", "content": "ping"}]
    assert "Surface telegram" in body["surface_rules"]
    assert app.sent[-1][2] == "pong"
    # The conversation now knows its thread, and a follow-up continues it.
    assert rows.identities["telegram"]["conversations"]["home"]["thread_id"] == "th-1"
    frames.append(answer("again"))
    run(inbound._handle(via, message("more", update_id="11")))
    assert turns[1]["external_thread_id"] == body["external_thread_id"]
    assert turns[1]["request_key"] != body["request_key"]


def test_each_model_message_is_its_own_paragraph(world):
    app, rows, via, _, frames = world
    rows.link()
    frames.append(
        [
            backend.Frame(
                "message_chunk",
                {"id": "m1", "content_type": "text", "content": "First"},
            ),
            backend.Frame(
                "message_chunk",
                {"id": "m1", "content_type": "text", "content": " part."},
            ),
            backend.Frame(
                "message_chunk",
                {"id": "m2", "content_type": "text", "content": "Second."},
            ),
        ]
    )
    run(inbound._handle(via, message("ping")))
    assert app.sent[-1][2] == "First part.\n\nSecond."


def test_the_same_update_asks_with_the_same_request_key(world):
    _, rows, via, turns, frames = world
    rows.link()
    frames.extend([answer("a"), answer("a")])
    run(inbound._handle(via, message("ping", update_id="10")))
    run(inbound._handle(via, message("ping", update_id="10")))
    assert turns[0]["request_key"] == turns[1]["request_key"]


def test_the_answer_is_not_repeated_when_the_agent_sent_text(world):
    app, rows, via, _, frames = world
    rows.link()
    rows.wrote.add(("r1", "42"))
    frames.append(answer("the same thing again"))
    run(inbound._handle(via, message("ping")))
    assert app.sent == []


def test_a_stopped_or_steered_turn_posts_nothing(world):
    app, rows, via, _, frames = world
    rows.link()
    frames.append(
        [
            backend.Frame("metadata", {"thread_id": "th", "run_id": "r"}),
            backend.Frame("message_chunk", {"content_type": "text", "content": "half"}),
            backend.Frame("run_end", {"outcome": "cancelled"}),
        ]
    )
    frames.append([backend.Frame("steered", {"thread_id": "th"})])
    run(inbound._handle(via, message("one", update_id="1")))
    run(inbound._handle(via, message("two", update_id="2")))
    assert app.sent == []


def test_a_question_is_posted_and_its_answer_resumes_the_turn(world):
    app, rows, via, turns, frames = world
    rows.link()
    frames.append(
        [
            backend.Frame("metadata", {"thread_id": "th-1", "run_id": "r1"}),
            backend.Frame(
                "interrupt",
                {
                    "thread_id": "th-1",
                    "interrupt_id": "iid",
                    "action_requests": [
                        {
                            "type": "ask_user_question",
                            "question": "Which metal?",
                            "options": ["Gold", "Silver"],
                        }
                    ],
                },
            ),
        ]
    )
    run(inbound._handle(via, message("ask me")))
    assert "Which metal?" in app.sent[-1][2] and "2. Silver" in app.sent[-1][2]
    frames.append(answer("SILVER"))
    run(inbound._handle(via, message("2", update_id="2")))
    resumed = turns[-1]
    assert resumed["thread_id"] == "th-1"
    assert resumed["hitl_response"] == {
        "iid": {"decisions": [{"type": "approve", "message": "Silver"}]}
    }
    assert app.sent[-1][2] == "SILVER"


def test_a_failure_is_said(world):
    app, rows, via, _, frames = world
    rows.link()
    frames.append([backend.Frame("error", {"message": "model unavailable"})])
    run(inbound._handle(via, message("ping")))
    assert app.sent[-1][2] == "Something went wrong: model unavailable"


def test_a_lost_create_race_is_sent_again_and_joins_the_thread(world, monkeypatch):
    app, rows, via, turns, frames = world
    rows.link()
    monkeypatch.setattr(inbound, "_RACE_PAUSE", 0)
    frames.append(
        [
            backend.Frame(
                "error", {"error_type": "external_id_conflict", "error": "taken"}
            )
        ]
    )
    frames.append([backend.Frame("steered", {})])
    run(inbound._handle(via, message("second of an album", update_id="3")))
    assert len(turns) == 2
    assert turns[0]["external_thread_id"] == turns[1]["external_thread_id"]
    assert turns[0]["request_key"] != turns[1]["request_key"]
    assert app.sent == []


# -- conversations --------------------------------------------------------------------------------


def test_a_conversation_starts_over_after_four_idle_hours_or_in_another_workspace():
    now = datetime.now(UTC)
    first = inbound._pick({}, None, now)
    key = first["home"]["key"]
    assert first["current"] == "home"
    assert inbound._pick(first, None, now + timedelta(hours=3))["home"]["key"] == key
    assert inbound._pick(first, None, now + timedelta(hours=5))["home"]["key"] != key
    ws = inbound._pick(first, "ws-1", now)
    assert ws["current"] == "workspace" and ws["home"]["key"] == key
    assert inbound._pick(ws, "ws-2", now)["workspace"]["key"] != ws["workspace"]["key"]


def test_new_starts_a_fresh_conversation(world):
    app, rows, via, turns, frames = world
    rows.link()
    frames.extend([answer("a"), answer("b")])
    run(inbound._handle(via, message("one", update_id="1")))
    run(inbound._handle(via, message("/new", update_id="2")))
    assert "New conversation" in app.sent[-1][2]
    run(inbound._handle(via, message("two", update_id="3")))
    assert turns[0]["external_thread_id"] != turns[1]["external_thread_id"]
