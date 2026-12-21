"""The rows behind the central bank watch: who a user follows, and the items
found for them."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from src.packs.desk.officials import ItemIn
from src.server.pack_api.db import get_db_connection, strip_pg_nul_str

_ITEM = (
    "item_id, workspace_id, thread_id, bank, official_key, kind, title, url, published_at, "
    "summary, found_at"
)


async def follows(user_id: str) -> set[str]:
    """The keys the user follows: officials' and whole banks'."""
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT subject_key FROM desk_official_follows WHERE user_id = %s",
            (user_id,),
        )
        return {row[0] for row in await cur.fetchall()}


async def follow(user_id: str, subject: str, key: str) -> None:
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO desk_official_follows (user_id, subject, subject_key)
            VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
            """,
            (user_id, subject, key),
        )


async def unfollow(user_id: str, key: str) -> bool:
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "DELETE FROM desk_official_follows WHERE user_id = %s AND subject_key = %s",
            (user_id, key),
        )
        return cur.rowcount > 0


async def record_items(
    user_id: str,
    items: list[ItemIn],
    *,
    workspace_id: str | None,
    thread_id: str | None,
) -> list[bool]:
    """Insert each item the user does not have yet; per item, whether it was new."""
    added: list[bool] = []
    async with get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        for item in items:
            await cur.execute(
                """
                INSERT INTO desk_official_items
                    (user_id, workspace_id, thread_id, bank, official_key, kind, title, url,
                     published_at, summary)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, url) DO NOTHING
                RETURNING item_id
                """,
                (
                    user_id,
                    workspace_id or None,
                    thread_id,
                    item.bank,
                    item.official_key,
                    item.kind,
                    strip_pg_nul_str(item.title.strip()),
                    item.url,
                    item.published_at,
                    strip_pg_nul_str(item.summary.strip()) if item.summary else None,
                ),
            )
            added.append(await cur.fetchone() is not None)
    return added


async def recent_urls(
    user_id: str, keys: list[str], *, per_key: int = 15
) -> dict[str, list[str]]:
    """The newest addresses already recorded for each official or bank key,
    so a run can skip them before it reads them."""
    if not keys:
        return {}
    async with get_db_connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            SELECT who, url FROM (
                SELECT coalesce(official_key, bank) AS who, url,
                       row_number() OVER (
                           PARTITION BY coalesce(official_key, bank) ORDER BY published_at DESC
                       ) AS n
                FROM desk_official_items
                WHERE user_id = %s AND coalesce(official_key, bank) = ANY(%s)
            ) ranked WHERE n <= %s ORDER BY who, n
            """,
            (user_id, keys, per_key),
        )
        found: dict[str, list[str]] = {}
        for who, url in await cur.fetchall():
            found.setdefault(who, []).append(url)
        return found


async def list_items(
    user_id: str,
    *,
    bank: str | None = None,
    official: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    if bank:
        clauses.append("bank = %s")
        params.append(bank)
    if official:
        clauses.append("official_key = %s")
        params.append(official)
    params.append(limit)
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT {_ITEM} FROM desk_official_items
            WHERE {" AND ".join(clauses)}
            ORDER BY published_at DESC, found_at DESC LIMIT %s
            """,
            params,
        )
        return await cur.fetchall()
