"""What the dashboard reads and changes.

Two databases: the app's (profiles, workspaces, threads, spend), through the
server's pool, and Supabase Auth's (accounts, sessions, blocks), through a
connection of its own. Auth's sits beside the app's on one Postgres in the
usual self-hosted setup, so by default it is reached with the app's
credentials and the database name ``supabase_auth``;
``ADMIN_AUTH_DATABASE_URL`` names another. Without it the dashboard still
lists the app's users, and the actions are off.

Blocking writes ``banned_until``, which Supabase Auth checks at every sign-in
and token refresh, and deletes the person's sessions, so their refresh tokens
die with them. An access token already issued stays good until it expires
(``GOTRUE_JWT_EXP``, an hour by default).
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, AsyncIterator
from urllib.parse import quote_plus

import psycopg
from psycopg.rows import dict_row

from src.server.pack_api.db import get_db_connection

logger = logging.getLogger(__name__)

_COST = "coalesce((token_usage->>'total_cost')::numeric, 0)"


def _auth_dsn() -> str:
    explicit = os.getenv("ADMIN_AUTH_DATABASE_URL", "").strip()
    if explicit:
        return explicit
    user = quote_plus(os.getenv("DB_USER", "postgres"))
    password = quote_plus(os.getenv("DB_PASSWORD", "postgres"))
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("ADMIN_AUTH_DB_NAME", "supabase_auth")
    sslmode = os.getenv("DB_SSLMODE", "prefer")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}?sslmode={sslmode}"


@asynccontextmanager
async def _auth_db() -> AsyncIterator[psycopg.AsyncConnection]:
    conn = await psycopg.AsyncConnection.connect(
        _auth_dsn(), connect_timeout=5, autocommit=False
    )
    try:
        yield conn
    finally:
        await conn.close()


async def _app_users() -> dict[str, dict[str, Any]]:
    async with get_db_connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"""
                with ws as (
                    select user_id, count(*) as workspaces, max(last_activity_at) as ws_active
                      from workspaces where status <> 'deleted' group by user_id
                ), th as (
                    select w.user_id, count(*) as threads
                      from conversation_threads t join workspaces w using (workspace_id)
                     group by w.user_id
                ), us as (
                    select user_id,
                           count(*) as turns,
                           count(*) filter (where created_at > now() - interval '30 days') as turns_30d,
                           sum({_COST}) as cost,
                           sum({_COST}) filter (where created_at > now() - interval '30 days') as cost_30d,
                           max(created_at) as last_turn_at
                      from conversation_usages group by user_id
                ), cp as (
                    select user_id, count(*) as computers,
                           count(*) filter (where status = 'running') as computers_running
                      from computers group by user_id
                )
                select u.user_id, u.email, u.name, u.avatar_url, u.auth_provider,
                       u.created_at, u.last_login_at, u.byok_enabled, u.timezone,
                       coalesce(ws.workspaces, 0) as workspaces,
                       coalesce(th.threads, 0) as threads,
                       coalesce(us.turns, 0) as turns,
                       coalesce(us.turns_30d, 0) as turns_30d,
                       coalesce(us.cost, 0) as cost,
                       coalesce(us.cost_30d, 0) as cost_30d,
                       us.last_turn_at,
                       coalesce(cp.computers, 0) as computers,
                       coalesce(cp.computers_running, 0) as computers_running
                  from users u
                  left join ws on ws.user_id = u.user_id
                  left join th on th.user_id = u.user_id
                  left join us on us.user_id = u.user_id
                  left join cp on cp.user_id = u.user_id
                """
            )
            return {row["user_id"]: row for row in await cur.fetchall()}


async def _auth_users() -> dict[str, dict[str, Any]]:
    async with _auth_db() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                select u.id::text as id, u.email, u.created_at, u.last_sign_in_at,
                       u.banned_until, u.email_confirmed_at, u.is_anonymous,
                       u.raw_app_meta_data->'providers' as providers,
                       coalesce(u.raw_user_meta_data->>'full_name', u.raw_user_meta_data->>'name') as name,
                       coalesce(u.raw_user_meta_data->>'avatar_url', u.raw_user_meta_data->>'picture') as avatar_url,
                       coalesce(s.sessions, 0) as sessions, s.last_seen
                  from auth.users u
                  left join (
                      select user_id, count(*) as sessions,
                             max(greatest(updated_at, refreshed_at at time zone 'UTC', created_at)) as last_seen
                        from auth.sessions
                       where not_after is null or not_after > now()
                       group by user_id
                  ) s on s.user_id = u.id
                 where u.deleted_at is null
                """
            )
            return {row["id"]: row for row in await cur.fetchall()}


def _recency(user: dict[str, Any]) -> float:
    when = user["last_seen_at"] or user["last_sign_in_at"] or user["created_at"]
    return when.timestamp() if isinstance(when, datetime) else 0.0


def _num(value: Any) -> float:
    return round(float(value or 0), 4)


async def overview() -> dict[str, Any]:
    """Every user the app or Supabase Auth knows, merged by id, with totals."""
    app = await _app_users()
    auth: dict[str, dict[str, Any]] = {}
    auth_error: str | None = None
    try:
        auth = await _auth_users()
    except Exception as exc:  # noqa: BLE001 - the page still lists the app's users
        logger.warning("admin: Supabase Auth database unreachable: %s", exc)
        auth_error = type(exc).__name__

    users = []
    for uid in set(app) | set(auth):
        a, s = app.get(uid, {}), auth.get(uid, {})
        providers = s.get("providers") or (
            [a["auth_provider"]] if a.get("auth_provider") else []
        )
        users.append(
            {
                "id": uid,
                "email": s.get("email") or a.get("email"),
                "name": a.get("name") or s.get("name"),
                "avatar_url": a.get("avatar_url") or s.get("avatar_url"),
                "providers": providers,
                "created_at": s.get("created_at") or a.get("created_at"),
                "last_sign_in_at": s.get("last_sign_in_at") or a.get("last_login_at"),
                "last_seen_at": s.get("last_seen"),
                "confirmed": bool(s.get("email_confirmed_at")) if s else None,
                "banned_until": s.get("banned_until"),
                "sessions": s.get("sessions", 0),
                "in_app": bool(a),
                "in_auth": bool(s),
                "timezone": a.get("timezone"),
                "byok": bool(a.get("byok_enabled")),
                "workspaces": a.get("workspaces", 0),
                "threads": a.get("threads", 0),
                "computers": a.get("computers", 0),
                "computers_running": a.get("computers_running", 0),
                "turns": a.get("turns", 0),
                "turns_30d": a.get("turns_30d", 0),
                "cost_usd": _num(a.get("cost")),
                "cost_30d_usd": _num(a.get("cost_30d")),
                "last_turn_at": a.get("last_turn_at"),
            }
        )
    users.sort(key=_recency, reverse=True)
    return {"auth_db": auth_error is None, "auth_error": auth_error, "users": users}


async def _exists(cur: psycopg.AsyncCursor, user_id: str) -> bool:
    await cur.execute(
        "select 1 from auth.users where id = %s::uuid and deleted_at is null",
        (user_id,),
    )
    return await cur.fetchone() is not None


async def sign_out(user_id: str) -> int | None:
    """End every session the person holds. None if no such account."""
    async with _auth_db() as conn:
        async with conn.cursor() as cur:
            if not await _exists(cur, user_id):
                return None
            await cur.execute(
                "delete from auth.sessions where user_id = %s::uuid", (user_id,)
            )
            ended = cur.rowcount
        await conn.commit()
    return ended


async def set_blocked(user_id: str, blocked: bool) -> bool:
    """Block (and sign out) or unblock a person. False if no such account."""
    async with _auth_db() as conn:
        async with conn.cursor() as cur:
            if not await _exists(cur, user_id):
                return False
            if blocked:
                await cur.execute(
                    "update auth.users set banned_until = now() + interval '100 years', updated_at = now() where id = %s::uuid",
                    (user_id,),
                )
                await cur.execute(
                    "delete from auth.sessions where user_id = %s::uuid", (user_id,)
                )
            else:
                await cur.execute(
                    "update auth.users set banned_until = null, updated_at = now() where id = %s::uuid",
                    (user_id,),
                )
        await conn.commit()
    return True
