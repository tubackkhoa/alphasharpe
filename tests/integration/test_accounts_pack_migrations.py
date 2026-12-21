"""The accounts pack's chain against real PostgreSQL: ``account_plans`` goes
up with its foreign key to ``users``, holds one plan per user, follows a
deleted user away, and the documented rollback takes it down.

Runs against the database ``TEST_DB_*`` names, and leaves the pack's chain as
it found it.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

from src.packs import migrate
from src.packs.migrate import Postgres, pack_chain

pytestmark = pytest.mark.integration

FOLDER = Path(__file__).resolve().parents[2] / "packs" / "accounts"
USER = "a0060006-0000-4000-8000-00000000beef"


def _uri() -> str:
    host = os.getenv("TEST_DB_HOST", "localhost")
    port = os.getenv("TEST_DB_PORT", "5432")
    name = os.getenv("TEST_DB_NAME", "langalpha_test")
    user = os.getenv("TEST_DB_USER", "postgres")
    password = os.getenv("TEST_DB_PASSWORD", "postgres")
    sslmode = os.getenv("TEST_DB_SSLMODE", "prefer")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}?sslmode={sslmode}"


def test_the_accounts_chain_goes_up_and_back_down():
    if not (FOLDER / "pack.py").is_file():
        pytest.skip("the accounts pack is not on disk")
    uri = _uri()
    chain = pack_chain("accounts", FOLDER)
    db = Postgres(uri.replace("postgresql://", "postgresql+psycopg://", 1))
    before = db.applied(chain) if chain else ()
    try:
        migrate.upgrade(db, (chain,))
        assert db.applied(chain) == ("0001",)
        with psycopg.connect(uri, autocommit=True) as conn:
            refs = conn.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conrelid = to_regclass('account_plans') AND contype = 'f'"
            ).fetchall()
            assert {r[0] for r in refs} == {
                "FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE"
            }
            conn.execute("INSERT INTO users (user_id) VALUES (%s)", (USER,))
            conn.execute(
                "INSERT INTO account_plans (user_id, plan, updated_by) VALUES (%s, 'retail', 'test')",
                (USER,),
            )
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute(
                    "INSERT INTO account_plans (user_id, plan) VALUES (%s, 'enterprise')",
                    (USER,),
                )
            with pytest.raises(psycopg.errors.ForeignKeyViolation):
                conn.execute(
                    "INSERT INTO account_plans (user_id, plan) VALUES ('nobody-at-all', 'free')"
                )
            conn.execute("DELETE FROM users WHERE user_id = %s", (USER,))
            left = conn.execute(
                "SELECT count(*) FROM account_plans WHERE user_id = %s", (USER,)
            ).fetchone()[0]
            assert left == 0

        migrate.downgrade(db, chain, "base", (chain,))
        assert db.applied(chain) == ()
        with psycopg.connect(uri, autocommit=True) as conn:
            assert (
                conn.execute("SELECT to_regclass('account_plans')").fetchone()[0]
                is None
            )
    finally:
        with psycopg.connect(uri, autocommit=True) as conn:
            conn.execute("DELETE FROM users WHERE user_id = %s", (USER,))
        if before:
            migrate.upgrade(db, (chain,), base=False)
