"""WhatsApp through the Cloud API: Meta's webhook check and signature, the
messages a webhook call carries, the marks WhatsApp shows, and the Graph API
calls a send makes, against a stand-in for the API."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json

import httpx
import pytest
from fastapi import FastAPI

from src.packs.channels import inbound, routes, store
from src.packs.channels.apps import DEPLOYMENT, Bot, InboundFile, SendFailed
from src.packs.channels.apps import whatsapp_format as fmt
from src.packs.channels.apps.whatsapp import WhatsApp

pytestmark = pytest.mark.pack("channels")

SECRET = "app-secret"
NUMBER_ID = "1066"
BASE = "http://graph.test/v23.0"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", NUMBER_ID)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "verify-me")
    monkeypatch.setenv("WHATSAPP_API_BASE", BASE)


def signed(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def webhook(*messages: dict, number_id: str = NUMBER_ID, statuses=()) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550001066",
                                "phone_number_id": number_id,
                            },
                            "contacts": [
                                {"wa_id": "4915112345", "profile": {"name": "Ada"}}
                            ],
                            "messages": list(messages),
                            "statuses": list(statuses),
                        },
                    }
                ],
            }
        ],
    }


def text(body: str, id: str = "wamid.1") -> dict:
    return {
        "from": "4915112345",
        "id": id,
        "timestamp": "1766300000",
        "type": "text",
        "text": {"body": body},
    }


# -- configuration and the webhook check ---------------------------------------------


def test_configured_needs_every_credential(monkeypatch):
    wa = WhatsApp()
    assert wa.configured()
    assert wa.deployment_bot() == Bot(DEPLOYMENT, "access-token", SECRET)
    monkeypatch.delenv("WHATSAPP_VERIFY_TOKEN")
    assert not wa.configured()
    assert wa.deployment_bot() is None


def test_the_challenge_is_echoed_only_for_the_verify_token():
    wa = WhatsApp()
    ok = {
        "hub.mode": "subscribe",
        "hub.verify_token": "verify-me",
        "hub.challenge": "42",
    }
    assert wa.verify(ok) == "42"
    assert wa.verify({**ok, "hub.verify_token": "wrong"}) is None
    assert wa.verify({**ok, "hub.mode": "unsubscribe"}) is None
    assert wa.verify({"hub.mode": "subscribe", "hub.challenge": "42"}) is None


def test_the_signature_is_checked_over_the_raw_body():
    wa = WhatsApp()
    bot = wa.deployment_bot()
    body = json.dumps(webhook(text("hi"))).encode()
    assert wa.webhook_ok(bot, {"x-hub-signature-256": signed(body)}, body)
    assert not wa.webhook_ok(bot, {"x-hub-signature-256": signed(body, "other")}, body)
    assert not wa.webhook_ok(bot, {"x-hub-signature-256": signed(body)}, body + b" ")
    assert not wa.webhook_ok(bot, {"x-hub-signature-256": signed(body)[7:]}, body)
    assert not wa.webhook_ok(bot, {}, body)


# -- inbound ---------------------------------------------------------------------------


def test_each_message_to_this_number_is_an_update():
    wa = WhatsApp()
    payload = webhook(
        text("one", "wamid.1"),
        text("two", "wamid.2"),
        statuses=[{"id": "wamid.0", "status": "failed", "errors": [{"code": 131047}]}],
    )
    updates = wa.updates(payload)
    assert [wa.update_id(u) for u in updates] == ["wamid.1", "wamid.2"]
    got = wa.parse(updates[0])
    assert got.text == "one"
    assert got.chat_id == got.sender_id == "4915112345"
    assert got.direct and got.display_name == "Ada" and got.username is None
    # Another number of the same business account is not this one's.
    assert wa.updates(webhook(text("x"), number_id="999")) == []
    # A status alone carries no message.
    assert wa.updates(webhook(statuses=[{"id": "w", "status": "read"}])) == []


def test_media_reaches_the_turn_as_a_file_with_its_caption():
    wa = WhatsApp()
    image = {
        "from": "4915112345",
        "id": "wamid.ABC=",
        "type": "image",
        "image": {"id": "media-1", "mime_type": "image/jpeg", "caption": "chart?"},
    }
    document = {
        "from": "4915112345",
        "id": "wamid.D",
        "type": "document",
        "document": {
            "id": "media-2",
            "mime_type": "application/pdf",
            "filename": "10-K.pdf",
        },
    }
    got = wa.parse(wa.updates(webhook(image))[0])
    assert got.text == "chart?"
    assert got.files == (
        InboundFile(ref="media-1", name="image_wamidABC.jpg", mime="image/jpeg"),
    )
    got = wa.parse(wa.updates(webhook(document))[0])
    assert got.text == ""
    assert got.files[0].name == "10-K.pdf"


def test_a_link_code_alone_links_and_a_button_tap_carries_no_words():
    wa = WhatsApp()
    code = "a" * 16 + "B-_" + "c" * 13
    assert wa.parse(wa.updates(webhook(text(code)))[0]).text == f"/start {code}"
    assert wa.parse(wa.updates(webhook(text("/new hello")))[0]).text == "/new hello"
    tap = {
        "from": "4915112345",
        "id": "wamid.B",
        "type": "button",
        "button": {"text": "Show me", "payload": "x"},
    }
    got = wa.parse(wa.updates(webhook(tap))[0])
    assert got is not None and got.text == "" and got.files == ()
    reaction = {"from": "4915112345", "id": "wamid.R", "type": "reaction"}
    assert wa.parse(wa.updates(webhook(reaction))[0]) is None


def test_a_redelivered_message_starts_nothing(monkeypatch):
    seen: set[str] = set()
    scheduled = []

    async def record_update(app_name, bot_id, update_id, payload):
        new = update_id not in seen
        seen.add(update_id)
        return new

    monkeypatch.setattr(store, "record_update", record_update)
    monkeypatch.setattr(inbound, "schedule", lambda *a: scheduled.append(a))
    wa = WhatsApp()
    payload = webhook(text("hi", "wamid.9"))
    run(inbound.receive(wa, wa.deployment_bot(), payload))
    run(inbound.receive(wa, wa.deployment_bot(), payload))
    assert scheduled == [("whatsapp", DEPLOYMENT, "wamid.9")]


# -- formatting --------------------------------------------------------------------------


def test_markdown_in_whatsapp_marks():
    got = fmt.to_whatsapp(
        "## Results\n"
        "**Revenue** rose, *not* fell; ~~flat~~ and `code *x*`.\n"
        "* one\n"
        "> quoted **bold**\n"
        "See [the filing](https://sec.gov/x) or [https://a.b](https://a.b)."
    )
    assert got.split("\n") == [
        "*Results*",
        "*Revenue* rose, _not_ fell; ~flat~ and `code *x*`.",
        "- one",
        "> quoted *bold*",
        "See the filing (https://sec.gov/x) or https://a.b.",
    ]


def test_a_table_and_a_code_block_are_monospace():
    got = fmt.to_whatsapp(
        "| Ticker | Px |\n|---|---|\n| **AAPL** | 1 |\n\n```python\nx = 1\n```"
    )
    assert got == ("```\nTicker | Px\n-------+---\nAAPL   | 1\n```\n\n```\nx = 1\n```")


def test_a_long_message_is_split_at_the_limit():
    paragraphs = ["word " * 300 for _ in range(6)]
    parts = fmt.split(fmt.to_whatsapp("\n\n".join(paragraphs)), fmt.LIMIT)
    assert len(parts) > 1
    assert all(len(p) <= fmt.LIMIT for p in parts)


# -- the Graph API -----------------------------------------------------------------------


@pytest.fixture
def graph():
    """A stand-in for the Graph API: every request, and the answer per path."""
    seen: list[tuple[str, str, dict]] = []
    answers: dict[str, httpx.Response] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v23.0/")
        ctype = request.headers.get("content-type", "")
        body = json.loads(request.content) if "json" in ctype else {}
        seen.append((request.method, path, body))
        assert request.headers["authorization"] == "Bearer access-token"
        if path in answers:
            return answers[path]
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-9"})
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "messages": [{"id": f"wamid.{len(seen)}"}],
            },
        )

    wa = WhatsApp()
    wa._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return wa, seen, answers


def test_text_goes_as_text_messages_in_parts(graph):
    wa, seen, _ = graph
    ids = run(
        wa.send_text(wa.deployment_bot(), "4915112345", "**hi**\n\n" + "x " * 2500)
    )
    assert len(ids) == 2
    first = seen[0][2]
    assert seen[0][:2] == ("POST", f"{NUMBER_ID}/messages")
    assert first["to"] == "4915112345" and first["type"] == "text"
    assert first["text"]["body"].startswith("*hi*")


def test_a_file_is_uploaded_then_sent(graph):
    wa, seen, _ = graph
    bot = wa.deployment_bot()
    run(wa.send_file(bot, "4915112345", "chart.png", b"png", "image/png"))
    run(wa.send_file(bot, "4915112345", "rows.csv", b"a,b", "text/csv"))
    assert [s[1] for s in seen] == [
        f"{NUMBER_ID}/media",
        f"{NUMBER_ID}/messages",
        f"{NUMBER_ID}/media",
        f"{NUMBER_ID}/messages",
    ]
    assert seen[1][2]["image"] == {"id": "media-9"}
    assert seen[3][2]["document"] == {"id": "media-9", "filename": "rows.csv"}


def test_the_notice_is_the_template(graph, monkeypatch):
    wa, seen, _ = graph
    bot = wa.deployment_bot()
    with pytest.raises(SendFailed, match="WHATSAPP_NOTICE_TEMPLATE"):
        run(wa.send_notice(bot, "4915112345"))
    monkeypatch.setenv("WHATSAPP_NOTICE_TEMPLATE", "update_waiting:de")
    run(wa.send_notice(bot, "4915112345"))
    assert seen[-1][2]["type"] == "template"
    assert seen[-1][2]["template"] == {
        "name": "update_waiting",
        "language": {"code": "de"},
    }
    monkeypatch.setenv("WHATSAPP_NOTICE_TEMPLATE", "update_waiting")
    run(wa.send_notice(bot, "4915112345"))
    assert seen[-1][2]["template"]["language"] == {"code": "en_US"}


def test_a_refusal_says_why_without_the_token(graph):
    wa, _, answers = graph
    answers[f"{NUMBER_ID}/messages"] = httpx.Response(
        400,
        json={"error": {"message": "(#131030) Recipient not allowed", "code": 131030}},
    )
    with pytest.raises(SendFailed) as refused:
        run(wa.send_text(wa.deployment_bot(), "1", "hi"))
    assert "Recipient not allowed" in refused.value.message
    assert not refused.value.unknown
    assert "access-token" not in refused.value.message


def test_a_file_the_user_sent_is_fetched_from_meta_with_the_token(graph):
    wa, _, answers = graph
    answers["media-1"] = httpx.Response(
        200, json={"url": "http://graph.test/v23.0/blob/1", "file_size": 3}
    )
    answers["blob/1"] = httpx.Response(200, content=b"pdf")
    got = run(
        wa.fetch(
            wa.deployment_bot(), InboundFile("media-1", "a.pdf", "application/pdf")
        )
    )
    assert got == b"pdf"
    # A link off Meta's hosts never gets the token.
    answers["media-2"] = httpx.Response(200, json={"url": "https://evil.example/x"})
    with pytest.raises(SendFailed):
        run(wa.fetch(wa.deployment_bot(), InboundFile("media-2", "b", "x/y")))


def test_the_link_opens_a_chat_with_the_number_and_the_code(graph):
    wa, seen, answers = graph
    answers[NUMBER_ID] = httpx.Response(
        200, json={"display_phone_number": "+1 555-000-1066", "id": NUMBER_ID}
    )
    number = run(wa.username(wa.deployment_bot()))
    assert number == "15550001066"
    assert wa.link_url(number, "abc") == "https://wa.me/15550001066?text=abc"
    run(wa.username(wa.deployment_bot()))
    assert len(seen) == 1  # asked once per process


# -- the routes --------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    received = []

    async def receive(app, bot, payload):
        received.append((app.name, bot.id, payload))

    monkeypatch.setattr(inbound, "receive", receive)
    app = FastAPI()
    app.include_router(routes.router)

    def call(method: str, path: str, **kwargs):
        async def go():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                return await c.request(method, "/api/v1/channels" + path, **kwargs)

        return asyncio.run(go())

    call.received = received
    return call


def test_meta_checks_the_address_with_the_verify_token(client):
    params = {
        "hub.mode": "subscribe",
        "hub.verify_token": "verify-me",
        "hub.challenge": "1158201444",
    }
    answered = client("GET", "/whatsapp/webhook", params=params)
    assert answered.status_code == 200
    assert answered.text == "1158201444"
    wrong = client(
        "GET", "/whatsapp/webhook", params={**params, "hub.verify_token": "no"}
    )
    assert wrong.status_code == 403


def test_an_unsigned_webhook_call_is_refused(client):
    body = json.dumps(webhook(text("hi"))).encode()
    assert client("POST", "/whatsapp/webhook", content=body).status_code == 401
    assert (
        client(
            "POST",
            "/whatsapp/webhook",
            content=body,
            headers={"X-Hub-Signature-256": signed(body, "forged")},
        ).status_code
        == 401
    )
    assert client.received == []
    ok = client(
        "POST",
        "/whatsapp/webhook",
        content=body,
        headers={"X-Hub-Signature-256": signed(body)},
    )
    assert ok.status_code == 200
    assert client.received == [("whatsapp", DEPLOYMENT, json.loads(body))]


def test_whatsapp_offers_no_bot_of_ones_own(client, monkeypatch):
    from src.server.utils.api import get_current_user_id

    from .fakes import USER

    monkeypatch.setenv("CHANNELS_PUBLIC_URL", "https://example.test")

    async def nothing(user_id, app=None):
        return [] if app is None else None

    monkeypatch.setattr(store, "identities_of", nothing)
    monkeypatch.setattr(store, "bot_of", nothing)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user_id] = lambda: USER

    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            listed = await c.get("/api/v1/channels/apps")
            connect = await c.post("/api/v1/channels/apps/whatsapp/bot")
            return listed, connect

    listed, connect = asyncio.run(go())
    whatsapp = next(a for a in listed.json()["apps"] if a["app"] == "whatsapp")
    assert whatsapp["own_bots"] is False and whatsapp["deployment_bot"] is True
    assert connect.status_code == 409
