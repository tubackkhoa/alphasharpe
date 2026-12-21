"""The accounts pack's chain against real PostgreSQL: ``account_plans`` goes
up with its foreign key to ``users``, holds one plan per user, follows a
deleted user away, and the documented rollback takes it down; 0002's
organizations keep a user in one at most, keep a team's people inside its
organization, and go down to 0001 leaving the plans; 0003 adds the plans'
settings; 0004's invitations keep their team inside their organization, never
count past their uses, go with their organization, and go down to 0003
leaving the organizations and the settings.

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
OTHER = "a0090009-0000-4000-8000-00000000cafe"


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
        assert db.applied(chain) == ("0004",)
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

        with psycopg.connect(uri, autocommit=True) as conn:
            _check_organizations(conn)
            _check_invitations(conn)
        migrate.downgrade(db, chain, "0003", (chain,))
        assert db.applied(chain) == ("0003",)
        with psycopg.connect(uri, autocommit=True) as conn:
            assert (
                conn.execute("SELECT to_regclass('account_invitations')").fetchone()[0]
                is None
            )
            assert conn.execute("SELECT to_regclass('account_orgs')").fetchone()[0]
            assert conn.execute(
                "SELECT to_regclass('account_plan_settings')"
            ).fetchone()[0]
        migrate.downgrade(db, chain, "0002", (chain,))
        assert db.applied(chain) == ("0002",)
        with psycopg.connect(uri, autocommit=True) as conn:
            assert (
                conn.execute("SELECT to_regclass('account_plan_settings')").fetchone()[
                    0
                ]
                is None
            )
            assert conn.execute("SELECT to_regclass('account_orgs')").fetchone()[0]
        migrate.downgrade(db, chain, "0001", (chain,))
        assert db.applied(chain) == ("0001",)
        with psycopg.connect(uri, autocommit=True) as conn:
            assert (
                conn.execute("SELECT to_regclass('account_orgs')").fetchone()[0] is None
            )
            assert conn.execute("SELECT to_regclass('account_plans')").fetchone()[0]

        migrate.downgrade(db, chain, "base", (chain,))
        assert db.applied(chain) == ()
        with psycopg.connect(uri, autocommit=True) as conn:
            assert (
                conn.execute("SELECT to_regclass('account_plans')").fetchone()[0]
                is None
            )
    finally:
        with psycopg.connect(uri, autocommit=True) as conn:
            conn.execute("DELETE FROM users WHERE user_id = ANY(%s)", ([USER, OTHER],))
            if conn.execute("SELECT to_regclass('account_orgs')").fetchone()[0]:
                conn.execute("DELETE FROM account_orgs WHERE org_id LIKE 'org-000%'")
        if before:
            migrate.upgrade(db, (chain,), base=False)


def _check_organizations(conn: psycopg.Connection) -> None:
    for uid in (USER, OTHER):
        conn.execute(
            "INSERT INTO users (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (uid,)
        )
    for org in ("org-0002-a", "org-0002-b"):
        conn.execute(
            "INSERT INTO account_orgs (org_id, name) VALUES (%s, %s)", (org, org)
        )
    conn.execute(
        "INSERT INTO account_org_members (user_id, org_id, role) VALUES (%s, 'org-0002-a', 'admin')",
        (USER,),
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO account_org_members (user_id, org_id, role) VALUES (%s, 'org-0002-b', 'member')",
            (USER,),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO account_org_members (user_id, org_id, role) VALUES (%s, 'org-0002-b', 'owner')",
            (OTHER,),
        )
    conn.execute(
        "INSERT INTO account_teams (team_id, org_id, name) VALUES ('team-0002', 'org-0002-a', 'Semis')"
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO account_teams (team_id, org_id, name) VALUES ('team-0002b', 'org-0002-a', 'semis')"
        )
    # Only a member of the team's organization can be in the team.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute(
            "INSERT INTO account_team_members (team_id, org_id, user_id, role)"
            " VALUES ('team-0002', 'org-0002-a', %s, 'member')",
            (OTHER,),
        )
    conn.execute(
        "INSERT INTO account_team_members (team_id, org_id, user_id, role)"
        " VALUES ('team-0002', 'org-0002-a', %s, 'admin')",
        (USER,),
    )
    # An organization with members is not deleted from under them.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("DELETE FROM account_orgs WHERE org_id = 'org-0002-a'")
    # Leaving the organization leaves its teams.
    conn.execute("DELETE FROM account_org_members WHERE user_id = %s", (USER,))
    left = conn.execute(
        "SELECT count(*) FROM account_team_members WHERE user_id = %s", (USER,)
    ).fetchone()[0]
    assert left == 0
    conn.execute("DELETE FROM account_orgs WHERE org_id LIKE 'org-0002-%'")
    assert conn.execute("SELECT count(*) FROM account_teams").fetchone()[0] == 0
    conn.execute("DELETE FROM users WHERE user_id = %s", (OTHER,))


def _check_invitations(conn: psycopg.Connection) -> None:
    conn.execute("INSERT INTO account_orgs (org_id, name) VALUES ('org-0003-a', 'A')")
    conn.execute("INSERT INTO account_orgs (org_id, name) VALUES ('org-0003-b', 'B')")
    conn.execute(
        "INSERT INTO account_teams (team_id, org_id, name) VALUES ('team-0003', 'org-0003-a', 'Semis')"
    )
    insert = (
        "INSERT INTO account_invitations"
        " (invitation_id, code_hash, org_id, team_id, expires_at, max_uses, use_count)"
        " VALUES (%s, %s, %s, %s, now() + interval '1 day', %s, %s)"
    )
    conn.execute(insert, ("inv-1", "a" * 64, "org-0003-a", "team-0003", 1, 0))
    # A team of another organization is refused.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute(insert, ("inv-2", "b" * 64, "org-0003-b", "team-0003", 1, 0))
    # A code is one invitation's.
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(insert, ("inv-3", "a" * 64, "org-0003-a", None, 1, 0))
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(insert, ("inv-4", "c" * 64, "org-0003-a", None, 1, 2))
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "UPDATE account_invitations SET use_count = 2 WHERE invitation_id = 'inv-1'"
        )
    # Deleting the team takes its invitations; deleting the organization the rest.
    conn.execute(insert, ("inv-5", "d" * 64, "org-0003-a", None, 1, 0))
    conn.execute("DELETE FROM account_teams WHERE team_id = 'team-0003'")
    assert [
        r[0] for r in conn.execute("SELECT invitation_id FROM account_invitations")
    ] == ["inv-5"]
    conn.execute("DELETE FROM account_orgs WHERE org_id LIKE 'org-0003-%'")
    assert conn.execute("SELECT count(*) FROM account_invitations").fetchone()[0] == 0
