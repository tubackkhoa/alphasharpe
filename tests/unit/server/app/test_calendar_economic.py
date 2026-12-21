"""The economic-calendar route (src/server/app/calendar.py): each row's event
type, the `events` and `impact` filters, the cache, and the published
schedule that fills in what FMP lacks, or everything when FMP is not set up."""

from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from tests.conftest import create_test_app

pytestmark = pytest.mark.asyncio


def _row(country, event, impact="High", **extra):
    return {
        "date": "2026-12-18 13:30:00",
        "country": country,
        "event": event,
        "currency": "USD",
        "previous": 0.3,
        "estimate": 0.2,
        "actual": None,
        "change": None,
        "impact": impact,
        "changePercentage": None,
        **extra,
    }


ROWS = [
    _row("US", "Fed Interest Rate Decision"),
    _row("US", "Inflation Rate YoY"),
    _row("US", "ADP Employment Change", impact="Medium"),
    _row("US", "3-Month Bill Auction", impact="Low"),
    _row("JP", "Tokyo CPI YoY", impact="Medium"),
]


@pytest_asyncio.fixture
async def client():
    from src.server.app.calendar import router

    app = create_test_app(router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _fmp(rows):
    fmp = AsyncMock()
    fmp.get_economic_calendar = AsyncMock(return_value=rows)
    fmp.close = AsyncMock()
    return fmp


def _sched(category, day, event, time="12:30:00", country="US"):
    return {
        "date": f"{day} {time}", "country": country, "event": event, "currency": "USD",
        "previous": None, "estimate": None, "actual": None, "change": None,
        "impact": "High", "changePercentage": None, "category": category,
        "source": "schedule", "time_tba": False,
    }


async def _get(client, url, fmp, cached=None, schedule=()):
    """One request with FMP, the cache and the published schedule stubbed."""
    cache_put = AsyncMock()
    with (
        patch("src.server.app.calendar.FMPClient", return_value=fmp),
        patch("src.server.app.calendar.economic_cache.get", AsyncMock(return_value=cached)),
        patch("src.server.app.calendar.economic_cache.put", cache_put),
        patch("src.server.app.calendar.scheduled", lambda f, t: [dict(r) for r in schedule]),
    ):
        resp = await client.get(url)
    return resp, cache_put


async def test_default_returns_every_row_with_its_category(client):
    resp, cache_put = await _get(client, "/api/v1/calendar/economic?from=2026-12-14&to=2026-12-21", _fmp(ROWS))

    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 5
    assert [r["category"] for r in body["data"]] == ["fomc", "cpi", "adp", None, None]
    cache_put.assert_awaited_once_with(ROWS, "2026-12-14", "2026-12-21")


async def test_events_filter_keeps_only_those_types(client):
    resp, _ = await _get(client, "/api/v1/calendar/economic?events=fomc,cpi", _fmp(ROWS))

    body = resp.json()
    assert [r["event"] for r in body["data"]] == ["Fed Interest Rate Decision", "Inflation Rate YoY"]
    assert body["count"] == 2


async def test_impact_filter_is_case_insensitive(client):
    resp, _ = await _get(client, "/api/v1/calendar/economic?impact=medium,LOW", _fmp(ROWS))

    assert [r["event"] for r in resp.json()["data"]] == [
        "ADP Employment Change", "3-Month Bill Auction", "Tokyo CPI YoY",
    ]


async def test_both_filters_combine(client):
    resp, _ = await _get(client, "/api/v1/calendar/economic?events=adp,cpi&impact=high", _fmp(ROWS))

    assert [r["category"] for r in resp.json()["data"]] == ["cpi"]


@pytest.mark.parametrize("query", ["events=gdp", "impact=extreme"])
async def test_unknown_filter_value_is_refused(client, query):
    fmp = _fmp(ROWS)
    resp, _ = await _get(client, f"/api/v1/calendar/economic?{query}", fmp)

    assert resp.status_code == 422
    fmp.get_economic_calendar.assert_not_awaited()


async def test_a_cached_read_skips_fmp(client):
    fmp = _fmp([])
    resp, cache_put = await _get(client, "/api/v1/calendar/economic?events=fomc", fmp, cached=ROWS)

    assert [r["category"] for r in resp.json()["data"]] == ["fomc"]
    fmp.get_economic_calendar.assert_not_awaited()
    cache_put.assert_not_awaited()


async def test_a_truncated_read_is_served_but_not_cached(client):
    class Cut(list):
        truncated = True

    resp, cache_put = await _get(client, "/api/v1/calendar/economic", _fmp(Cut(ROWS)))

    assert resp.json()["count"] == 5
    cache_put.assert_not_awaited()


async def test_no_fmp_key_serves_the_published_schedule(client):
    schedule = [_sched("fomc", "2026-12-09", "Fed Interest Rate Decision", "19:00:00")]
    with (
        patch("src.server.app.calendar.FMPClient", side_effect=ValueError("no key")),
        patch("src.server.app.calendar.economic_cache.get", AsyncMock(return_value=None)),
        patch("src.server.app.calendar.scheduled", lambda f, t: [dict(r) for r in schedule]),
    ):
        resp = await client.get("/api/v1/calendar/economic?events=fomc")

    body = resp.json()
    assert resp.status_code == 200
    assert body["count"] == 1
    assert (body["data"][0]["source"], body["data"][0]["actual"]) == ("schedule", None)


async def test_a_failed_fmp_read_serves_the_published_schedule(client):
    fmp = _fmp(ROWS)
    fmp.get_economic_calendar.side_effect = RuntimeError("502 from FMP")
    resp, cache_put = await _get(
        client, "/api/v1/calendar/economic", fmp, schedule=[_sched("nfp", "2026-12-18", "Non Farm Payrolls")]
    )

    assert resp.status_code == 200
    assert [r["category"] for r in resp.json()["data"]] == ["nfp"]
    cache_put.assert_not_awaited()


async def test_the_schedule_fills_only_what_fmp_lacks_that_day(client):
    schedule = [
        _sched("cpi", "2026-12-18", "Inflation Rate YoY"),           # FMP has CPI that day
        _sched("fomc", "2026-12-18", "Fed Interest Rate Decision"),  # and the decision
        _sched("pce", "2026-12-17", "PCE Price Index YoY"),          # FMP has no PCE
    ]
    resp, _ = await _get(client, "/api/v1/calendar/economic?events=fomc,cpi,pce", _fmp(ROWS), schedule=schedule)

    rows = resp.json()["data"]
    assert [(r["category"], r["source"]) for r in rows] == [
        ("pce", "schedule"), ("fomc", "fmp"), ("cpi", "fmp"),
    ]
