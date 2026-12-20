"""The agent's forecast memory: recall a series' reasoning maps, record a
forecast, and record what the outcome taught.

The three tools stay hidden until the ``event-forecast`` skill loads, which
carries the order they are used in.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, ValidationError

from src.packs.desk import forecast_store as store
from src.packs.desk.forecasts import ForecastIn, MapIn, score, uniform_brier
from src.server.pack_api.feed import publish_pack_event

RECALL = "RecallEventMemory"
FORECAST = "RecordForecast"
OUTCOME = "RecordOutcome"
NAMES = (RECALL, FORECAST, OUTCOME)

PACK = "desk"
FORECASTS_CHANGED = "forecasts_changed"

_RECALL_DESCRIPTION = """Read what earlier forecasts of a recurring event left behind: up to three reasoning maps (factors, the links between them, when each link holds or fails) and any forecast of the series still waiting for its outcome.

Returns:
    The maps with each link labelled (M1.L1 ...), newest event first, without the past outcomes or probabilities. For a series with no memory, the names of the series that have some."""

_FORECAST_DESCRIPTION = """Record a probability forecast of a recurring event, so it is scored when the outcome is published.

Call it once per forecast, after every recalled link has a status from current evidence. Refused when the probabilities do not sum to 1, or when one option carries more than size_support allows.

Returns:
    The forecast's id, which RecordOutcome takes."""

_OUTCOME_DESCRIPTION = """Record what an event's outcome taught: store its reasoning map for the next forecast of the series, and score the forecast made of it.

Call it once the outcome is published and you have read why it came out that way. Without forecast_id it stores a map for a past event that was never forecast here.

Returns:
    The forecast's score against an even spread, and what was stored."""


class RecallArgs(BaseModel):
    series: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="The recurring event and its metric, e.g. 'US CPI m/m', 'NVDA quarterly revenue vs consensus'.",
    )


class OutcomeArgs(BaseModel):
    series: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="The series, spelled as on the forecast.",
    )
    forecast_id: str | None = Field(
        None,
        max_length=40,
        description="The forecast being resolved, from RecordForecast.",
    )
    outcome: str | None = Field(
        None,
        max_length=80,
        description="The label of the option that happened, exactly.",
    )
    actual: str | None = Field(
        None, max_length=120, description="The published figure, e.g. '+0.25% m/m'."
    )
    learned: MapIn = Field(
        ...,
        description=(
            "The reasoning map of this event, from reports that explain the outcome: which factors mattered and how "
            "they connected. No outcome, figure or probability goes in it."
        ),
    )


def _refusal(e: ValidationError) -> str:
    problems = "; ".join(
        err["msg"].removeprefix("Value error, ") for err in e.errors()[:5]
    )
    return f"Not recorded, fix and call again: {problems}"


def _render_map(n: int, row: dict[str, Any]) -> str:
    lines = [f"M{n} · {row['event']} ({row['event_date']})", "Factors:"]
    lines += [f"- {f['id']}: {f['name']}. Watch: {f['watch']}" for f in row["factors"]]
    lines.append("Links:")
    for link in row["links"]:
        lines.append(
            f"- M{n}.{link['id']}: {link['cause']} {link['relation']} {link['effect']}. {link['mechanism']} "
            f"Holds when: {link['holds_when']} Fails when: {link['fails_when']} [{link['source']}]"
        )
    if row.get("lesson"):
        lines.append(f"Lesson: {row['lesson']}")
    lines.append(f"Reopen: {row['reopen']}")
    return "\n".join(lines)


def _render_recall(series: str, found: dict[str, Any], today: date) -> str:
    parts: list[str] = []
    for f in found["pending"]:
        due = (
            "outcome due"
            if f["resolves_on"] <= today
            else f"resolves {f['resolves_on']}"
        )
        parts.append(
            f'Waiting for its outcome ({due}): {str(f["forecast_id"])[:8]} "{f["question"]}"'
        )
    if found["maps"]:
        parts.append(
            f'{len(found["maps"])} reasoning map(s) for "{series}", newest first. They are structure from past '
            "events, not evidence about this one: current evidence overrides them."
        )
        parts += [_render_map(i, row) for i, row in enumerate(found["maps"], 1)]
    elif not found["pending"]:
        if found["known"]:
            parts.append(
                f'No memory for "{series}". Series with memory: '
                + "; ".join(found["known"])
                + ". If this is one "
                "of them, recall it by that name; otherwise forecast without memory."
            )
        else:
            parts.append(
                f'No memory for "{series}" yet. Forecast without it; RecordOutcome starts the memory.'
            )
    else:
        parts.append(f'No reasoning map for "{series}" yet.')
    return "\n\n".join(parts)


def make_forecast_tools(
    user_id: str, workspace_id: str | None, thread_id: str | None
) -> tuple[Any, ...]:
    async def recall(series: str) -> str:
        return _render_recall(
            series.strip(), await store.recall(user_id, series), date.today()
        )

    async def record_forecast(**fields: Any) -> str:
        try:
            forecast = ForecastIn(**fields)
        except ValidationError as e:
            return _refusal(e)
        row = await store.record_forecast(
            user_id, forecast, workspace_id=workspace_id, thread_id=thread_id
        )
        await publish_pack_event(user_id, PACK, FORECASTS_CHANGED, change="recorded")
        top = max(row["options"], key=lambda o: o["probability"])
        return (
            f"Recorded forecast {str(row['forecast_id'])[:8]}: {top['label']} at {top['probability']:.0%}, "
            f"resolves {row['resolves_on']}. RecordOutcome takes that id once the outcome is published."
        )

    async def record_outcome(**fields: Any) -> str:
        try:
            args = OutcomeArgs(**fields)
        except ValidationError as e:
            return _refusal(e)
        forecast: dict[str, Any] | None = None
        brier: float | None = None
        hit: bool | None = None
        if args.forecast_id:
            matches = await store.find_open(user_id, args.forecast_id.strip())
            if len(matches) != 1:
                return (
                    f"Not recorded: no open forecast has id '{args.forecast_id}'. RecallEventMemory lists the "
                    "series' forecasts waiting for an outcome."
                )
            forecast = matches[0]
            if not args.outcome:
                return (
                    "Not recorded: give outcome, the label of the option that happened."
                )
            scored = score(forecast["options"], args.outcome)
            if scored is None:
                labels = "; ".join(f"'{o['label']}'" for o in forecast["options"])
                return f"Not recorded: outcome must be one of the forecast's options, exactly: {labels}."
            brier, hit = scored
        await store.record_outcome(
            user_id,
            series=forecast["series"] if forecast else args.series,
            learned=args.learned,
            forecast_id=str(forecast["forecast_id"]) if forecast else None,
            outcome=args.outcome.strip() if forecast and args.outcome else None,
            actual=args.actual,
            brier=brier,
            hit=hit,
            workspace_id=workspace_id,
            thread_id=thread_id,
        )
        await publish_pack_event(user_id, PACK, FORECASTS_CHANGED, change="resolved")
        stored = f"Stored the reasoning map of {args.learned.event} ({len(args.learned.links)} links)."
        if forecast is None:
            return stored
        bar = uniform_brier(len(forecast["options"]))
        verdict = "better than" if brier < bar else "no better than"
        return (
            f"Scored: the top call was {'right' if hit else 'wrong'}, Brier {brier:.3f}, {verdict} an even "
            f"spread ({bar:.3f}; lower is better). {stored}"
        )

    return (
        StructuredTool.from_function(
            coroutine=recall,
            name=RECALL,
            description=_RECALL_DESCRIPTION,
            args_schema=RecallArgs,
        ),
        StructuredTool.from_function(
            coroutine=record_forecast,
            name=FORECAST,
            description=_FORECAST_DESCRIPTION,
            args_schema=ForecastIn,
            handle_validation_error=_refusal,
        ),
        StructuredTool.from_function(
            coroutine=record_outcome,
            name=OUTCOME,
            description=_OUTCOME_DESCRIPTION,
            args_schema=OutcomeArgs,
            handle_validation_error=_refusal,
        ),
    )
