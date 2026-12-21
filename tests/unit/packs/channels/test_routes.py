"""Who reaches the routes: ``/agent/*`` only with the service token, a
webhook only with its bot's secret, and an unknown bot not at all."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI

from src.packs.channels import bots, inbound, routes, store
from src.packs.channels.apps import Bot
from src.server.utils.api import get_current_user_id

from .fakes import USER, install

pytestmark = pytest.mark.pack("channels")

TOKEN = "service-token"
SECRET = "deployment-secret"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "111:t")
    received = []

    async def receive(app, bot, payload):
        received.append((app.name, bot.id, payload))

    monkeypatch.setattr(inbound, "receive", receive)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user_id] = lambda: USER

    def call(method: str, path: str, **kwargs):
        async def go():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                return await c.request(method, "/api/v1/channels" + path, **kwargs)

        return asyncio.run(go())

    call.received = received
    return call


SERVICE = {"X-Service-Token": TOKEN, "X-User-Id": USER}


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/agent/targets"),
        ("POST", "/agent/send"),
        ("GET", "/agent/settings"),
        ("PUT", "/agent/settings"),
        ("GET", "/agent/settings/available"),
        ("POST", "/agent/check-target"),
        ("GET", "/agent/automation-targets"),
        ("PUT", "/agent/automation-output"),
        ("POST", "/agent/automation-runs"),
        ("POST", "/agent/automation-runs/e1/finish"),
        ("POST", "/agent/apps/telegram/cli"),
    ],
)
def test_agent_routes_need_the_service_token(client, method, path):
    assert client(method, path, json={}).status_code == 401
    assert (
        client(
            method,
            path,
            json={},
            headers={"X-Service-Token": "wrong", "X-User-Id": USER},
        ).status_code
        == 401
    )
    assert (
        client(method, path, json={}, headers={"X-Service-Token": TOKEN}).status_code
        == 401
    )


def test_the_service_token_reaches_them_as_the_named_user(client, monkeypatch):
    install(monkeypatch)
    got = client("GET", "/agent/targets", headers=SERVICE)
    assert got.status_code == 200
    assert set(got.json()) == {"current", "targets", "unavailable"}


def test_a_refusal_keeps_its_status_and_body(client, monkeypatch):
    install(monkeypatch)
    got = client(
        "POST",
        "/agent/automation-runs/nope/finish",
        json={"status": "completed"},
        headers=SERVICE,
    )
    assert got.status_code == 404 and got.json()["code"] == "not_found"


def test_the_deployment_webhook_needs_its_secret(client):
    update = {"update_id": 1, "message": {}}
    assert client("POST", "/telegram/webhook", json=update).status_code == 401
    assert (
        client(
            "POST",
            "/telegram/webhook",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        ).status_code
        == 401
    )
    ok = client(
        "POST",
        "/telegram/webhook",
        json=update,
        headers={"X-Telegram-Bot-Api-Secret-Token": SECRET},
    )
    assert ok.status_code == 200
    assert client.received == [("telegram", "", update)]


def test_no_webhook_without_a_configured_app(client, monkeypatch):
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET")
    got = client(
        "POST",
        "/telegram/webhook",
        json={},
        headers={"X-Telegram-Bot-Api-Secret-Token": ""},
    )
    assert got.status_code == 404
    assert client("POST", "/slack/webhook", json={}).status_code == 404


def test_a_user_bot_webhook_is_found_by_id_and_checked_by_its_own_secret(
    client, monkeypatch
):
    own = Bot("555", "555:own", "own-secret")

    async def of_webhook(app, bot_id):
        return own if bot_id == "555" else None

    monkeypatch.setattr(bots, "of_webhook", of_webhook)
    update = {"update_id": 2, "message": {}}
    assert (
        client(
            "POST",
            "/telegram/webhook/556",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": "own-secret"},
        ).status_code
        == 404
    )
    assert (
        client(
            "POST",
            "/telegram/webhook/555",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": SECRET},
        ).status_code
        == 401
    )
    assert (
        client(
            "POST",
            "/telegram/webhook/555",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": "own-secret"},
        ).status_code
        == 200
    )
    assert client.received == [("telegram", "555", update)]
    # A path that is not a bot id, a token above all, is not a route.
    assert client("POST", "/telegram/webhook/555:own", json=update).status_code in (
        404,
        422,
    )


def test_the_panel_lists_the_app_and_the_link(client, monkeypatch):
    _, rows = install(monkeypatch)
    rows.link()

    async def bot_of(user_id, app):
        return None

    monkeypatch.setattr(store, "bot_of", bot_of)
    got = client("GET", "/apps")
    assert got.status_code == 200
    (app,) = got.json()["apps"]
    assert app["app"] == "telegram" and app["deployment_bot"] is True
    assert app["own_bots"] is False  # no CHANNELS_PUBLIC_URL
    assert app["linked"]["username"] == "ada" and app["linked"]["own_bot"] is False


def test_a_link_without_any_bot_says_so(client, monkeypatch):
    async def for_link(user_id, app):
        raise bots.NoBot(
            "This server has no Telegram bot; connect your own in Settings."
        )

    monkeypatch.setattr(bots, "for_link", for_link)
    got = client("POST", "/apps/telegram/link")
    assert got.status_code == 409 and "no Telegram bot" in got.json()["detail"]
