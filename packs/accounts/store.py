"""The plan assignments: ``account_plans``, one row per user put on a plan."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from src.packs.accounts.plans import Plan, plans
from src.server.pack_api.db import get_db_connection, lock_user_writes
from src.server.pack_api.mcp_catalog import bump_user_versions


async def plan_of(user_id: str) -> str | None:
    """The plan id on record for the user; None where none is (the default)."""
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT plan FROM account_plans WHERE user_id = %s", (user_id,)
        )
        row = await cur.fetchone()
    return row[0] if row else None


async def current_plan(user_id: str) -> Plan:
    """The user's plan: the one on record, else the default. What another
    part of this pack reads a plan through; the rest of the server reads it
    through ``membership`` (``validate``), never from here."""
    return plans().get(await plan_of(user_id))


async def assignments() -> dict[str, dict[str, Any]]:
    """Every row: user id -> plan, who set it and when."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT user_id, plan, updated_by, updated_at FROM account_plans"
        )
        rows = await cur.fetchall()
    return {
        r["user_id"]: {
            "plan": r["plan"],
            "updated_by": r["updated_by"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    }


async def set_plan(user_id: str, plan_id: str, *, by: str | None) -> datetime | None:
    """Put the user on ``plan_id``; when it was written, or None for a user
    the app has no row for.

    In the same transaction it moves the MCP config version of each of the
    user's workspaces, since a built-in may be offered by plan
    (``audience.py``): a computer rebuilds its tools only when it moves."""
    async with get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        # Before the bump, as every bump takes it: a workspace inserted
        # after the bump's snapshot would otherwise keep the old version.
        await lock_user_writes(cur, user_id)
        await cur.execute(
            """
            INSERT INTO account_plans (user_id, plan, updated_by, updated_at)
            SELECT user_id, %s, %s, now() FROM users WHERE user_id = %s
            ON CONFLICT (user_id) DO UPDATE
                SET plan = EXCLUDED.plan,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = EXCLUDED.updated_at
            RETURNING updated_at
            """,
            (plan_id, by, user_id),
        )
        row = await cur.fetchone()
        if row:
            await bump_user_versions(cur, user_id)
    return row[0] if row else None
