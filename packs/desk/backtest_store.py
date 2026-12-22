"""The rows behind the Desk's backtests."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg.rows import dict_row, tuple_row

from src.packs.desk.backtests import BacktestIn
from src.server.pack_api.db import encoded_jsonb, get_db_connection, strip_pg_nul_str

_SUMMARY = (
    "backtest_id, workspace_id, name, symbol, timeframe, start_date, end_date, "
    "inputs, metrics, created_at"
)


async def insert(
    conn: Any, workspace_id: str, runs: Sequence[BacktestIn]
) -> str | None:
    """Save ``runs`` for the owner of ``workspace_id``, whose id is returned.
    A job names its workspace and no person, and a shared workspace's jobs are
    several people's, so those are saved for no one (None)."""
    async with conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            SELECT w.user_id FROM workspaces w
            WHERE w.workspace_id = %s AND NOT EXISTS (
                SELECT 1 FROM shared_workspaces s WHERE s.workspace_id = w.workspace_id
            )
            """,
            (workspace_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        for run in runs:
            await cur.execute(
                """
                INSERT INTO desk_backtests
                    (user_id, workspace_id, name, symbol, timeframe, start_date, end_date,
                     inputs, metrics, report)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    row[0],
                    workspace_id,
                    strip_pg_nul_str(run.name),
                    strip_pg_nul_str(run.symbol),
                    strip_pg_nul_str(run.timeframe),
                    run.start,
                    run.end,
                    encoded_jsonb([i.model_dump() for i in run.inputs]),
                    encoded_jsonb(run.metrics.model_dump()),
                    encoded_jsonb(run.model_dump(mode="json")),
                ),
            )
        return row[0]


async def list_runs(user_id: str, *, limit: int) -> list[dict[str, Any]]:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_SUMMARY} FROM desk_backtests WHERE user_id = %s "
            "ORDER BY created_at DESC, backtest_id LIMIT %s",
            (user_id, limit),
        )
        return await cur.fetchall()


async def get_run(user_id: str, backtest_id: str) -> dict[str, Any] | None:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_SUMMARY}, report FROM desk_backtests WHERE user_id = %s AND backtest_id = %s",
            (user_id, backtest_id),
        )
        return await cur.fetchone()


async def delete_run(user_id: str, backtest_id: str) -> bool:
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM desk_backtests WHERE user_id = %s AND backtest_id = %s",
            (user_id, backtest_id),
        )
        return cur.rowcount > 0
