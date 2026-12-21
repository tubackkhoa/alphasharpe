"""The audience source ``accounts_plan``: a user's role is their plan's id,
so an audience of ``enterprise`` admits enterprise users and no one else, and
a plan change is read at the next ask, with no cache between."""

from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest

from harness.config.core import MCPServerConfig
from src.packs.accounts import audience, store
from src.server.pack_api.relay import admits

ENTERPRISE = "user-enterprise"
RETAIL = "user-retail"
FREE = "user-free"
UNKNOWN = "user-with-no-row"


@pytest.fixture
def plans_on_record(monkeypatch):
    """``account_plans`` as ``store.plan_of`` reads it."""
    rows = {ENTERPRISE: "enterprise", RETAIL: "retail", FREE: "free"}

    async def plan_of(user_id):
        return rows.get(user_id)

    monkeypatch.setattr(store, "plan_of", plan_of)
    with (
        patch(
            "src.server.services.egress.builtin_parts.audience_sources",
            return_value={audience.WORD: audience.PLAN},
        ),
        # No unknown answer kept between asks.
        patch("src.server.services.mcp_audience._memo", return_value=None),
    ):
        yield rows


def _marquee() -> MCPServerConfig:
    return MCPServerConfig(
        name="gs_marquee",
        command="uv",
        args=["run", "python", "marquee_mcp_server.py"],
        audience={"roles": ["enterprise"], "role_source": audience.WORD},
    )


def _bloomberg() -> MCPServerConfig:
    return MCPServerConfig(
        name="bloomberg",
        transport="http",
        url="https://bridge.example.test/mcp",
        relay=True,
        headers={"Authorization": "Bearer bridge-token"},
        audience={"roles": ["enterprise"], "role_source": audience.WORD},
    )


def test_the_pack_declares_the_source():
    from src.packs.accounts.pack import PACK

    assert dict(PACK.server.audience_sources()) == {"accounts_plan": audience.PLAN}


@pytest.mark.asyncio
async def test_a_users_role_is_their_plan(plans_on_record):
    assert await audience.PLAN.roles(ENTERPRISE) == frozenset({"enterprise"})
    assert await audience.PLAN.roles(RETAIL) == frozenset({"retail"})
    assert await audience.PLAN.roles(FREE) == frozenset({"free"})
    # No row is the default plan.
    assert await audience.PLAN.roles(UNKNOWN) == frozenset({"free"})


@pytest.mark.asyncio
@pytest.mark.parametrize("server", [_marquee, _bloomberg], ids=["stdio", "relayed"])
async def test_enterprise_is_admitted_and_everyone_else_refused(
    plans_on_record, server
):
    assert await admits(server(), ENTERPRISE) is True
    for user_id in (RETAIL, FREE, UNKNOWN):
        assert await admits(server(), user_id) is False


@pytest.mark.asyncio
async def test_a_plan_change_is_read_at_the_next_ask(plans_on_record, monkeypatch):
    # Nothing is cached: not by the source, and not through membership,
    # which it never reads.
    async def no_membership(*_a, **_k):
        raise AssertionError("the source read membership")

    monkeypatch.setattr("src.server.services.membership.access_tier", no_membership)

    assert await admits(_bloomberg(), FREE) is False
    plans_on_record[FREE] = "enterprise"
    assert await admits(_bloomberg(), FREE) is True
    plans_on_record[FREE] = "retail"
    assert await admits(_bloomberg(), FREE) is False


@pytest.mark.asyncio
async def test_a_read_that_fails_withholds(plans_on_record, monkeypatch):
    async def down(user_id):
        raise ConnectionError("postgres is away")

    monkeypatch.setattr(store, "plan_of", down)

    assert await admits(_marquee(), ENTERPRISE) is False


class _Cursor:
    def __init__(self, sql: list[str], found: bool) -> None:
        self.sql = sql
        self.found = found
        self.rowcount = 0

    async def execute(self, query, params=None):
        self.sql.append(" ".join(str(query).split()))

    async def fetchone(self):
        return ("2026-12-21T00:00:00Z",) if self.found else None


class _Conn:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    @asynccontextmanager
    async def transaction(self):
        yield

    @asynccontextmanager
    async def cursor(self):
        yield self._cursor


@pytest.mark.asyncio
@pytest.mark.parametrize("found", [True, False], ids=["a user", "no such user"])
async def test_a_plan_change_moves_the_users_mcp_config_version(monkeypatch, found):
    """In the plan's own transaction, so a computer rebuilds its tools on the
    next turn; a user the app has no row for has no workspaces to move."""
    sql: list[str] = []
    conn = _Conn(_Cursor(sql, found))

    @asynccontextmanager
    async def connection():
        yield conn

    monkeypatch.setattr(store, "get_db_connection", connection)

    await store.set_plan(ENTERPRISE, "free", by="operator")

    assert sql[0].startswith("SELECT pg_advisory_xact_lock")
    assert sql[1].startswith("INSERT INTO account_plans")
    bumps = [s for s in sql if s.startswith("UPDATE workspaces SET mcp_config_version")]
    assert len(bumps) == (1 if found else 0)
