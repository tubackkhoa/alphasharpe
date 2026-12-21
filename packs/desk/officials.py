"""Who the central bank watch follows: the policy committees of the Fed, the
Bank of England, the ECB and the Bank of Japan, compiled from each bank's own
pages on the date in ``officials.json``, and what one found item is.

The roster is data, not a fetch: a committee changes a few times a year, and a
page read at request time would put four banks' sites on the Desk's path.
Recompile it when a seat or the Fed's rotation changes.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field, field_validator

#: How an official stands at a year's meetings. ``rotating``: one of the
#: ECB's largest five, four of whom vote in any month.
Vote = Literal["yes", "alternate", "no", "rotating"]
ItemKind = Literal["speech", "announcement", "post"]

_ROSTER = Path(__file__).with_name("officials.json")


class Bank(BaseModel):
    key: str
    name: str
    short: str
    x: str
    speeches: str
    roster: str


class Official(BaseModel):
    key: str
    name: str
    bank: str
    role: str
    votes: Vote | dict[str, Vote]
    speeches: str | None = None
    #: Where to start when the official has no speeches page of their own.
    site: str | None = None
    profile: str | None = None

    def vote_in(self, year: int) -> Vote | None:
        """None for a year the roster does not cover: recompile it."""
        if isinstance(self.votes, str):
            return self.votes
        return self.votes.get(str(year))


class Roster(BaseModel):
    compiled: date
    banks: list[Bank]
    officials: list[Official]

    def bank(self, key: str) -> Bank | None:
        return next((b for b in self.banks if b.key == key), None)

    def official(self, key: str) -> Official | None:
        return next((o for o in self.officials if o.key == key), None)

    def followed(self, follows: set[str]) -> list[Official]:
        """The officials a set of follows covers, an official's key or a
        whole bank's, in roster order."""
        return [o for o in self.officials if o.key in follows or o.bank in follows]


@lru_cache(maxsize=1)
def roster() -> Roster:
    return Roster.model_validate(json.loads(_ROSTER.read_text()))


_X_HOSTS = {
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
    "www.x.com",
    "mobile.x.com",
}


def canonical_url(url: str) -> str:
    """One spelling per page, so the same speech found twice is one row:
    https, no fragment, no tracking parameters, no trailing slash, and an X
    post under x.com whichever host linked it."""
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if host in _X_HOSTS:
        host = "x.com"
    # X adds share parameters to a post's address; a site's own query may matter.
    drop = {"s", "t", "ref_src"} if host == "x.com" else set()
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in drop
        ]
    )
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", host, path, query, ""))


class ItemIn(BaseModel):
    """One speech, announcement or post an official made."""

    who: str = Field(
        ...,
        max_length=64,
        description="The official's key from ReadOfficialWatch (e.g. 'fed-waller'), or the bank's key "
        "('fed', 'boe', 'ecb', 'boj') for the bank's own announcement or post.",
    )
    kind: ItemKind
    title: str = Field(..., min_length=1, max_length=300)
    url: str = Field(
        ...,
        max_length=1000,
        description="The item's own page or post, not a listing: it is how a second run knows it already has it.",
    )
    published: date | datetime = Field(
        ...,
        description="When it was given or posted, from the page: a date, or a time with its offset.",
    )
    summary: str | None = Field(
        None,
        max_length=1200,
        description="Two or three sentences on what it says about policy, in the official's terms. No scoring.",
    )

    @field_validator("who")
    @classmethod
    def _known(cls, value: str) -> str:
        key = value.strip().lower()
        r = roster()
        if r.official(key) is None and r.bank(key) is None:
            raise ValueError(
                f"'{value}' is not an official's or a bank's key; ReadOfficialWatch lists them"
            )
        return key

    @field_validator("url")
    @classmethod
    def _http(cls, value: str) -> str:
        url = value.strip()
        if not url.startswith(("https://", "http://")):
            raise ValueError("url must be the item's http(s) address")
        return canonical_url(url)

    @property
    def bank(self) -> str:
        r = roster()
        official = r.official(self.who)
        return official.bank if official else self.who

    @property
    def official_key(self) -> str | None:
        return self.who if roster().official(self.who) else None

    @property
    def published_at(self) -> datetime:
        """A bare date is taken as noon UTC, so it lands on its day anywhere
        from UTC-11 to UTC+11."""
        value = self.published
        if not isinstance(value, datetime):
            return datetime.combine(value, time(12), tzinfo=timezone.utc)
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
