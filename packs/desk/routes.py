"""The Desk page's routes: the user's tracked plans, their forecasts of
recurring events and the reasoning maps kept from them."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel

from src.packs.desk import forecast_store, store
from src.packs.desk.forecast_tools import FORECASTS_CHANGED
from src.packs.desk.forecasts import uniform_brier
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
