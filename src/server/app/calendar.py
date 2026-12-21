"""Calendar endpoints — economic releases and earnings announcements."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from src.data_client.fmp.fmp_client import FMPClient
from src.packs.finance.economic_events import classify, parse_categories
from src.packs.finance.economic_schedule import scheduled
from src.server.models.calendar import (
    EarningsCalendarResponse,
    EarningsEvent,
    EconomicCalendarResponse,
    EconomicEvent,
)
from src.server.services.cache import economic_cache_service as economic_cache
from src.server.services.cache.earnings_cache_service import EarningsCacheService
from src.server.dependencies.principal import DataReadUserId

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/calendar", tags=["Calendar"])

_earnings_cache = EarningsCacheService()

_IMPACTS = frozenset({"low", "medium", "high"})


def _default_dates(
    from_date: Optional[str], to_date: Optional[str]
) -> tuple[str, str]:
    """Fill in missing dates with today and the week after the start; a date given
    must be an ISO day, and the range must not end before it starts."""
    try:
        first = date.fromisoformat(from_date) if from_date else date.today()
        last = date.fromisoformat(to_date) if to_date else first + timedelta(days=7)
    except ValueError:
        raise HTTPException(status_code=422, detail="from and to must be YYYY-MM-DD") from None
    from_date, to_date = first.isoformat(), last.isoformat()
    if first > last:
        raise HTTPException(status_code=422, detail="from is after to")
    return from_date, to_date


def _parse_impact(raw: Optional[str]) -> Optional[frozenset[str]]:
    if raw is None or not raw.strip():
        return None
    levels = {part.strip().lower() for part in raw.split(",") if part.strip()}
    unknown = sorted(levels.difference(_IMPACTS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown impact: {', '.join(unknown)}")
    return frozenset(levels)


def _economic_events(
    provider: list[dict],
    from_date: str,
    to_date: str,
    categories: Optional[frozenset[str]],
    impacts: Optional[frozenset[str]],
) -> list[EconomicEvent]:
    """The provider's rows, each with its category, plus the published
    schedule's rows for any event the provider has no row for on that day;
    oldest first, kept when they pass both filters."""
    items = [{**item, "category": classify(item.get("country"), item.get("event"))} for item in provider]
    covered = {(item["category"], str(item.get("date", ""))[:10]) for item in items if item["category"]}
    items += [row for row in scheduled(from_date, to_date) if (row["category"], row["date"][:10]) not in covered]
    items.sort(key=lambda item: str(item.get("date", "")))

    events = []
    for item in items:
        event = EconomicEvent(**item)
        if categories is not None and event.category not in categories:
            continue
        if impacts is not None and (event.impact or "").lower() not in impacts:
            continue
        events.append(event)
    return events


async def _provider_rows(from_date: str, to_date: str) -> list[dict]:
    """FMP's rows for the range, cached; none when FMP is not set up or fails,
    so the published schedule still answers."""
    cached = await economic_cache.get(from_date, to_date)
    if cached is not None:
        return cached
    try:
        fmp_client = FMPClient()
    except (ValueError, ImportError):
        return []
    try:
        raw = await fmp_client.get_economic_calendar(from_date=from_date, to_date=to_date)
        items = list(raw or [])
        # A cut read is served but not kept, as the earnings route does.
        if not getattr(raw, "truncated", False):
            await economic_cache.put(items, from_date, to_date)
        return items
    except Exception as e:
        logger.warning("Economic calendar read failed, serving the published schedule: %s", e)
        return []
    finally:
        await fmp_client.close()


@router.get("/economic", response_model=EconomicCalendarResponse)
async def get_economic_calendar(
    user_id: DataReadUserId,
    from_date: Optional[str] = Query(
        None, alias="from", description="Start date (YYYY-MM-DD). Defaults to today."
    ),
    to_date: Optional[str] = Query(
        None, alias="to", description="End date (YYYY-MM-DD). Defaults to 7 days after from."
    ),
    events: Optional[str] = Query(
        None,
        description="Comma list of event types to keep: fomc, boe, ecb, boj, cpi, pce, nfp, adp.",
    ),
    impact: Optional[str] = Query(
        None, description="Comma list of impact levels to keep: low, medium, high."
    ),
) -> EconomicCalendarResponse:
    """Get upcoming and past economic data releases (GDP, CPI, etc.), each with
    its event type when it is one of the central bank decisions or releases
    `events` names. Those events also come from their publishers' own
    calendars (`source: schedule`, no values) wherever the data provider has
    no row for them."""
    from_date, to_date = _default_dates(from_date, to_date)
    try:
        categories = parse_categories(events)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    impacts = _parse_impact(impact)

    provider = await _provider_rows(from_date, to_date)
    rows = _economic_events(provider, from_date, to_date, categories, impacts)
    return EconomicCalendarResponse(data=rows, count=len(rows))


@router.get("/earnings", response_model=EarningsCalendarResponse)
async def get_earnings_calendar(
    user_id: DataReadUserId,
    from_date: Optional[str] = Query(
        None, alias="from", description="Start date (YYYY-MM-DD). Defaults to today."
    ),
    to_date: Optional[str] = Query(
        None, alias="to", description="End date (YYYY-MM-DD). Defaults to 7 days after from."
    ),
) -> EarningsCalendarResponse:
    """Get upcoming and past earnings announcements with EPS and revenue data."""
    from_date, to_date = _default_dates(from_date, to_date)

    # Check cache
    cached = await _earnings_cache.get(from_date, to_date)
    if cached is not None:
        events = [EarningsEvent(**item) for item in cached]
        return EarningsCalendarResponse(data=events, count=len(events))

    try:
        fmp_client = FMPClient()
    except (ValueError, ImportError):
        # FMP unavailable — no fallback for earnings calendar
        return EarningsCalendarResponse(data=[], count=0)

    try:
        try:
            raw = await fmp_client.get_earnings_calendar_by_date(
                from_date=from_date, to_date=to_date
            )
            items = raw or []
            events = [EarningsEvent(**item) for item in items]

            # Populate cache; a cut read is served but not kept
            if not getattr(raw, "truncated", False):
                await _earnings_cache.set(items, from_date, to_date)

            return EarningsCalendarResponse(data=events, count=len(events))
        finally:
            await fmp_client.close()

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error fetching earnings calendar: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
