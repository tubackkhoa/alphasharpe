"""Put users on plans from the command line, for switching plans on.

Run from the repository root by its path, with the ``APP_ENV`` whose config
lists the pack (a plain process loads no pack roots, so the script loads them
before it imports the pack as ``src.packs.accounts``)::

    APP_ENV=production uv run python packs/accounts/assign.py --dry-run \\
        --existing retail --set enterprise --user owner@example.com

- ``--existing PLAN`` puts every user the app knows who has no plan on record
  on ``PLAN``; new users keep starting on the default.
- ``--set PLAN --user WHO`` puts the named users on ``PLAN``, whatever they are
  on; ``WHO`` is an email (the app's ``users.email``, matched without case) or
  a user id, and ``--user`` repeats. Applied after ``--existing``.
- ``--dry-run`` prints what would change and writes nothing.

Every row written says ``updated_by='rollout'``, each user in a transaction of
its own that moves their workspaces' MCP config version, as the plan route
does (a built-in may be offered by plan); a run stopped halfway is finished by
running it again. Afterwards each changed user's
cached plan is dropped on the running server (``notify``, as the plan route
does), so it shows on their next request; a server that does not answer
shows it within five minutes, or at its next start (``--no-notify`` skips it).
The database is the one the ``DB_*`` variables and ``.env`` name, as
``python -m src.packs.migrate`` reads it.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import psycopg

BY = "rollout"

_WITHOUT_PLAN = """
    SELECT u.user_id FROM users u
    WHERE NOT EXISTS (SELECT 1 FROM account_plans p WHERE p.user_id = u.user_id)
"""

_FIND = """
    SELECT user_id, email FROM users
    WHERE user_id = %(who)s OR lower(email) = lower(%(who)s)
"""

_PUT = """
    INSERT INTO account_plans (user_id, plan, updated_by, updated_at)
    VALUES (%s, %s, %s, now())
    ON CONFLICT (user_id) DO UPDATE
        SET plan = EXCLUDED.plan, updated_by = EXCLUDED.updated_by,
            updated_at = EXCLUDED.updated_at
"""


def _args(argv: list[str] | None) -> argparse.Namespace:
    from src.packs.accounts.plans import plans

    parser = argparse.ArgumentParser(prog="packs/accounts/assign.py")
    ids = sorted(plans().by_id)
    parser.add_argument(
        "--existing", choices=ids, help="plan for every user with none on record"
    )
    parser.add_argument(
        "--set", dest="set_plan", choices=ids, help="plan for the --user users"
    )
    parser.add_argument(
        "--user", action="append", default=[], help="email or user id; repeats"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print the counts, write nothing"
    )
    parser.add_argument(
        "--no-notify", action="store_true", help="do not tell the server"
    )
    parser.add_argument(
        "--server", help="the server's own address (default: SERVER_LOOPBACK_URL)"
    )
    args = parser.parse_args(argv)
    if not args.existing and not args.set_plan:
        parser.error("give --existing, --set or both")
    if bool(args.set_plan) != bool(args.user):
        parser.error("--set and --user go together")
    return args


def _dsn() -> str:
    from src.server.pack_api.migrations import database_url

    return database_url().replace("postgresql+psycopg://", "postgresql://", 1)


def plan_changes(
    conn: psycopg.Connection, args: argparse.Namespace
) -> list[tuple[str, str]]:
    """``(user_id, plan)`` for every row the run writes, one per user, a named
    user on its ``--set`` plan; exits naming a ``--user`` that matches no user
    or more than one."""
    changes: dict[str, str] = {}
    if args.existing:
        changes.update((uid, args.existing) for (uid,) in conn.execute(_WITHOUT_PLAN))
    for who in args.user:
        found = conn.execute(_FIND, {"who": who}).fetchall()
        if len(found) != 1:
            sys.exit(
                f"assign: {who!r} matches {len(found)} users of the app; nothing written"
            )
        changes[found[0][0]] = args.set_plan
    return list(changes.items())


async def write(dsn: str, changes: list[tuple[str, str]]) -> None:
    """Each user's row, as ``store.set_plan`` writes it: under the per-user
    write lock, with their workspaces' MCP config version moved."""
    from src.server.pack_api.db import lock_user_writes
    from src.server.pack_api.mcp_catalog import bump_user_versions

    async with await psycopg.AsyncConnection.connect(dsn) as conn:
        for user_id, plan_id in changes:
            async with conn.transaction(), conn.cursor() as cur:
                await lock_user_writes(cur, user_id)
                await cur.execute(_PUT, (user_id, plan_id, BY))
                await bump_user_versions(cur, user_id)


async def _announce(user_ids: list[str]) -> int:
    from src.packs.accounts import notify

    gate = asyncio.Semaphore(8)

    async def one(user_id: str) -> bool:
        async with gate:
            return await notify.membership_changed(user_id)

    return sum(await asyncio.gather(*(one(u) for u in user_ids)))


def main(argv: list[str] | None = None) -> None:
    args = _args(argv)
    if args.server:
        os.environ["SERVER_LOOPBACK_URL"] = args.server
    dsn = _dsn()
    with psycopg.connect(dsn) as conn:
        changes = plan_changes(conn, args)
        by_plan: dict[str, int] = {}
        for _, plan_id in changes:
            by_plan[plan_id] = by_plan.get(plan_id, 0) + 1
        summary = (
            ", ".join(f"{n} on {p}" for p, n in sorted(by_plan.items())) or "nothing"
        )
        if args.dry_run:
            print(f"assign: would put {summary}; nothing written (--dry-run)")
            return
    asyncio.run(write(dsn, changes))
    print(f"assign: put {summary} (updated_by={BY})")
    if changes and not args.no_notify:
        from src.packs.accounts import notify

        users = [uid for uid, _ in changes]
        told = asyncio.run(_announce(users))
        print(
            f"assign: told the server about {told} of {len(users)} users at {notify.server_url()}"
        )


def _load_packs() -> None:
    """The repository on the path in place of this folder, and the pack roots
    loaded, so the pack imports as the server imports it."""
    sys.path[0] = str(Path(__file__).resolve().parents[2])
    from src.packs import available_packs

    if "accounts" not in available_packs():
        sys.exit(
            "assign: the accounts pack is not on disk; set APP_ENV to the config that lists its root"
        )


if __name__ == "__main__":
    _load_packs()
    main()
