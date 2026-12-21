"""Which economic-calendar rows are the central bank decisions and data
releases a trader plans around.

FMP's calendar names each row as its source spells it, so a release is known
by its country and a few words of its name. Only the national prints count:
a regional reading (Tokyo CPI, a German state's CPI) or a survey about one
(inflation expectations) stays unclassified, as does every other row.
"""

from __future__ import annotations

import re
from typing import Final, Literal, Optional

EventCategory = Literal["fomc", "boe", "ecb", "boj", "cpi", "pce", "nfp", "adp"]

CATEGORIES: Final[tuple[EventCategory, ...]] = (
    "fomc", "boe", "ecb", "boj", "cpi", "pce", "nfp", "adp",
)

_US = frozenset({"US"})
_UK = frozenset({"GB", "UK"})
_EURO = frozenset({"EU", "EA", "EMU", "EZ"})
_JP = frozenset({"JP"})
_CPI_COUNTRIES = _US | _UK | _EURO | _JP


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


_RATE_DECISION = r"(interest )?rate decision"

#: In order: the first rule whose countries and name match decides. ADP comes
#: before payrolls, which its name also carries.
_RULES: Final[tuple[tuple[EventCategory, frozenset[str], re.Pattern[str]], ...]] = (
    ("fomc", _US, _rx(rf"\b(fed|fomc|federal reserve)\b.*{_RATE_DECISION}|\bfed(eral)? funds (target )?rate\b")),
    ("boe", _UK, _rx(rf"\b(boe|bank of england)\b.*{_RATE_DECISION}|\bbank rate\b")),
    ("ecb", _EURO, _rx(rf"\becb\b.*{_RATE_DECISION}|\bdeposit facility rate\b|\bmain refinancing rate\b")),
    ("boj", _JP, _rx(rf"\b(boj|bank of japan)\b.*{_RATE_DECISION}")),
    ("adp", _US, _rx(r"\badp\b")),
    ("nfp", _US, _rx(r"\bnon[- ]?farm payrolls?\b")),
    ("pce", _US, _rx(r"\bpce\b")),
    ("cpi", _CPI_COUNTRIES, _rx(r"\b(cpi|hicp|inflation rate|consumer price index)\b")),
)

#: Names that look like a headline print but are a part of the country or a
#: survey of what people expect.
_NOT_HEADLINE: Final = _rx(r"\b(tokyo|expectations?|breakeven|swap|ppi)\b")


def classify(country: str | None, event: str | None) -> Optional[EventCategory]:
    """The category of one calendar row, or None for any other row."""
    if not country or not event:
        return None
    code = country.strip().upper()
    for category, countries, pattern in _RULES:
        if code in countries and pattern.search(event):
            if category == "cpi" and _NOT_HEADLINE.search(event):
                return None
            return category
    return None


def parse_categories(raw: str | None) -> frozenset[EventCategory] | None:
    """The `events` filter as a set, None when absent. An unknown key raises
    ValueError naming it."""
    if raw is None or not raw.strip():
        return None
    keys = {part.strip().lower() for part in raw.split(",") if part.strip()}
    unknown = sorted(keys.difference(CATEGORIES))
    if unknown:
        raise ValueError(f"unknown event type: {', '.join(unknown)}")
    return frozenset(keys)  # type: ignore[arg-type]
