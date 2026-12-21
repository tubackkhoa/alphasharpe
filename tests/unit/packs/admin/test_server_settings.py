"""The Background model editor: it writes the overlay and .env the server
reads at boot, leaves the rest of each file as it was, and refuses a save
that would leave the server unable to start."""

from __future__ import annotations

import os
import time

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

CREDS = ("ops", "correct horse battery staple")
FPT = "fpt-deepseek-flash"

OVERLAY = """# Server overlay (APP_ENV=dev). Nested maps merge.
sandbox:
  docker:
    # Several users share this box.
    memory_limit: 1536m
"""

APP_OVERLAY = "# App overlay.\npacks: [finance, admin]\n"


@pytest.fixture
def files(tmp_path, monkeypatch):
    base = tmp_path / "agent_config.yaml"
    base.write_text("llm:\n  name: claude-opus-5-5\n  background: claude-sonnet-5-5\n")
    overlay = tmp_path / "agent_config.dev.yaml"
    overlay.write_text(OVERLAY)
    env = tmp_path / ".env"
    env.write_text("DB_HOST=localhost\n# a comment\nOTHER_KEY=keep-me\n")
    app = tmp_path / "config.yaml"
    app.write_text("market_insight:\n  enabled: true\n  schedule:\n    enabled: true\n")
    (tmp_path / "config.dev.yaml").write_text(APP_OVERLAY)
    monkeypatch.setenv("ADMIN_APP_CONFIG", str(app))
    monkeypatch.setenv("LANGALPHA_CONFIG_FILE", str(base))
    monkeypatch.setenv("ADMIN_ENV_FILE", str(env))
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.delenv("FPT_API_KEY", raising=False)
    monkeypatch.delenv("ADMIN_RESTART_COMMAND", raising=False)
    return overlay, env


@pytest.fixture
def client(monkeypatch, files):
    from src.packs.admin import auth, routes

    monkeypatch.setenv("ADMIN_USERNAME", CREDS[0])
    monkeypatch.setenv("ADMIN_PASSWORD", CREDS[1])

    async def clear(_):
        return None

    monkeypatch.setattr(auth, "clear_failures", clear)
    monkeypatch.setattr(auth, "locked", lambda _: _false())
    app = FastAPI()
    app.include_router(routes.router)
    # Entered, so the loop stays up for the restart a save schedules.
    with TestClient(app, base_url="http://localhost") as c:
        assert c.post("/admin/login", json={"username": CREDS[0], "password": CREDS[1]}).status_code == 200
        yield c


async def _false():
    return False


def test_a_save_writes_the_model_and_key_and_keeps_the_rest(client, files):
    overlay, env = files
    r = client.post("/admin/api/server", json={"background": FPT, "key": "sk-abc123="})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "restarting": False}

    written = overlay.read_text()
    assert "# Several users share this box." in written
    assert yaml.safe_load(written) == {
        "sandbox": {"docker": {"memory_limit": "1536m"}},
        "llm": {"background": FPT},
    }
    assert env.read_text() == "DB_HOST=localhost\n# a comment\nOTHER_KEY=keep-me\nFPT_API_KEY=sk-abc123=\n"
    assert oct(env.stat().st_mode & 0o777) == "0o600"

    shown = client.get("/admin/api/server").json()
    assert shown["background"] == FPT
    assert shown["keys"]["FPT_API_KEY"] == "set"
    assert "sk-abc123" not in str(shown)


def test_a_second_save_replaces_both_in_place(client, files):
    overlay, env = files
    client.post("/admin/api/server", json={"background": FPT, "key": "sk-first-key"})
    r = client.post("/admin/api/server", json={"background": FPT, "key": "sk-second-key"})
    assert r.status_code == 200
    assert env.read_text().count("FPT_API_KEY=") == 1
    assert "FPT_API_KEY=sk-second-key" in env.read_text()
    assert overlay.read_text().count("background:") == 1


def test_the_default_removes_only_the_override(client, files):
    overlay, _ = files
    client.post("/admin/api/server", json={"background": FPT, "key": "sk-first-key"})
    assert client.post("/admin/api/server", json={"background": None}).status_code == 200
    # No empty ``llm:`` left behind: it would read as null over the base's llm.
    assert overlay.read_text() == OVERLAY
    assert client.get("/admin/api/server").json()["background"] is None


@pytest.mark.parametrize(
    "body, detail",
    [
        ({"background": "no-such-model"}, "Unknown model"),
        ({"background": FPT}, "Add the FPT_API_KEY key"),
        ({"background": FPT, "key": "has a space"}, "spaces, quotes"),
        ({"background": FPT, "key": "short"}, "spaces, quotes"),
        ({"background": FPT, "key": "sk-bad\"quote"}, "spaces, quotes"),
    ],
)
def test_a_save_the_server_could_not_start_on_is_refused(client, files, body, detail):
    overlay, env = files
    r = client.post("/admin/api/server", json=body)
    assert r.status_code == 400
    assert detail in r.json()["detail"]
    assert overlay.read_text() == OVERLAY
    assert "FPT_API_KEY" not in env.read_text()


def test_a_key_set_outside_env_is_not_ours_to_replace(client, monkeypatch):
    monkeypatch.setenv("FPT_API_KEY", "from-systemd")
    assert client.get("/admin/api/server").json()["keys"]["FPT_API_KEY"] == "external"
    r = client.post("/admin/api/server", json={"background": FPT, "key": "sk-new-key"})
    assert r.status_code == 400
    # Choosing the model alone is fine: the key it needs is there.
    assert client.post("/admin/api/server", json={"background": FPT}).status_code == 200


def test_a_save_restarts_with_the_configured_command(client, monkeypatch):
    from src.packs.admin import server_settings

    ran: list[str] = []
    monkeypatch.setenv("ADMIN_RESTART_COMMAND", "systemctl restart langalpha")
    monkeypatch.setattr(server_settings, "_spawn", ran.append)
    r = client.post("/admin/api/server", json={"background": FPT, "key": "sk-abc123="})
    assert r.json() == {"ok": True, "restarting": True}
    assert client.get("/admin/api/server").json()["restarts"] is True
    deadline = time.monotonic() + 3
    while not ran and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ran == ["systemctl restart langalpha"]


def test_it_is_read_only_without_app_env(client, monkeypatch, files):
    monkeypatch.delenv("APP_ENV")
    assert client.get("/admin/api/server").json()["editable"] is False
    r = client.post("/admin/api/server", json={"background": FPT, "key": "sk-abc123="})
    assert r.status_code == 400
    assert "APP_ENV" in r.json()["detail"]


def test_an_existing_llm_block_gains_background_and_keeps_its_name():
    from src.packs.admin.server_settings import set_background

    text = "llm:\n  name: glm-5.3\n  # keep\n  background: old\nmcp: {}\n"
    assert set_background(text, "new") == "llm:\n  name: glm-5.3\n  # keep\n  background: new\nmcp: {}\n"
    assert set_background("llm:\n  name: glm-5.3\n", "new") == "llm:\n  background: new\n  name: glm-5.3\n"
    assert set_background(text, None) == "llm:\n  name: glm-5.3\n  # keep\nmcp: {}\n"
    assert set_background("a: 1\nllm:\n  # only this\n  background: x\nb: 2\n", None) == "a: 1\nb: 2\n"
    with pytest.raises(ValueError):
        set_background("llm: glm-5.3\n", "new")


def test_the_page_never_sees_a_key_value(client, files):
    _, env = files
    env.write_text(env.read_text() + "FPT_API_KEY=sk-secret-value\n")
    body = client.get("/admin/api/server").text
    assert "sk-secret-value" not in body
    assert os.environ.get("FPT_API_KEY") is None


def test_off_stops_the_briefs_and_drops_the_override(client, files):
    overlay, env = files
    app_overlay = overlay.with_name("config.dev.yaml")
    client.post("/admin/api/server", json={"background": FPT, "key": "sk-abc123="})
    r = client.post("/admin/api/server", json={"background": None, "briefs": False})
    assert r.status_code == 200, r.text
    assert overlay.read_text() == OVERLAY
    assert yaml.safe_load(app_overlay.read_text()) == {
        "packs": ["finance", "admin"],
        "market_insight": {"enabled": False},
    }
    shown = client.get("/admin/api/server").json()
    assert shown["briefs"] is False
    assert shown["background"] is None
    # The key stays for the day the model is turned back on.
    assert "FPT_API_KEY=sk-abc123=" in env.read_text()

    assert client.post("/admin/api/server", json={"background": FPT, "briefs": True}).status_code == 200
    assert app_overlay.read_text() == APP_OVERLAY
    assert client.get("/admin/api/server").json()["briefs"] is True


def test_off_with_a_model_is_refused(client, files):
    r = client.post("/admin/api/server", json={"background": FPT, "key": "sk-abc123=", "briefs": False})
    assert r.status_code == 400
    assert "Off" in r.json()["detail"]
    assert files[0].read_text() == OVERLAY


def test_the_base_config_turning_briefs_off_shows_as_off(client, files, tmp_path):
    (tmp_path / "config.yaml").write_text("market_insight:\n  enabled: false\n")
    assert client.get("/admin/api/server").json()["briefs"] is False


def test_only_the_blocks_own_key_is_touched():
    from src.packs.admin.server_settings import set_in_block

    text = "market_insight:\n  schedule:\n    enabled: true\n  enabled: true\n"
    assert set_in_block(text, "market_insight", "enabled", "false") == (
        "market_insight:\n  schedule:\n    enabled: true\n  enabled: false\n"
    )
    nested_only = "market_insight:\n  schedule:\n    enabled: true\n"
    assert set_in_block(nested_only, "market_insight", "enabled", "false") == (
        "market_insight:\n  enabled: false\n  schedule:\n    enabled: true\n"
    )
    assert set_in_block(nested_only, "market_insight", "enabled", None) == nested_only
