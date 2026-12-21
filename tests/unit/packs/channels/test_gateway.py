"""The ``/agent/*`` calls in the shapes the server's client reads
(``src/tools/messaging/tools.py``, ``services/channel_settings``,
``services/automations/delivery``), against an app and a store in memory."""

from __future__ import annotations

import asyncio

import pytest

from src.packs.channels import gateway
from src.packs.channels.apps import SendFailed

from .fakes import USER, install

pytestmark = pytest.mark.pack("channels")

SEND_KEYS = {"status", "code", "message", "address", "current", "duplicate", "files"}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def world(monkeypatch):
    return install(monkeypatch)


# -- targets ------------------------------------------------------------------------------


def test_targets_name_the_dm_once_linked(world):
    app, rows = world
    got = run(gateway.targets(USER, None))
    assert got["current"] is None and got["targets"] == []
    assert got["unavailable"][0]["platform"] == "telegram"
    assert got["unavailable"][0]["reason"] == "not_linked"

    rows.link()
    got = run(gateway.targets(USER, "telegram"))
    assert got["current"] == {"address": "telegram:@me"}
    assert got["targets"] == [
        {
            "address": "telegram:@me",
            "kind": "dm",
            "name": "Telegram DM (@ada)",
            "preferred": True,
        }
    ]


def test_messages_turned_off_leave_only_the_current_conversation(world):
    _, rows = world
    rows.link()
    rows.settings = (1, {"telegram": {"agent_messages": {"enabled": False}}})
    assert run(gateway.targets(USER, None))["unavailable"][0]["reason"] == "disabled"
    assert run(gateway.targets(USER, "telegram"))["targets"]


# -- send ----------------------------------------------------------------------------------


def _send(**body):
    return run(gateway.send(USER, {"thread_id": "t1", "run_id": "r1", **body}))


def test_a_send_outside_a_conversation_needs_a_target(world):
    got = _send(text="hi")
    assert set(got) == SEND_KEYS
    assert (got["status"], got["code"]) == ("failed", "no_conversation")


def test_a_send_to_an_unlinked_app_is_refused(world):
    got = _send(text="hi", target="telegram")
    assert (got["status"], got["code"], got["address"]) == (
        "failed",
        "not_linked",
        "telegram:@me",
    )


def test_only_the_dm_can_be_reached(world):
    world[1].link()
    got = _send(text="hi", target="telegram:-100123")
    assert (got["status"], got["code"]) == ("failed", "not_allowed")


def test_a_send_posts_text_and_files(world, monkeypatch):
    app, rows = world
    rows.link()
    from src.packs.channels import backend

    async def download(user_id, workspace_id, path, max_bytes):
        assert (user_id, workspace_id) == (USER, "ws-1")
        return b"data", "text/plain"

    monkeypatch.setattr(backend, "download", download)
    got = _send(
        text="the report",
        target="telegram",
        tool_call_id="c1",
        workspace_id="ws-1",
        files=[{"path": "out/report.txt"}],
    )
    assert set(got) == SEND_KEYS
    assert got["status"] == "sent" and got["current"] is False
    assert got["files"] == [
        {"path": "out/report.txt", "status": "sent", "reason": None}
    ]
    assert app.sent == [("", "42", "the report")]
    assert app.files == [("42", "report.txt")]


def test_a_retried_call_is_not_sent_twice(world):
    app, rows = world
    rows.link()
    first = _send(text="once", turn_platform="telegram", tool_call_id="c1")
    again = _send(text="once", turn_platform="telegram", tool_call_id="c1")
    assert first["status"] == "sent" and first["duplicate"] is False
    assert again["status"] == "sent" and again["duplicate"] is True
    assert len(app.sent) == 1


def test_a_call_still_delivering_reads_as_in_flight(world):
    _, rows = world
    rows.link()
    rows.sends["t1:c1"] = {"status": "sending", "result": None}
    got = _send(text="x", turn_platform="telegram", tool_call_id="c1")
    assert (got["status"], got["code"]) == ("unknown", "in_flight")


def test_a_failed_send_can_be_tried_again(world):
    app, rows = world
    rows.link()
    app.refuse = SendFailed(
        "Telegram refused it: Forbidden: bot was blocked by the user"
    )
    got = _send(text="x", target="telegram", tool_call_id="c1")
    assert got["status"] == "failed" and "blocked" in got["message"]
    assert "t1:c1" not in rows.sends
    app.refuse = None
    assert _send(text="x", target="telegram", tool_call_id="c1")["status"] == "sent"


def test_a_broken_connection_leaves_it_unknown(world):
    app, rows = world
    rows.link()
    app.refuse = SendFailed("The connection to Telegram broke.", unknown=True)
    assert _send(text="x", target="telegram", tool_call_id="c1")["status"] == "unknown"


# -- settings --------------------------------------------------------------------------------


def test_settings_read_and_save_by_version(world):
    _, rows = world
    rows.link()
    read = run(gateway.read_settings(USER))
    assert read["version"] == "0"
    assert set(read["settings"]["telegram"]) >= {
        "preferred",
        "chats",
        "automation_output",
        "agent_messages",
    }

    written = {"telegram": {"agent_messages": {"enabled": False, "allowed": []}}}
    saved = run(gateway.save_settings(USER, {"version": "0", "settings": written}))
    assert saved["version"] == "1" and saved["changes"]

    with pytest.raises(gateway.Answer) as stale:
        run(gateway.save_settings(USER, {"version": "0", "settings": written}))
    assert stale.value.status == 409


def test_a_bad_setting_names_its_field(world):
    world[1].link()
    with pytest.raises(gateway.Answer) as bad:
        run(
            gateway.save_settings(
                USER,
                {
                    "version": "0",
                    "settings": {"telegram": {"preferred": "telegram:-1"}},
                },
            )
        )
    assert bad.value.status == 400
    assert bad.value.body["problems"][0]["field"].startswith("telegram")


def test_available_and_automation_targets_list_linked_apps_only(world):
    assert run(gateway.available(USER)) == {"apps": {}}
    assert run(gateway.automation_targets(USER, None)) == {"apps": {}}
    world[1].link()
    chats = run(gateway.available(USER))["apps"]["telegram"]
    assert chats["chats"][0]["address"] == "telegram:@me" and chats["complete"] is True
    target = run(gateway.automation_targets(USER, "ws-1"))["apps"]["telegram"]
    assert (
        target["default"]["address"] == "telegram:@me"
        and target["default"]["via"] == "dm"
    )


# -- automation runs ----------------------------------------------------------------------------


def _start(entries=("telegram",)):
    return run(
        gateway.start_run(
            USER,
            {
                "execution_id": "e1",
                "workspace_id": "ws-1",
                "automation_name": "Brief",
                "entries": list(entries),
            },
        )
    )


def test_a_run_resolves_its_entries_once(world):
    world[1].link()
    got = _start(("telegram", "slack"))
    assert [(t["entry"], t["ok"]) for t in got["targets"]] == [
        ("telegram", True),
        ("slack", False),
    ]
    assert got["targets"][0]["address"] == "telegram:@me"
    assert _start(("telegram",)) == got


def test_a_finish_posts_the_answer_the_agent_did_not_send(world):
    app, rows = world
    rows.link()
    _start()
    got = run(
        gateway.finish_run(USER, "e1", {"status": "completed", "final_text": "Result"})
    )
    assert (
        got["targets"][0] | {"via": "fallback", "reached": False, "error": None}
        == got["targets"][0]
    )
    assert app.sent[-1][2] == "Result"
    # A retried finish answers what was done and posts nothing more.
    assert (
        run(
            gateway.finish_run(
                USER, "e1", {"status": "completed", "final_text": "Result"}
            )
        )
        == got
    )
    assert len(app.sent) == 1


def test_a_finish_after_the_agent_wrote_posts_nothing(world):
    app, rows = world
    rows.link()
    _start()
    _send(
        text="from the agent",
        target="telegram",
        tool_call_id="c1",
        automation_execution_id="e1",
    )
    got = run(
        gateway.finish_run(USER, "e1", {"status": "completed", "final_text": "Result"})
    )
    assert (got["targets"][0]["via"], got["targets"][0]["reached"]) == ("agent", True)
    assert [s[2] for s in app.sent] == ["from the agent"]


def test_a_failed_run_posts_its_notice(world):
    app, rows = world
    rows.link()
    _start()
    got = run(gateway.finish_run(USER, "e1", {"status": "failed"}))
    assert got["targets"][0]["via"] == "notice"
    assert app.sent[-1][2] == 'Automation "Brief" failed before it finished.'


def test_a_finish_another_worker_holds_reads_as_still_posting(world):
    _, rows = world
    rows.link()
    _start()
    rows.claimed.add("e1")
    row = run(
        gateway.finish_run(USER, "e1", {"status": "completed", "final_text": "x"})
    )["targets"][0]
    assert (row["reached"], row["error"]) == (False, None)


def test_an_unknown_run_is_not_found(world):
    with pytest.raises(gateway.Answer) as missing:
        run(gateway.finish_run(USER, "nope", {"status": "completed"}))
    assert missing.value.status == 404


def test_the_app_has_no_cli():
    got = gateway.cli("telegram")
    assert got["exit_code"] == 2 and "send_message" in got["stderr"]
