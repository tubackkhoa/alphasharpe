"""The 24-hour reply window, as WhatsApp has it: inside it a send goes as it
is; outside it the send waits, the user gets the notice, and what waited goes
out when they next write. An app without a window never asks."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from src.packs.channels import apps, backend, gateway, inbound, store
from src.packs.channels.apps import Inbound, SendFailed

from .fakes import USER, FakeApp, install

pytestmark = pytest.mark.pack("channels")


def run(coro):
    return asyncio.run(coro)


class WindowApp(FakeApp):
    name = "whatsapp"
    label = "WhatsApp"
    vault_secret = ""
    reply_window = timedelta(hours=24)


@pytest.fixture
def world(monkeypatch):
    _, rows = install(monkeypatch)
    app = WindowApp()
    monkeypatch.setattr(apps, "all_apps", lambda: {"whatsapp": app})
    rows.link(app="whatsapp", chat_id="4915112345")
    state: dict[str, Any] = {
        "open": True,
        "held": [],
        "unnoticed": [],
        "again": [],
        "reopened": [],
    }

    async def hold(user_id, app_name, window_seconds, text, files):
        assert window_seconds < 24 * 3600  # closed a little early
        if state["open"]:
            return None
        notice = not any(h["noticed"] for h in state["held"])
        state["held"].append(
            {
                "id": len(state["held"]) + 1,
                "text": text,
                "files": files,
                "noticed": notice,
            }
        )
        return len(state["held"]), notice

    async def unnotice(held_id):
        state["unnoticed"].append(held_id)
        state["held"][held_id - 1]["noticed"] = False

    async def reopen(app_name, bot_id, external_user_id):
        state["reopened"].append(external_user_id)
        state["open"] = True
        taken, state["held"] = state["held"], []
        return taken

    async def hold_again(user_id, app_name, held):
        state["again"].extend(held)

    monkeypatch.setattr(store, "hold", hold)
    monkeypatch.setattr(store, "unnotice", unnotice)
    monkeypatch.setattr(store, "reopen", reopen)
    monkeypatch.setattr(store, "hold_again", hold_again)
    return app, rows, state


def send(**body) -> dict[str, Any]:
    return run(gateway.send(USER, {"target": "whatsapp:@me", **body}))


# -- a send ----------------------------------------------------------------------------


def test_inside_the_window_a_send_goes_as_it_is(world):
    app, _, state = world
    got = send(text="Done.", tool_call_id="c1", thread_id="t")
    assert got["status"] == "sent" and got["path"] == "window"
    assert app.sent == [("", "4915112345", "Done.")]
    assert app.notices == [] and state["held"] == []


def test_outside_it_the_template_goes_and_the_text_waits(world, monkeypatch):
    app, rows, state = world
    state["open"] = False
    got = send(
        text="Results are in.",
        files=[{"path": "out/report.pdf"}],
        workspace_id="ws-1",
        tool_call_id="c1",
        thread_id="t",
        run_id="r1",
    )
    assert got["status"] == "sent" and got["path"] == "template"
    assert "told an update is waiting" in got["message"]
    assert got["files"] == [
        {"path": "out/report.pdf", "status": "sent", "reason": None}
    ]
    assert app.notices == ["4915112345"] and app.sent == [] and app.files == []
    assert state["held"][0]["text"] == "Results are in."
    assert state["held"][0]["files"] == [
        {"path": "out/report.pdf", "workspace_id": "ws-1"}
    ]
    # It counts as written, so the turn's answer is not posted on top.
    assert run(store.run_wrote_to("r1", "whatsapp", "4915112345"))

    # A second send while the first waits needs no second notice.
    again = send(text="And one more.", tool_call_id="c2", thread_id="t")
    assert again["path"] == "template"
    assert app.notices == ["4915112345"]
    assert len(state["held"]) == 2


def test_a_notice_that_cannot_go_still_holds_the_text(world):
    app, _, state = world
    state["open"] = False
    app.refuse_notice = SendFailed(
        "No notice template is set (WHATSAPP_NOTICE_TEMPLATE)."
    )
    got = send(text="Results.")
    assert got["status"] == "sent" and got["path"] == "held"
    assert "WHATSAPP_NOTICE_TEMPLATE" in got["message"]
    assert state["unnoticed"] == [1]
    # The next hold tries the notice again.
    app.refuse_notice = None
    send(text="More.")
    assert app.notices == ["4915112345"]


def test_an_automation_finish_outside_the_window_records_the_template(world):
    app, rows, state = world
    run(gateway.start_run(USER, {"execution_id": "e1", "entries": ["whatsapp"]}))
    state["open"] = False
    got = run(
        gateway.finish_run(USER, "e1", {"status": "completed", "final_text": "Report"})
    )
    row = got["targets"][0]
    assert row["via"] == "fallback" and row["error"] is None
    assert row["path"] == "template"
    assert app.sent == [] and app.notices == ["4915112345"]
    assert state["held"][0]["text"] == "Report"


def test_an_automation_finish_inside_the_window_posts_the_text(world):
    app, _, _ = world
    run(gateway.start_run(USER, {"execution_id": "e2", "entries": ["whatsapp:@me"]}))
    got = run(
        gateway.finish_run(USER, "e2", {"status": "completed", "final_text": "Report"})
    )
    assert got["targets"][0]["path"] == "window"
    assert app.sent == [("", "4915112345", "Report")]


# -- the user's reply ------------------------------------------------------------------


def message(text: str) -> Inbound:
    return Inbound(
        update_id="wamid.7",
        chat_id="4915112345",
        direct=True,
        sender_id="4915112345",
        username=None,
        display_name="Ada",
        text=text,
    )


@pytest.fixture
def replying(world, monkeypatch):
    app, rows, state = world
    turns: list[dict[str, Any]] = []

    async def identity(app_name, bot_id, external_user_id):
        return rows.identities.get(app_name)

    async def update_conversations(app_name, bot_id, external_user_id, change):
        row = rows.identities[app_name]
        row["conversations"] = change(dict(row["conversations"]))
        return row["conversations"]

    async def home_workspace(user_id):
        return "home-ws"

    async def turn(user_id, body, thread_id=None):
        turns.append(body)
        return
        yield

    async def download(user_id, workspace_id, path, max_bytes):
        if path == "gone.csv":
            raise backend.BackendError("not found", 404)
        return b"data", "application/pdf"

    monkeypatch.setattr(store, "identity", identity)
    monkeypatch.setattr(store, "update_conversations", update_conversations)
    monkeypatch.setattr(backend, "home_workspace", home_workspace)
    monkeypatch.setattr(backend, "turn", turn)
    monkeypatch.setattr(backend, "download", download)
    return app, state, turns, inbound.Via(app, app.deployment_bot())


def test_the_reply_gets_what_waited_then_its_own_answer(replying):
    app, state, turns, via = replying
    state["open"] = False
    send(
        text="Results are in.", files=[{"path": "out/report.pdf"}], workspace_id="ws-1"
    )
    send(text="Second.", files=[{"path": "gone.csv"}])
    run(inbound._handle(via, message("thanks, what next?")))
    assert state["reopened"] == ["4915112345"]
    assert [s[2] for s in app.sent] == [
        "Results are in.",
        "Second.",
        "gone.csv could not be sent: not found.",
    ]
    assert app.files == [("4915112345", "report.pdf")]
    assert turns[0]["messages"] == [{"role": "user", "content": "thanks, what next?"}]
    assert turns[0]["platform"] == "whatsapp"
    assert "Surface whatsapp" in turns[0]["surface_rules"]


def test_a_tap_on_the_template_button_delivers_without_a_turn(replying):
    app, state, turns, via = replying
    state["open"] = False
    send(text="Results are in.")
    run(inbound._handle(via, message("")))
    assert [s[2] for s in app.sent] == ["Results are in."]
    assert turns == []


def test_what_cannot_be_sent_waits_for_the_next_message(replying):
    app, state, _, via = replying
    state["open"] = False
    send(text="One.")
    send(text="Two.")
    app.refuse = SendFailed("WhatsApp could not be reached.")
    run(inbound._handle(via, message("")))
    assert [h["text"] for h in state["again"]] == ["One.", "Two."]


# -- an app without a window -------------------------------------------------------------


def test_an_app_without_a_window_never_asks(monkeypatch):
    app, rows = install(monkeypatch)
    rows.link()

    async def refuse(*args, **kwargs):
        raise AssertionError("no window to ask about")

    monkeypatch.setattr(store, "hold", refuse)
    monkeypatch.setattr(store, "reopen", refuse)
    got = run(gateway.send(USER, {"target": "telegram:@me", "text": "hi"}))
    assert got["status"] == "sent" and "path" not in got
    run(gateway.start_run(USER, {"execution_id": "e1", "entries": ["telegram"]}))
    finished = run(
        gateway.finish_run(USER, "e1", {"status": "completed", "final_text": "x"})
    )
    assert "path" not in finished["targets"][0]
