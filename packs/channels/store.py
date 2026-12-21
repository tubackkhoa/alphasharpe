"""The gateway's rows. Every write that another worker may race is one
guarded statement or a transaction holding the row, so no process keeps
anything here in memory."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from psycopg.rows import dict_row, tuple_row

from src.server.pack_api.db import encoded_jsonb, get_db_connection

# -- linked identities ---------------------------------------------------------

_IDENTITY = "app, bot_id, external_user_id, user_id, chat_id, display_name, username, conversations, linked_at"


async def identity(
    app: str, bot_id: str, external_user_id: str
) -> dict[str, Any] | None:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_IDENTITY} FROM channel_identities "
            "WHERE app = %s AND bot_id = %s AND external_user_id = %s",
            (app, bot_id, external_user_id),
        )
        return await cur.fetchone()


async def identity_of(user_id: str, app: str) -> dict[str, Any] | None:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_IDENTITY} FROM channel_identities WHERE user_id = %s AND app = %s",
            (user_id, app),
        )
        return await cur.fetchone()


async def identities_of(user_id: str) -> list[dict[str, Any]]:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_IDENTITY} FROM channel_identities WHERE user_id = %s ORDER BY app",
            (user_id,),
        )
        return await cur.fetchall()


async def link(
    user_id: str,
    app: str,
    bot_id: str,
    external_user_id: str,
    chat_id: str,
    *,
    username: str | None,
    display_name: str | None,
) -> None:
    """Bind the account, through ``bot_id``, to ``user_id``: the user's
    earlier link on the app, and this account's earlier user, let go."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "DELETE FROM channel_identities WHERE user_id = %s AND app = %s "
            "AND (bot_id <> %s OR external_user_id <> %s)",
            (user_id, app, bot_id, external_user_id),
        )
        await cur.execute(
            """
            INSERT INTO channel_identities
                (app, bot_id, external_user_id, user_id, chat_id, username, display_name,
                 last_inbound_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (app, bot_id, external_user_id) DO UPDATE SET
                user_id = EXCLUDED.user_id,
                chat_id = EXCLUDED.chat_id,
                username = EXCLUDED.username,
                display_name = EXCLUDED.display_name,
                last_inbound_at = now(),
                conversations = CASE
                    WHEN channel_identities.user_id = EXCLUDED.user_id
                    THEN channel_identities.conversations ELSE '{}'::jsonb END,
                linked_at = now()
            """,
            (app, bot_id, external_user_id, user_id, chat_id, username, display_name),
        )


async def unlink(user_id: str, app: str) -> bool:
    """Forget the user's account on ``app`` and anything held for it."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "DELETE FROM channel_identities WHERE user_id = %s AND app = %s",
            (user_id, app),
        )
        unlinked = cur.rowcount > 0
        await cur.execute(
            "DELETE FROM channel_held WHERE user_id = %s AND app = %s", (user_id, app)
        )
        return unlinked


async def update_conversations(
    app: str,
    bot_id: str,
    external_user_id: str,
    change: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any] | None:
    """Apply ``change`` to the account's conversations under its row lock;
    answers what it stored, or None when the account is not linked."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=dict_row) as cur,
    ):
        await cur.execute(
            "SELECT conversations FROM channel_identities "
            "WHERE app = %s AND bot_id = %s AND external_user_id = %s FOR UPDATE",
            (app, bot_id, external_user_id),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        stored = change(dict(row["conversations"] or {}))
        await cur.execute(
            "UPDATE channel_identities SET conversations = %s "
            "WHERE app = %s AND bot_id = %s AND external_user_id = %s",
            (encoded_jsonb(stored), app, bot_id, external_user_id),
        )
        return stored


# -- link codes ------------------------------------------------------------------


async def create_code(
    user_id: str, app: str, bot_id: str, code_hash: str, ttl_seconds: int
) -> Any:
    """Store a code's hash, retiring the user's earlier unused ones for the
    app; answers when it expires."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "DELETE FROM channel_link_codes WHERE user_id = %s AND app = %s AND used_at IS NULL",
            (user_id, app),
        )
        await cur.execute(
            """
            INSERT INTO channel_link_codes (code_hash, user_id, app, bot_id, expires_at)
            VALUES (%s, %s, %s, %s, now() + make_interval(secs => %s))
            RETURNING expires_at
            """,
            (code_hash, user_id, app, bot_id, ttl_seconds),
        )
        return (await cur.fetchone())[0]


async def claim_code(app: str, bot_id: str, code_hash: str) -> str | None:
    """The user a live, unused code made for this bot names, marking it
    used; None otherwise."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            UPDATE channel_link_codes SET used_at = now()
            WHERE code_hash = %s AND app = %s AND bot_id = %s
              AND used_at IS NULL AND expires_at > now()
            RETURNING user_id
            """,
            (code_hash, app, bot_id),
        )
        row = await cur.fetchone()
        return row[0] if row else None


# -- settings --------------------------------------------------------------------


async def read_settings(user_id: str) -> tuple[int, dict[str, Any]]:
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "SELECT version, settings FROM channel_settings WHERE user_id = %s",
            (user_id,),
        )
        row = await cur.fetchone()
        return (int(row[0]), dict(row[1] or {})) if row else (0, {})


async def save_settings(
    user_id: str, expected: int, settings: dict[str, Any]
) -> int | None:
    """Store ``settings`` over version ``expected``; answers the new version,
    or None when another save landed since."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            INSERT INTO channel_settings (user_id, version, settings)
            VALUES (%(user)s, %(next)s, %(settings)s)
            ON CONFLICT (user_id) DO UPDATE SET
                version = EXCLUDED.version, settings = EXCLUDED.settings, updated_at = now()
            WHERE channel_settings.version = %(expected)s
            RETURNING version
            """,
            {
                "user": user_id,
                "next": expected + 1,
                "settings": encoded_jsonb(settings),
                "expected": expected,
            },
        )
        row = await cur.fetchone()
        return int(row[0]) if row else None


async def change_settings(
    user_id: str, change: Callable[[dict[str, Any]], dict[str, Any]]
) -> tuple[int, dict[str, Any]]:
    """Apply ``change`` under the settings' row lock: for the gateway's own
    edits (a chat's ``/workspace``, an automation's default chat)."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "INSERT INTO channel_settings (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING",
            (user_id,),
        )
        await cur.execute(
            "SELECT version, settings FROM channel_settings WHERE user_id = %s FOR UPDATE",
            (user_id,),
        )
        version, settings = await cur.fetchone()
        stored = change(dict(settings or {}))
        await cur.execute(
            "UPDATE channel_settings SET version = version + 1, settings = %s, updated_at = now() "
            "WHERE user_id = %s RETURNING version",
            (encoded_jsonb(stored), user_id),
        )
        return int((await cur.fetchone())[0]), stored


# -- inbound updates -------------------------------------------------------------


async def record_update(
    app: str, bot_id: str, update_id: str, payload: dict[str, Any]
) -> bool:
    """Record an update once; False for one already recorded."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            INSERT INTO channel_updates (app, bot_id, update_id, payload) VALUES (%s, %s, %s, %s)
            ON CONFLICT (app, bot_id, update_id) DO NOTHING
            """,
            (app, bot_id, update_id, encoded_jsonb(payload)),
        )
        return cur.rowcount > 0


async def claim_update(
    app: str, bot_id: str, update_id: str, lease_seconds: int
) -> dict[str, Any] | None:
    """Take an update to handle: one not yet taken, or one whose holder's
    lease ran out. None when another worker holds it or it is done."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            UPDATE channel_updates SET
                status = 'running',
                lease_until = now() + make_interval(secs => %s),
                attempts = attempts + 1
            WHERE app = %s AND bot_id = %s AND update_id = %s
              AND (status = 'received' OR (status = 'running' AND lease_until < now()))
            RETURNING app, bot_id, update_id, payload, attempts
            """,
            (lease_seconds, app, bot_id, update_id),
        )
        return await cur.fetchone()


async def renew_update(
    app: str, bot_id: str, update_id: str, lease_seconds: int
) -> None:
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            UPDATE channel_updates SET lease_until = now() + make_interval(secs => %s)
            WHERE app = %s AND bot_id = %s AND update_id = %s AND status = 'running'
            """,
            (lease_seconds, app, bot_id, update_id),
        )


async def finish_update(app: str, bot_id: str, update_id: str) -> None:
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "UPDATE channel_updates SET status = 'done', done_at = now(), lease_until = NULL "
            "WHERE app = %s AND bot_id = %s AND update_id = %s",
            (app, bot_id, update_id),
        )


async def stranded_updates(
    max_attempts: int, limit: int = 20
) -> list[tuple[str, str, str]]:
    """Updates no worker is handling: never taken a while after they came,
    or held by a lease that ran out."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            SELECT app, bot_id, update_id FROM channel_updates
            WHERE status <> 'done' AND attempts < %s
              AND ((status = 'received' AND received_at < now() - interval '30 seconds')
                   OR (status = 'running' AND lease_until < now()))
            ORDER BY received_at LIMIT %s
            """,
            (max_attempts, limit),
        )
        return [(row[0], row[1], row[2]) for row in await cur.fetchall()]


async def prune() -> None:
    """Drop what no one reads again: handled updates after a week, sends
    and held messages after a month, link codes a day past their end."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "DELETE FROM channel_updates WHERE received_at < now() - interval '7 days' "
            "AND (status = 'done' OR attempts >= 5)"
        )
        await cur.execute(
            "DELETE FROM channel_sends WHERE created_at < now() - interval '30 days'"
        )
        await cur.execute(
            "DELETE FROM channel_link_codes WHERE expires_at < now() - interval '1 day'"
        )
        await cur.execute(
            "DELETE FROM channel_held WHERE created_at < now() - interval '30 days'"
        )


# -- sends -----------------------------------------------------------------------


async def begin_send(
    user_id: str, send_key: str, fields: dict[str, Any]
) -> dict[str, Any] | None:
    """Claim a send under its key; answers the earlier attempt's row when
    there was one, else None."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            INSERT INTO channel_sends
                (user_id, send_key, run_id, thread_id, automation_execution_id, app, address, chat_id)
            VALUES (%(user)s, %(key)s, %(run_id)s, %(thread_id)s, %(execution)s, %(app)s,
                    %(address)s, %(chat_id)s)
            ON CONFLICT (user_id, send_key) DO NOTHING
            """,
            {"user": user_id, "key": send_key, **fields},
        )
        if cur.rowcount > 0:
            return None
        await cur.execute(
            "SELECT status, result, created_at FROM channel_sends WHERE user_id = %s AND send_key = %s",
            (user_id, send_key),
        )
        return await cur.fetchone()


async def finish_send(
    user_id: str, send_key: str, has_text: bool, result: dict[str, Any]
) -> None:
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            UPDATE channel_sends SET status = 'done', has_text = %s, result = %s
            WHERE user_id = %s AND send_key = %s
            """,
            (has_text, encoded_jsonb(result), user_id, send_key),
        )


async def drop_send(user_id: str, send_key: str) -> None:
    """Forget a claim that sent nothing, so a retry of the call sends."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "DELETE FROM channel_sends WHERE user_id = %s AND send_key = %s AND status = 'sending'",
            (user_id, send_key),
        )


async def run_wrote_to(run_id: str, app: str, chat_id: str) -> bool:
    """Whether a turn's agent sent text to this chat."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            SELECT 1 FROM channel_sends
            WHERE run_id = %s AND app = %s AND chat_id = %s AND has_text LIMIT 1
            """,
            (run_id, app, chat_id),
        )
        return await cur.fetchone() is not None


async def execution_wrote_to(execution_id: str) -> set[str]:
    """The addresses an automation run's agent sent text to."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "SELECT DISTINCT address FROM channel_sends "
            "WHERE automation_execution_id = %s AND has_text",
            (execution_id,),
        )
        return {row[0] for row in await cur.fetchall() if row[0]}


# -- the reply window ------------------------------------------------------------


async def hold(
    user_id: str,
    app: str,
    window_seconds: float,
    text: str,
    files: list[dict[str, Any]],
) -> tuple[int, bool] | None:
    """Hold what would go to the user's chat on ``app`` when they last wrote
    longer than ``window_seconds`` ago. None while the window is open, the
    caller then sending; else the held row and whether it is the one to send
    the notice, which it is unless an earlier one's notice is out.

    The account's row is held while this decides, and the user's next
    message (``reopen``) waits on it, so a row held here is taken by that
    message or the window is seen open."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            """
            SELECT COALESCE(last_inbound_at > now() - make_interval(secs => %s), false)
            FROM channel_identities WHERE user_id = %s AND app = %s FOR UPDATE
            """,
            (window_seconds, user_id, app),
        )
        row = await cur.fetchone()
        if row is None or row[0]:
            return None
        await cur.execute(
            "SELECT NOT EXISTS (SELECT 1 FROM channel_held "
            "WHERE user_id = %s AND app = %s AND noticed)",
            (user_id, app),
        )
        notice = bool((await cur.fetchone())[0])
        await cur.execute(
            """
            INSERT INTO channel_held (user_id, app, text, files, noticed)
            VALUES (%s, %s, %s, %s, %s) RETURNING id
            """,
            (user_id, app, text, encoded_jsonb(files), notice),
        )
        return int((await cur.fetchone())[0]), notice


async def unnotice(held_id: int) -> None:
    """A held row whose notice did not go, so the next one tries again."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            "UPDATE channel_held SET noticed = false WHERE id = %s", (held_id,)
        )


async def reopen(app: str, bot_id: str, external_user_id: str) -> list[dict[str, Any]]:
    """Note that the account just wrote, which opens its window, and take
    what was held for it, oldest first."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=dict_row) as cur,
    ):
        await cur.execute(
            """
            UPDATE channel_identities SET last_inbound_at = now()
            WHERE app = %s AND bot_id = %s AND external_user_id = %s
            RETURNING user_id
            """,
            (app, bot_id, external_user_id),
        )
        row = await cur.fetchone()
        if row is None:
            return []
        await cur.execute(
            "DELETE FROM channel_held WHERE user_id = %s AND app = %s "
            "RETURNING id, text, files",
            (row["user_id"], app),
        )
        return sorted(await cur.fetchall(), key=lambda r: r["id"])


async def hold_again(user_id: str, app: str, rows: list[dict[str, Any]]) -> None:
    """Put back held rows that could not be sent, for the next message."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        for row in rows:
            await cur.execute(
                """
                INSERT INTO channel_held (user_id, app, text, files, noticed)
                VALUES (%s, %s, %s, %s, true)
                """,
                (user_id, app, row["text"], encoded_jsonb(row["files"])),
            )


# -- automation runs -------------------------------------------------------------

_RUN = "execution_id, user_id, automation_name, thread_id, targets, finish, finishing_until"


async def automation_run(execution_id: str) -> dict[str, Any] | None:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_RUN} FROM channel_automation_runs WHERE execution_id = %s",
            (execution_id,),
        )
        return await cur.fetchone()


async def start_automation_run(
    execution_id: str,
    user_id: str,
    automation_name: str,
    thread_id: str | None,
    targets: list[dict[str, Any]],
) -> dict[str, Any]:
    """File a run's targets once; a second start answers the first's row."""
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            INSERT INTO channel_automation_runs
                (execution_id, user_id, automation_name, thread_id, targets)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (execution_id) DO NOTHING
            """,
            (execution_id, user_id, automation_name, thread_id, encoded_jsonb(targets)),
        )
        await cur.execute(
            f"SELECT {_RUN} FROM channel_automation_runs WHERE execution_id = %s",
            (execution_id,),
        )
        return await cur.fetchone()


async def claim_finish(execution_id: str, hold_seconds: int) -> bool:
    """Take the run's finish: False while another holds it or once it ended."""
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            UPDATE channel_automation_runs
            SET finishing_until = now() + make_interval(secs => %s)
            WHERE execution_id = %s AND finish IS NULL
              AND (finishing_until IS NULL OR finishing_until < now())
            """,
            (hold_seconds, execution_id),
        )
        return cur.rowcount > 0


async def save_finish(
    execution_id: str, record: list[dict[str, Any]], thread_id: str | None
) -> None:
    async with get_db_connection() as conn, conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(
            """
            UPDATE channel_automation_runs
            SET finish = %s, finishing_until = NULL, thread_id = COALESCE(%s, thread_id)
            WHERE execution_id = %s
            """,
            (encoded_jsonb(record), thread_id, execution_id),
        )


# -- users' own bots ---------------------------------------------------------------

_BOT = "app, bot_id, user_id, username, registered_at"


async def bot(app: str, bot_id: str) -> dict[str, Any] | None:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_BOT} FROM channel_bots WHERE app = %s AND bot_id = %s",
            (app, bot_id),
        )
        return await cur.fetchone()


async def bot_of(user_id: str, app: str) -> dict[str, Any] | None:
    async with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"SELECT {_BOT} FROM channel_bots WHERE user_id = %s AND app = %s",
            (user_id, app),
        )
        return await cur.fetchone()


async def register_bot(user_id: str, app: str, bot_id: str, username: str) -> bool:
    """File the user's own bot, replacing their earlier one; False when the
    bot is another user's."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "SELECT user_id FROM channel_bots WHERE app = %s AND bot_id = %s FOR UPDATE",
            (app, bot_id),
        )
        owner = await cur.fetchone()
        if owner is not None and owner[0] != user_id:
            return False
        await cur.execute(
            "DELETE FROM channel_bots WHERE user_id = %s AND app = %s AND bot_id <> %s",
            (user_id, app, bot_id),
        )
        await cur.execute(
            """
            INSERT INTO channel_bots (app, bot_id, user_id, username) VALUES (%s, %s, %s, %s)
            ON CONFLICT (app, bot_id) DO UPDATE SET username = EXCLUDED.username
            """,
            (app, bot_id, user_id, username),
        )
        # A link through another of the user's bots no longer answers.
        await cur.execute(
            "DELETE FROM channel_identities WHERE user_id = %s AND app = %s AND bot_id NOT IN (%s, '')",
            (user_id, app, bot_id),
        )
        return True


async def remove_bot(user_id: str, app: str) -> None:
    """Forget the user's own bot and the link through it."""
    async with (
        get_db_connection() as conn,
        conn.transaction(),
        conn.cursor(row_factory=tuple_row) as cur,
    ):
        await cur.execute(
            "DELETE FROM channel_identities WHERE user_id = %s AND app = %s AND bot_id <> ''",
            (user_id, app),
        )
        await cur.execute(
            "DELETE FROM channel_bots WHERE user_id = %s AND app = %s", (user_id, app)
        )
