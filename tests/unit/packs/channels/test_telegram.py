"""Telegram's side: what a webhook carries in, which secret each bot's
webhook is checked by, and how markdown goes out within 4,096 characters."""

from __future__ import annotations

import asyncio

import pytest

from src.packs.channels.apps import DEPLOYMENT, Bot, SendFailed
from src.packs.channels.apps import telegram_format as fmt
from src.packs.channels.apps.telegram import Telegram

pytestmark = pytest.mark.pack("channels")

SECRET = "deployment-secret"


@pytest.fixture
def tg(monkeypatch) -> Telegram:
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "111:deployment-token")
    monkeypatch.delenv("TELEGRAM_BOT_USERNAME", raising=False)
    return Telegram()


def _message(**fields):
    base = {
        "message_id": 7,
        "from": {
            "id": 42,
            "is_bot": False,
            "first_name": "Ada",
            "last_name": "L",
            "username": "ada",
        },
        "chat": {"id": 42, "type": "private"},
    }
    return {"update_id": 900, "message": {**base, **fields}}


# -- configuration and secrets --------------------------------------------------------


def test_it_runs_only_with_a_webhook_secret(monkeypatch):
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "111:t")
    tg = Telegram()
    assert not tg.configured()
    assert tg.deployment_bot() is None


def test_the_deployment_bot_is_checked_by_the_deployment_secret(tg):
    bot = tg.deployment_bot()
    assert bot is not None and bot.id == DEPLOYMENT
    assert tg.webhook_ok(bot, {"x-telegram-bot-api-secret-token": SECRET})
    assert not tg.webhook_ok(bot, {"x-telegram-bot-api-secret-token": "wrong"})
    assert not tg.webhook_ok(bot, {})


def test_a_user_bot_has_its_own_secret_derived_from_its_id(tg, monkeypatch):
    one = tg.user_bot("555:token-a")
    again = tg.user_bot("555:token-b")
    other = tg.user_bot("556:token-a")
    assert one.id == "555"
    # One bot, one secret, whatever its token now is; another bot's differs.
    assert one.secret == again.secret != other.secret
    assert one.secret not in (SECRET, "555:token-a")
    assert not tg.webhook_ok(one, {"x-telegram-bot-api-secret-token": SECRET})
    assert tg.webhook_ok(one, {"x-telegram-bot-api-secret-token": one.secret})
    # A new deployment secret retires every derived one.
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "rotated")
    assert tg.user_bot("555:token-a").secret != one.secret


def test_a_token_without_a_bot_number_is_refused(tg):
    with pytest.raises(SendFailed):
        tg.user_bot("not-a-token")


def test_a_bot_never_shows_its_token():
    assert "secret-token" not in repr(Bot("1", "1:secret-token", "s"))


# -- inbound ----------------------------------------------------------------------------


def test_a_private_text_message(tg):
    got = tg.parse(_message(text="hello"))
    assert got is not None
    assert (got.update_id, got.chat_id, got.sender_id, got.text) == (
        "900",
        "42",
        "42",
        "hello",
    )
    assert got.direct and got.username == "ada" and got.display_name == "Ada L"
    assert tg.update_id({"update_id": 900}) == "900"
    assert tg.update_id({"update_id": True}) is None


def test_a_group_message_is_not_a_direct_one(tg):
    got = tg.parse(_message(text="hi", chat={"id": -100, "type": "group"}))
    assert got is not None and not got.direct


def test_a_document_and_the_largest_photo_come_in_as_files(tg):
    got = tg.parse(
        _message(
            caption="read this",
            document={
                "file_id": "d1",
                "file_name": "q.pdf",
                "mime_type": "application/pdf",
                "file_size": 10,
            },
            photo=[
                {"file_id": "small", "file_size": 5},
                {"file_id": "big", "file_size": 50},
            ],
        )
    )
    assert got is not None and got.text == "read this"
    assert [(f.ref, f.name, f.mime) for f in got.files] == [
        ("d1", "q.pdf", "application/pdf"),
        ("big", "photo_7.jpg", "image/jpeg"),
    ]


def test_another_bot_and_other_updates_are_skipped(tg):
    assert tg.parse(_message(text="x", **{"from": {"id": 1, "is_bot": True}})) is None
    assert tg.parse({"update_id": 1, "edited_message": {}}) is None


def test_a_link_opens_the_bot_with_the_code(tg):
    assert tg.link_url("NovalexBot", "abc") == "https://t.me/NovalexBot?start=abc"


# -- outbound ---------------------------------------------------------------------------


def test_a_long_answer_is_split_within_the_limit_at_paragraphs():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 150 for i in range(12))
    parts = fmt.split(text)
    assert len(parts) > 1
    assert all(len(p) <= fmt.LIMIT for p in parts)
    assert all(p.startswith("Paragraph") for p in parts)
    assert "".join(parts).replace("\n", "").replace(" ", "") == text.replace(
        "\n", ""
    ).replace(" ", "")


def test_a_code_block_cut_in_two_is_closed_and_reopened():
    text = "```python\n" + "\n".join(f"x_{i} = {i}" for i in range(900)) + "\n```"
    parts = fmt.split(text)
    assert len(parts) > 1
    assert all(len(p) <= fmt.LIMIT for p in parts)
    assert all(p.count("```") % 2 == 0 for p in parts)
    assert parts[1].startswith("```python")


def test_short_text_is_one_part():
    assert fmt.split("hi") == ["hi"]


def test_markdown_renders_as_telegram_html():
    html = fmt.to_html(
        "# Title\n**bold** and *it* and `a<b` and [x](https://e.com)\n- item\n> quote"
    )
    assert "<b>Title</b>" in html
    assert "<b>bold</b>" in html and "<i>it</i>" in html
    assert "<code>a&lt;b</code>" in html
    assert '<a href="https://e.com">x</a>' in html
    assert "• item" in html
    assert "<blockquote>quote</blockquote>" in html


def test_markup_never_leaks_raw_and_unsafe_links_stay_text():
    html = fmt.to_html("1 < 2 & <script> [x](javascript:alert(1)) snake_case_name")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<a " not in html
    assert "snake_case_name" in html


def test_refused_markup_is_sent_again_as_written(tg, monkeypatch):
    sent = []

    async def call(bot, method, data=None, *, files=None):
        sent.append(data)
        if data.get("parse_mode") == "HTML":
            raise SendFailed("Telegram refused it: Bad Request: can't parse entities")
        return {"message_id": 5}

    monkeypatch.setattr(tg, "call", call)
    ids = asyncio.run(tg.send_text(tg.deployment_bot(), "42", "**x**"))
    assert ids == ["5"]
    assert sent[-1] == {"chat_id": "42", "text": "**x**"}


def test_another_refusal_is_not_retried(tg, monkeypatch):
    async def call(bot, method, data=None, *, files=None):
        raise SendFailed("Telegram refused it: Forbidden: bot was blocked by the user")

    monkeypatch.setattr(tg, "call", call)
    with pytest.raises(SendFailed, match="blocked"):
        asyncio.run(tg.send_text(tg.deployment_bot(), "42", "x"))
