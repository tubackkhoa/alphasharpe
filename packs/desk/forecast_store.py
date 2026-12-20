"""The rows behind forecast memory: forecasts, and the maps learned from them."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from src.packs.desk.forecasts import ForecastIn, MapIn, series_key
from src.server.pack_api.db import encoded_jsonb, get_db_connection, strip_pg_nul_str

#: How many past maps one forecast reads; more dilutes the newest structure.
MAPS_PER_RECALL = 3

_FORECAST = (
    "forecast_id, workspace_id, thread_id, series, instrument, question, options, link_checks, "
    "size_support, rationale, resolves_on, status, outcome, actual, brier, hit, resolved_at, created_at"
)
_MAP = "map_id, forecast_id, series, event, event_date, factors, links, lesson, reopen, created_at"


async def recall(user_id: str, series: str) -> dict[str, Any]:
    """The newest maps of ``series``, its forecasts still open, and, when the
    series is unknown, the names the user's memory does hold."""
    key = series_key(series)
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT {_MAP} FROM desk_reasoning_maps
            WHERE user_id = %s AND series_key = %s
            ORDER BY event_date DESC, created_at DESC LIMIT %s
            """,
            (user_id, key, MAPS_PER_RECALL),
        )
        maps = await cur.fetchall()
        await cur.execute(
            """
            SELECT forecast_id, question, resolves_on, options FROM desk_forecasts
            WHERE user_id = %s AND series_key = %s AND status = 'open'
            ORDER BY resolves_on
            """,
            (user_id, key),
        )
        pending = await cur.fetchall()
        known: list[str] = []
        if not maps and not pending:
            await cur.execute(
                """
                SELECT series FROM (
                    SELECT DISTINCT ON (series_key) series, created_at FROM (
                        SELECT series_key, series, created_at FROM desk_reasoning_maps WHERE user_id = %s
                        UNION ALL
                        SELECT series_key, series, created_at FROM desk_forecasts WHERE user_id = %s
                    ) s ORDER BY series_key, created_at DESC
                ) latest ORDER BY created_at DESC LIMIT 40
                """,
                (user_id, user_id),
            )
            known = [r["series"] for r in await cur.fetchall()]
    return {"maps": maps, "pending": pending, "known": known}


async def record_forecast(
    user_id: str,
    forecast: ForecastIn,
    *,
    workspace_id: str | None,
    thread_id: str | None,
) -> dict[str, Any]:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            INSERT INTO desk_forecasts
                (user_id, workspace_id, thread_id, series_key, series, instrument, question, options,
                 link_checks, size_support, rationale, resolves_on)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_FORECAST}
            """,
            (
                user_id,
                workspace_id or None,
                thread_id,
                series_key(forecast.series),
                strip_pg_nul_str(forecast.series.strip()),
                forecast.instrument,
                strip_pg_nul_str(forecast.question),
                encoded_jsonb(forecast.options_for_storage()),
                encoded_jsonb([c.model_dump() for c in forecast.link_checks]),
                forecast.size_support,
                strip_pg_nul_str(forecast.rationale) if forecast.rationale else None,
                forecast.resolves_on,
            ),
        )
        return await cur.fetchone()


async def find_open(user_id: str, ref: str) -> list[dict[str, Any]]:
    """The user's open forecasts whose id starts with ``ref``."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT {_FORECAST} FROM desk_forecasts
            WHERE user_id = %s AND status = 'open' AND forecast_id::text LIKE %s
            LIMIT 2
            """,
            (user_id, ref.replace("%", "").replace("_", "") + "%"),
        )
        return await cur.fetchall()


async def record_outcome(
    user_id: str,
    *,
    series: str,
    learned: MapIn,
    forecast_id: str | None,
    outcome: str | None,
    actual: str | None,
    brier: float | None,
    hit: bool | None,
    workspace_id: str | None,
    thread_id: str | None,
) -> dict[str, Any]:
    """Close the forecast, if there is one, and keep the map, in one transaction."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=dict_row) as cur,
    ):
        if forecast_id is not None:
            await cur.execute(
                """
                UPDATE desk_forecasts
                SET status = 'resolved', outcome = %s, actual = %s, brier = %s, hit = %s, resolved_at = now()
                WHERE user_id = %s AND forecast_id = %s AND status = 'open'
                """,
                (
                    outcome,
                    strip_pg_nul_str(actual) if actual else None,
                    brier,
                    hit,
                    user_id,
                    forecast_id,
                ),
            )
        await cur.execute(
            f"""
            INSERT INTO desk_reasoning_maps
                (user_id, workspace_id, thread_id, forecast_id, series_key, series, event, event_date,
                 factors, links, lesson, reopen)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_MAP}
            """,
            (
                user_id,
                workspace_id or None,
                thread_id,
                forecast_id,
                series_key(series),
                strip_pg_nul_str(series.strip()),
                strip_pg_nul_str(learned.event),
                learned.event_date,
                encoded_jsonb([f.model_dump() for f in learned.factors]),
                encoded_jsonb([link.model_dump() for link in learned.links]),
                strip_pg_nul_str(learned.lesson) if learned.lesson else None,
                strip_pg_nul_str(learned.reopen),
            ),
        )
        return await cur.fetchone()


async def list_forecasts(user_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT {_FORECAST} FROM desk_forecasts
            WHERE user_id = %s AND status <> 'void'
            ORDER BY (status = 'open') DESC, coalesce(resolved_at, created_at) DESC LIMIT %s
            """,
            (user_id, limit),
        )
        return await cur.fetchall()


async def list_maps(user_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT {_MAP} FROM desk_reasoning_maps
            WHERE user_id = %s ORDER BY event_date DESC, created_at DESC LIMIT %s
            """,
            (user_id, limit),
        )
        return await cur.fetchall()


async def delete_forecast(user_id: str, forecast_id: str) -> bool:
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM desk_forecasts WHERE user_id = %s AND forecast_id = %s",
            (user_id, forecast_id),
        )
        return cur.rowcount > 0


async def delete_map(user_id: str, map_id: str) -> bool:
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM desk_reasoning_maps WHERE user_id = %s AND map_id = %s",
            (user_id, map_id),
        )
        return cur.rowcount > 0
