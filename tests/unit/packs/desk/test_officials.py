"""The central bank watch: a roster with one key per official and the Fed's
rotation in it, an item recorded once per address, and tools that appear only
once their skill loads and never in a shared workspace."""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from src.packs.desk.officials import ItemIn, canonical_url, roster

pytestmark = pytest.mark.pack("desk")

ITEM = dict(
    who="fed-waller",
    kind="speech",
    title="Economic outlook",
    url="https://www.federalreserve.gov/newsevents/speech/waller20261201a.htm",
    published="2026-12-01",
)


def test_the_roster_names_each_official_once_under_a_known_bank():
    r = roster()
    keys = [o.key for o in r.officials]
    assert len(keys) == len(set(keys))
    assert not {b.key for b in r.banks} & set(keys)
    assert {o.bank for o in r.officials} == {b.key for b in r.banks}
    assert all(o.speeches or o.site for o in r.officials)
    assert all(
        u.startswith("https://")
        for o in r.officials
        for u in (o.speeches, o.site, o.profile)
        if u
    )


def test_the_fed_votes_twelve_a_year_and_the_others_their_whole_committee():
    r = roster()
    fed = [o for o in r.officials if o.bank == "fed"]
    assert len(fed) == 19
    for year in (2026, 2027):
        assert sum(o.vote_in(year) == "yes" for o in fed) == 12
        assert sum(o.vote_in(year) == "alternate" for o in fed) == 4
    assert r.official("fed-williams").vote_in(2027) == "yes"
    assert r.official("fed-kashkari").vote_in(2027) == "no"
    assert r.official("fed-kashkari").vote_in(2031) is None
    assert {o.vote_in(2031) for o in r.officials if o.bank in {"boe", "boj"}} == {"yes"}
    assert sum(o.vote_in(2027) == "rotating" for o in r.officials) == 5


def test_a_bank_followed_covers_its_officials():
    r = roster()
    followed = r.followed({"boe", "fed-waller"})
    assert [o.key for o in followed][0] == "fed-waller"
    assert len(followed) == 1 + sum(o.bank == "boe" for o in r.officials)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (
            "https://twitter.com/federalreserve/status/1?s=20&t=x",
            "https://x.com/federalreserve/status/1",
        ),
        (
            "http://www.bankofengland.co.uk/speech/2026/a/?utm_source=x#top",
            "https://www.bankofengland.co.uk/speech/2026/a",
        ),
        ("https://www.boj.or.jp/en/a.htm?p=2", "https://www.boj.or.jp/en/a.htm?p=2"),
    ],
)
def test_one_spelling_per_address(given, kept):
    assert canonical_url(given) == kept


def test_an_item_names_a_known_official_or_bank_and_lands_on_its_day():
    item = ItemIn(**{**ITEM, "who": " FED-Waller "})
    assert (item.who, item.bank, item.official_key) == (
        "fed-waller",
        "fed",
        "fed-waller",
    )
    assert item.published_at == datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    bank = ItemIn(**{**ITEM, "who": "ecb", "kind": "announcement"})
    assert (bank.bank, bank.official_key) == ("ecb", None)
    with pytest.raises(ValidationError, match="not an official's or a bank's key"):
        ItemIn(**{**ITEM, "who": "fed-greenspan"})
    with pytest.raises(ValidationError, match="http"):
        ItemIn(**{**ITEM, "url": "federalreserve.gov/x"})


def test_the_watch_shows_sources_votes_and_what_is_already_recorded():
    from src.packs.desk.official_tools import render_watch

    r = roster()
    text = render_watch(
        r,
        r.followed({"fed-waller", "fed-paulson"}),
        {"fed-waller": [ITEM["url"]], "fed": ["https://x.com/federalreserve/status/9"]},
        date(2026, 12, 21),
    )
    assert "X: @federalreserve" in text
    assert "fed-waller · Christopher J. Waller, Governor, votes." in text
    assert f"Already recorded: {ITEM['url']}" in text
    assert (
        "Already recorded for the bank: https://x.com/federalreserve/status/9" in text
    )
    assert (
        "No speeches page of their own; start at https://www.philadelphiafed.org/"
        in text
    )
    later = render_watch(r, r.followed({"fed-waller"}), {}, date(2031, 1, 5))
    assert "does not cover 2031's votes" in later
    assert "Desk's Central banks tab" in render_watch(r, [], {}, date.today())


def test_an_address_already_recorded_is_reported_and_not_announced_again(monkeypatch):
    from src.packs.desk import official_tools

    events: list[dict] = []

    async def record_items(user_id, items, **_):
        return [True, False][: len(items)]

    async def publish(user_id, pack, event, **fields):
        events.append({"event": event, **fields})

    monkeypatch.setattr(official_tools.store, "record_items", record_items)
    monkeypatch.setattr(official_tools, "publish_pack_event", publish)
    _, record = official_tools.make_official_tools("user-1", None, None)
    second = {**ITEM, "url": ITEM["url"].replace("a.htm", "b.htm")}
    answer = asyncio.run(record.ainvoke({"items": [ITEM, second]}))
    assert answer.startswith('Recorded 1: fed-waller speech "Economic outlook"')
    assert "Already recorded, skipped 1" in answer
    assert events == [{"event": "officials_changed", "change": "recorded"}]

    refused = asyncio.run(record.ainvoke({"items": [{**ITEM, "who": "nobody"}]}))
    assert refused.startswith("Not recorded, fix and call again")


def test_the_tools_wait_for_their_skill_and_stay_out_of_shared_workspaces():
    from src.packs.desk.agent import _skills, _tool_sets
    from src.packs.desk.official_tools import NAMES

    def build(own_data):
        return SimpleNamespace(
            user_id="user-1", own_data=own_data, workspace_id="", thread_id="t"
        )

    assert _tool_sets(build(False)) == ()
    (desk,) = _tool_sets(build(True))
    assert set(NAMES) <= {t.name for t in desk.tools}
    watch = next(p for p in _skills() if p.skill.name == "central-bank-watch")
    assert watch.skill.tool_names == NAMES and not watch.subagents
    text = (
        Path(__file__).parents[4]
        / "packs/desk/plugins/central_bank_watch/skills/central-bank-watch/SKILL.md"
    ).read_text()
    frontmatter = re.search(r'^description: "(.*)"$', text, re.M).group(1)
    assert watch.skill.description == frontmatter
    assert all(name in text for name in NAMES)


def test_the_routes_mark_follows_and_refuse_an_unknown_key(monkeypatch):
    from src.packs.desk import routes

    follows = {"fed", "boj-ueda"}
    calls: list[tuple] = []

    async def stored_follows(user_id):
        return set(follows)

    async def follow(user_id, subject, key):
        calls.append(("follow", subject, key))

    async def publish(*args, **fields):
        calls.append(("event", args[2]))

    monkeypatch.setattr(routes.official_store, "follows", stored_follows)
    monkeypatch.setattr(routes.official_store, "follow", follow)
    monkeypatch.setattr(routes, "publish_pack_event", publish)

    listed = asyncio.run(routes.list_officials("user-1"))
    assert listed.compiled == roster().compiled
    assert [b.key for b in listed.banks if b.followed] == ["fed"]
    assert [o.key for o in listed.officials if o.followed] == ["boj-ueda"]
    assert listed.officials[0].vote in {"yes", None}

    asyncio.run(routes.follow_official("ECB", "user-1"))
    assert calls == [("follow", "bank", "ecb"), ("event", "officials_changed")]
    with pytest.raises(HTTPException) as refused:
        asyncio.run(routes.follow_official("fed-greenspan", "user-1"))
    assert refused.value.status_code == 404
