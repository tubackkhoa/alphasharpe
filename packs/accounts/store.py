"""The plan assignments (``account_plans``, one row per user put on a
plan), what the operator set for each plan (``account_plan_settings``), and
the turns a user started today (``conversation_usages``, the server's)."""

from __future__ import annotations

from collections.abc import Sequence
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
    """The user's plan: the one on record, else the default, as the file
    defines it. What another part of this pack reads a plan through; the rest
    of the server reads it through ``membership`` (``validate``), never from
    here."""
    return plans().get(await plan_of(user_id))


async def plan_in_force(user_id: str) -> Plan:
    """:func:`current_plan` with what the operator set for it (its models and
    turns a day): one read more, for a caller that reads those."""
    plan = await current_plan(user_id)
    row = await settings_of(plan.id)
    return (
        plan if row is None else plan.with_settings(row["models"], row["daily_queries"])
    )


async def settings_of(plan_id: str) -> dict[str, Any] | None:
    """What the operator set for a plan; None where the file's defaults stand."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT models, daily_queries FROM account_plan_settings WHERE plan = %s",
            (plan_id,),
        )
        return await cur.fetchone()


async def plan_settings() -> dict[str, dict[str, Any]]:
    """Every plan's row: plan id -> models, daily_queries, who set them, when."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT plan, models, daily_queries, updated_by, updated_at"
            " FROM account_plan_settings"
        )
        rows = await cur.fetchall()
    return {r.pop("plan"): r for r in rows}


async def set_plan_settings(
    plan_id: str,
    models: Sequence[str] | None,
    daily_queries: int | None,
    *,
    by: str | None,
) -> datetime:
    """Record both settings of a plan; when it was written."""
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO account_plan_settings
                (plan, models, daily_queries, updated_by, updated_at)
            VALUES (%s, %s, %s, %s, now())
            ON CONFLICT (plan) DO UPDATE
                SET models = EXCLUDED.models,
                    daily_queries = EXCLUDED.daily_queries,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = EXCLUDED.updated_at
            RETURNING updated_at
            """,
            (plan_id, None if models is None else list(models), daily_queries, by),
        )
        row = await cur.fetchone()
    return row[0]


async def users_on(plan_id: str) -> list[str]:
    """Every user the plan applies to: those put on it, and, for the default
    plan, every user with no row or a row naming a plan no longer defined."""
    defined = plans()
    async with get_db_connection() as conn, conn.cursor() as cur:
        if plan_id == defined.default:
            await cur.execute(
                """
                SELECT u.user_id FROM users u
                LEFT JOIN account_plans p ON p.user_id = u.user_id
                WHERE p.plan IS NULL OR p.plan = %s OR NOT (p.plan = ANY(%s))
                """,
                (plan_id, list(defined.by_id)),
            )
        else:
            await cur.execute(
                "SELECT user_id FROM account_plans WHERE plan = %s", (plan_id,)
            )
        return [r[0] for r in await cur.fetchall()]


#: The turns a daily limit counts, on the rows the server writes when a turn
#: ends (``conversation_usages``, one per turn and one per subagent run): the
#: main agent's turns (not ``task``, a subagent's, so a turn is counted once)
#: on the deployment's keys (not ``is_byok``), whatever started them (a
#: person's message, a chat app's, an automation, a wakeup), but not a
#: report-back the server posts itself (``system``) nor the answer to the
#: agent's own question (``resume_feedback``), which continue a turn already
#: counted. A turn still running is counted once it ends.
_TURNS_SINCE = """
    SELECT count(*) FROM conversation_usages u
    LEFT JOIN conversation_responses r USING (conversation_response_id)
    LEFT JOIN conversation_queries q
           ON q.conversation_thread_id = r.conversation_thread_id
          AND q.turn_index = r.turn_index
    WHERE u.user_id = %s AND u.created_at >= %s
      AND u.msg_type <> 'task' AND NOT u.is_byok
      AND (q.type IS NULL OR q.type NOT IN ('system', 'resume_feedback'))
"""


async def turns_since(user_id: str, since: datetime) -> int:
    """The turns a daily limit counts that the user started since ``since``."""
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(_TURNS_SINCE, (user_id, since))
        row = await cur.fetchone()
    return int(row[0]) if row else 0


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
