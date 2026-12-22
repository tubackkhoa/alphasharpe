"""The Desk page's routes: the user's tracked plans, their forecasts of
recurring events and the reasoning maps kept from them, the central bank
officials they follow with what those officials said, and their backtests."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel

from src.packs.desk import backtest_store, forecast_store, official_store, store
from src.packs.desk.backtests import BACKTESTS_CHANGED
from src.packs.desk.forecast_tools import FORECASTS_CHANGED
from src.packs.desk.forecasts import uniform_brier
from src.packs.desk.official_tools import OFFICIALS_CHANGED
from src.packs.desk.officials import Vote, roster
from src.packs.desk.tools import PACK, PLANS_CHANGED
from src.server.pack_api.feed import publish_pack_event
from src.server.pack_api.http import CurrentUserId, pack_refusal

router = APIRouter(prefix="/api/v1/desk", tags=["Desk"])


class PlanResponse(BaseModel):
    plan_id: str
    workspace_id: str | None
    thread_id: str | None
    instrument: str
    quote_symbol: str | None
    venue: str
    reference_price: float | None
    headline: str
    bias: str
    valid_until: date
    setups: list[dict[str, Any]]
    rules: list[str]
    events: list[dict[str, Any]]
    file_path: str | None
    status: str
    created_at: datetime


class PlanListResponse(BaseModel):
    plans: list[PlanResponse]


class StatusRequest(BaseModel):
    status: Literal["open", "closed"]


def _plan(row: dict[str, Any]) -> PlanResponse:
    return PlanResponse(**{**row, "plan_id": str(row["plan_id"])})


def _plan_id(plan_id: str) -> str:
    try:
        return str(uuid.UUID(plan_id))
    except ValueError as e:
        raise pack_refusal(PACK, "not_found", "No such plan.", status_code=404) from e


@router.get("/plans", response_model=PlanListResponse)
async def list_plans(
    user_id: CurrentUserId,
    status: Literal["open", "closed", "superseded"] = "open",
    limit: int = Query(50, ge=1, le=200),
) -> PlanListResponse:
    return PlanListResponse(
        plans=[
            _plan(r)
            for r in await store.list_plans(user_id, status=status, limit=limit)
        ]
    )


@router.patch("/plans/{plan_id}", response_model=PlanResponse)
async def set_plan_status(
    plan_id: str, request: StatusRequest, user_id: CurrentUserId
) -> PlanResponse:
    row = await store.set_status(user_id, _plan_id(plan_id), request.status)
    if row is None:
        raise pack_refusal(PACK, "not_found", "No such plan.", status_code=404)
    await publish_pack_event(
        user_id, PACK, PLANS_CHANGED, change=request.status, plan_id=plan_id
    )
    return _plan(row)


@router.delete("/plans/{plan_id}", status_code=204)
async def delete_plan(plan_id: str, user_id: CurrentUserId) -> Response:
    if not await store.delete_plan(user_id, _plan_id(plan_id)):
        raise pack_refusal(PACK, "not_found", "No such plan.", status_code=404)
    await publish_pack_event(
        user_id, PACK, PLANS_CHANGED, change="deleted", plan_id=plan_id
    )
    return Response(status_code=204)


class ForecastResponse(BaseModel):
    forecast_id: str
    workspace_id: str | None
    thread_id: str | None
    series: str
    instrument: str | None
    question: str
    options: list[dict[str, Any]]
    link_checks: list[dict[str, Any]]
    size_support: str
    rationale: str | None
    resolves_on: date
    status: str
    outcome: str | None
    actual: str | None
    brier: float | None
    #: What an even spread over this forecast's options scores: the bar to beat.
    even_brier: float
    hit: bool | None
    resolved_at: datetime | None
    created_at: datetime


class MapResponse(BaseModel):
    map_id: str
    series: str
    event: str
    event_date: date
    factors: list[dict[str, Any]]
    links: list[dict[str, Any]]
    lesson: str | None
    reopen: str
    created_at: datetime


class Record(BaseModel):
    """How the resolved forecasts did. Scores are null with none resolved."""

    resolved: int
    open: int
    hits: int
    brier: float | None
    even_brier: float | None


class ForecastsResponse(BaseModel):
    record: Record
    forecasts: list[ForecastResponse]
    maps: list[MapResponse]


def _row_id(value: str, what: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError as e:
        raise pack_refusal(
            PACK, "not_found", f"No such {what}.", status_code=404
        ) from e


@router.get("/forecasts", response_model=ForecastsResponse)
async def list_forecasts(user_id: CurrentUserId) -> ForecastsResponse:
    forecasts = [
        ForecastResponse(
            **{
                **r,
                "forecast_id": str(r["forecast_id"]),
                "even_brier": uniform_brier(len(r["options"])),
            }
        )
        for r in await forecast_store.list_forecasts(user_id)
    ]
    maps = [
        MapResponse(
            **{k: v for k, v in r.items() if k != "forecast_id"}
            | {"map_id": str(r["map_id"])}
        )
        for r in await forecast_store.list_maps(user_id)
    ]
    scored = [f for f in forecasts if f.status == "resolved" and f.brier is not None]
    n = len(scored)
    return ForecastsResponse(
        record=Record(
            resolved=n,
            open=sum(1 for f in forecasts if f.status == "open"),
            hits=sum(1 for f in scored if f.hit),
            brier=round(sum(f.brier for f in scored) / n, 4) if n else None,
            even_brier=round(sum(f.even_brier for f in scored) / n, 4) if n else None,
        ),
        forecasts=forecasts,
        maps=maps,
    )


@router.delete("/forecasts/{forecast_id}", status_code=204)
async def delete_forecast(forecast_id: str, user_id: CurrentUserId) -> Response:
    if not await forecast_store.delete_forecast(
        user_id, _row_id(forecast_id, "forecast")
    ):
        raise pack_refusal(PACK, "not_found", "No such forecast.", status_code=404)
    await publish_pack_event(user_id, PACK, FORECASTS_CHANGED, change="deleted")
    return Response(status_code=204)


@router.delete("/maps/{map_id}", status_code=204)
async def delete_map(map_id: str, user_id: CurrentUserId) -> Response:
    if not await forecast_store.delete_map(user_id, _row_id(map_id, "map")):
        raise pack_refusal(PACK, "not_found", "No such map.", status_code=404)
    await publish_pack_event(user_id, PACK, FORECASTS_CHANGED, change="deleted")
    return Response(status_code=204)


class BankResponse(BaseModel):
    key: str
    name: str
    short: str
    x: str
    speeches: str
    roster: str
    followed: bool


class OfficialResponse(BaseModel):
    key: str
    name: str
    bank: str
    role: str
    #: This year's; null when the roster does not cover the year.
    vote: Vote | None
    speeches: str | None
    site: str | None
    profile: str | None
    #: Followed by name; a followed bank covers the rest of its officials.
    followed: bool


class OfficialsResponse(BaseModel):
    compiled: date
    year: int
    banks: list[BankResponse]
    officials: list[OfficialResponse]


class OfficialItemResponse(BaseModel):
    item_id: str
    bank: str
    official_key: str | None
    kind: str
    title: str
    url: str
    published_at: datetime
    summary: str | None
    found_at: datetime


class OfficialItemsResponse(BaseModel):
    items: list[OfficialItemResponse]


@router.get("/officials", response_model=OfficialsResponse)
async def list_officials(user_id: CurrentUserId) -> OfficialsResponse:
    r = roster()
    follows = await official_store.follows(user_id)
    year = date.today().year
    return OfficialsResponse(
        compiled=r.compiled,
        year=year,
        banks=[
            BankResponse(**b.model_dump(), followed=b.key in follows) for b in r.banks
        ],
        officials=[
            OfficialResponse(
                **o.model_dump(exclude={"votes"}),
                vote=o.vote_in(year),
                followed=o.key in follows,
            )
            for o in r.officials
        ],
    )


def _subject(key: str) -> tuple[str, str]:
    r = roster()
    key = key.strip().lower()
    if r.official(key):
        return "official", key
    if r.bank(key):
        return "bank", key
    raise pack_refusal(PACK, "not_found", "No such official or bank.", status_code=404)


@router.put("/officials/follows/{key}", status_code=204)
async def follow_official(key: str, user_id: CurrentUserId) -> Response:
    subject, key = _subject(key)
    await official_store.follow(user_id, subject, key)
    await publish_pack_event(user_id, PACK, OFFICIALS_CHANGED, change="followed")
    return Response(status_code=204)


@router.delete("/officials/follows/{key}", status_code=204)
async def unfollow_official(key: str, user_id: CurrentUserId) -> Response:
    _, key = _subject(key)
    if await official_store.unfollow(user_id, key):
        await publish_pack_event(user_id, PACK, OFFICIALS_CHANGED, change="unfollowed")
    return Response(status_code=204)


@router.get("/officials/items", response_model=OfficialItemsResponse)
async def list_official_items(
    user_id: CurrentUserId,
    bank: str | None = None,
    official: str | None = None,
    limit: int = Query(100, ge=1, le=300),
) -> OfficialItemsResponse:
    rows = await official_store.list_items(
        user_id, bank=bank, official=official, limit=limit
    )
    return OfficialItemsResponse(
        items=[
            OfficialItemResponse(
                **{k: v for k, v in r.items() if k not in {"workspace_id", "thread_id"}}
                | {"item_id": str(r["item_id"])}
            )
            for r in rows
        ]
    )


class BacktestSummary(BaseModel):
    backtest_id: str
    workspace_id: str | None
    name: str
    symbol: str
    timeframe: str
    start_date: date
    end_date: date
    inputs: list[dict[str, Any]]
    metrics: dict[str, Any]
    created_at: datetime


class BacktestsResponse(BaseModel):
    backtests: list[BacktestSummary]


class BacktestResponse(BacktestSummary):
    #: The run as its engine recorded it (``backtests.BacktestIn``).
    report: dict[str, Any]


@router.get("/backtests", response_model=BacktestsResponse)
async def list_backtests(
    user_id: CurrentUserId, limit: int = Query(100, ge=1, le=300)
) -> BacktestsResponse:
    return BacktestsResponse(
        backtests=[
            BacktestSummary(**{**r, "backtest_id": str(r["backtest_id"])})
            for r in await backtest_store.list_runs(user_id, limit=limit)
        ]
    )


@router.get("/backtests/{backtest_id}", response_model=BacktestResponse)
async def get_backtest(backtest_id: str, user_id: CurrentUserId) -> BacktestResponse:
    row = await backtest_store.get_run(user_id, _row_id(backtest_id, "backtest"))
    if row is None:
        raise pack_refusal(PACK, "not_found", "No such backtest.", status_code=404)
    return BacktestResponse(**{**row, "backtest_id": str(row["backtest_id"])})


@router.delete("/backtests/{backtest_id}", status_code=204)
async def delete_backtest(backtest_id: str, user_id: CurrentUserId) -> Response:
    if not await backtest_store.delete_run(user_id, _row_id(backtest_id, "backtest")):
        raise pack_refusal(PACK, "not_found", "No such backtest.", status_code=404)
    await publish_pack_event(user_id, PACK, BACKTESTS_CHANGED, change="deleted")
    return Response(status_code=204)
