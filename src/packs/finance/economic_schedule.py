"""The published dates of the classified economic events, for when no data
source answers.

`economic_schedule.json` beside this file holds each publisher's own calendar
as read on its `compiled` date. A row built from it has the shape of an FMP
calendar row with no values, and says it came from the schedule. A series
with no stated clock time is placed at noon UTC, which keeps it on its day for
most readers, and marked `time_tba`.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.packs.finance.economic_events import CATEGORIES

_FILE = Path(__file__).with_name("economic_schedule.json")
_TBA = time(12, 0)


@lru_cache(maxsize=1)
def _rows() -> tuple[dict[str, Any], ...]:
    """Every scheduled event, oldest first. The file ships with the code, so
    reading it once per process holds no state a request could disagree on."""
    data = json.loads(_FILE.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for series in data["series"]:
        if series["category"] not in CATEGORIES:
            raise ValueError(f"unknown category in schedule: {series['category']}")
        zone = ZoneInfo(series["zone"])
        clock = series.get("time")
        for day in series["dates"]:
            d = date.fromisoformat(day)
            if clock:
                local = datetime.combine(d, time.fromisoformat(clock), tzinfo=zone)
                at = local.astimezone(timezone.utc)
            else:
                at = datetime.combine(d, _TBA, tzinfo=timezone.utc)
            rows.append({
                "date": at.strftime("%Y-%m-%d %H:%M:%S"),
                "country": series["country"],
                "event": series["event"],
                "currency": series["currency"],
                "previous": None,
                "estimate": None,
                "actual": None,
                "change": None,
                "impact": "High",
                "changePercentage": None,
                "category": series["category"],
                "source": "schedule",
                "time_tba": not clock,
            })
    rows.sort(key=lambda r: r["date"])
    return tuple(rows)


def scheduled(from_date: str, to_date: str) -> list[dict[str, Any]]:
    """The scheduled rows whose UTC day falls in the range, both ends kept."""
    return [dict(r) for r in _rows() if from_date <= r["date"][:10] <= to_date]
