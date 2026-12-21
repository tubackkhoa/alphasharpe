"""Each place a skill, connector or subagent of the user's own is added holds
it to the user's plan's limit: refused at the number, allowed one below it,
and a user already above a lowered limit keeps what they have and may change
it, refused only on adding."""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.server.contracts.plan_limits import CountLimit
from src.server.database.user_skills import SkillCapReached, _check_skill_caps
from src.server.models.plugin import InstallReport
from src.server.services import plan_limits

USER = "u-1"
FREE = CountLimit(5, "Free")


def _limits(**overrides) -> plan_limits.PlanLimits:
    caps = plan_limits.server_caps()
    return plan_limits.PlanLimits(
        skills=overrides.get("skills", caps.skills),
        connectors=overrides.get("connectors", caps.connectors),
        custom_subagents=overrides.get("custom_subagents", caps.custom_subagents),
        running_subagents=overrides.get("running_subagents"),
    )


class _Cursor:
    """Answers the cap query with what the user holds."""

    def __init__(self, cnt: int, replacing: bool, total_bytes: int = 0):
        self.row = {"cnt": cnt, "total_bytes": total_bytes, "replacing": replacing}

    async def execute(self, sql, params):
        self.sql = sql

    async def fetchone(self):
        return self.row


# --- skills -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_skill_is_refused_at_the_plans_number_naming_it():
    with pytest.raises(SkillCapReached) as refused:
        await _check_skill_caps(_Cursor(5, False), USER, "new", None, 10, FREE)
    assert (
        str(refused.value)
        == "Maximum of 5 skills per user reached (your Free plan's limit)"
    )
    assert refused.value.limit == "count"


@pytest.mark.asyncio
async def test_a_new_skill_one_below_the_plans_number_is_allowed():
    await _check_skill_caps(_Cursor(4, False), USER, "new", None, 10, FREE)


@pytest.mark.asyncio
async def test_above_a_lowered_limit_a_skill_is_still_replaced():
    # Nine held after the plan dropped to five: replacing one adds nothing.
    await _check_skill_caps(_Cursor(8, True), USER, "held", None, 10, FREE)
    with pytest.raises(SkillCapReached):
        await _check_skill_caps(_Cursor(9, False), USER, "new", None, 10, FREE)


@pytest.mark.asyncio
async def test_without_a_plan_the_server_cap_and_its_words_apply():
    from src.server.database.user_skills import MAX_SKILLS_PER_USER

    await _check_skill_caps(
        _Cursor(MAX_SKILLS_PER_USER - 1, False), USER, "new", None, 10
    )
    with pytest.raises(SkillCapReached) as refused:
        await _check_skill_caps(
            _Cursor(MAX_SKILLS_PER_USER, False), USER, "new", None, 10
        )
    assert (
        str(refused.value)
        == f"Maximum of {MAX_SKILLS_PER_USER} skills per user reached"
    )


def test_the_skill_refusal_carries_the_plans_number_and_name():
    from src.server.services.user_skills.store import conflict

    refused = conflict(SkillCapReached("full", limit="count"), FREE)
    assert refused.status_code == 409
    assert refused.detail == {
        "code": "skill_count_cap",
        "message": "full",
        "max": 5,
        "plan": "Free",
    }
    assert "plan" not in conflict(SkillCapReached("full", limit="count")).detail


@pytest.mark.asyncio
async def test_an_upload_is_held_to_the_plans_limit(monkeypatch):
    from src.server.services.user_skills import store

    monkeypatch.setattr(
        plan_limits, "limits_for", AsyncMock(return_value=_limits(skills=FREE))
    )
    monkeypatch.setattr(
        store, "validate_skill_archive", lambda raw, upload: _validated("new")
    )
    monkeypatch.setattr(store, "ensure_free_of_platform", AsyncMock())
    monkeypatch.setattr(store, "upload_seed", AsyncMock(return_value=None))
    monkeypatch.setattr(store.skill_archive_storage, "is_configured", lambda: False)
    monkeypatch.setattr(store, "drop_archive_if_unused", AsyncMock())
    upsert = AsyncMock(
        side_effect=SkillCapReached("Maximum of 5 skills", limit="count")
    )
    monkeypatch.setattr(store, "upsert_user_skill", upsert)

    with pytest.raises(HTTPException) as refused:
        await store.store_skill_archive(USER, b"zip")

    assert upsert.await_args.kwargs["count_limit"] == FREE
    assert refused.value.detail["max"] == 5


def _validated(name: str):
    from src.server.services.user_skills.validate import ValidatedSkill

    return ValidatedSkill(
        name=name,
        description="d",
        license=None,
        frontmatter={"name": name},
        allowed_tools=[],
        skill_md="x",
        canonical_zip=b"PK",
        content_hash=f"h-{name}",
        file_count=1,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("held", "created"), [(4, 1), (5, 0), (7, 0)])
async def test_a_plugin_installs_skills_up_to_the_plans_number(
    monkeypatch, held, created
):
    from src.server.services.plugins import skill_fanout
    from src.server.services.plugins.skills import SkillPlan

    M = "src.server.services.plugins.skill_fanout."
    monkeypatch.setattr(
        plan_limits, "limits_for", AsyncMock(return_value=_limits(skills=FREE))
    )
    upsert = AsyncMock(side_effect=lambda user_id, name, **kw: ({"name": name}, None))
    report = InstallReport()
    with ExitStack() as stack:
        for target, value in {
            "list_user_skills": AsyncMock(return_value=[]),
            "count_user_skills": AsyncMock(return_value=held),
            "get_skill_command_overrides": AsyncMock(return_value={}),
            "ensure_free_of_platform": AsyncMock(),
            "store_skill_archive": AsyncMock(return_value=("key", None, None)),
            "upsert_user_skill": upsert,
            "drop_archive_if_unused": AsyncMock(),
        }.items():
            stack.enter_context(patch(M + target, new=value))
        stack.enter_context(patch(M + "reserved_skill_names", return_value=set()))
        stack.enter_context(
            patch(
                M + "validate_skill_archive",
                side_effect=lambda raw: _validated(raw.decode()),
            )
        )
        await skill_fanout.fan_out_skills(
            USER,
            "p-1",
            [SkillPlan(dir="a", zip_bytes=b"a"), SkillPlan(dir="b", zip_bytes=b"b")],
            report,
        )

    assert report.skills_created == created
    refusals = [d.message for d in report.diagnostics if d.code == "cap_reached"]
    assert len(refusals) == 2 - created
    if held == 7:
        assert refusals[0] == (
            "you have 7 skills, more than the per-account limit of 5 (your Free plan's limit); "
            "delete 3 and update the plugin to install the rest"
        )
    if created:
        assert upsert.await_args.kwargs["count_limit"] == FREE


# --- custom subagents ---------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "message"),
    [
        (1, None),
        (
            2,
            "You already have 2 subagents of your own (your Free plan's limit). Delete one to add another.",
        ),
        (
            4,
            "You have 4 subagents of your own, more than the limit of 2 (your Free plan's limit). "
            "Delete 3 to add another.",
        ),
    ],
)
def test_a_new_subagent_is_held_to_the_plans_number(count, message):
    from src.server.services.subagents.rules import validate_new_name

    errors = validate_new_name(
        "my-analyst", base_names=set(), custom_count=count, limit=CountLimit(2, "Free")
    )

    assert [e.message for e in errors] == ([message] if message else [])


# --- connectors ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("held", "refused"), [(2, False), (3, True), (5, True)])
async def test_a_new_connector_is_held_to_the_plans_number(monkeypatch, held, refused):
    from src.server.services import mcp_catalog

    rows = [{"name": f"s{i}"} for i in range(held)]
    monkeypatch.setattr(
        mcp_catalog, "list_catalog_servers", AsyncMock(return_value=rows)
    )
    limit = CountLimit(3, "Free")

    if refused:
        with pytest.raises(HTTPException) as refusal:
            await mcp_catalog.refuse_unplaceable(
                USER, "new", taken="taken", limit=limit
            )
        assert refusal.value.detail == (
            "Maximum of 3 MCP catalog servers per user reached (your Free plan's limit)"
        )
    else:
        await mcp_catalog.refuse_unplaceable(USER, "new", taken="taken", limit=limit)


@pytest.mark.asyncio
async def test_a_catalog_add_and_its_insert_read_the_plans_limit(monkeypatch):
    from src.server.models.mcp_server import McpServerInput
    from src.server.services import mcp_saves

    limit = CountLimit(3, "Free")
    monkeypatch.setattr(
        plan_limits, "limits_for", AsyncMock(return_value=_limits(connectors=limit))
    )
    refuse = AsyncMock()
    create = AsyncMock(return_value={"name": "srv"})
    monkeypatch.setattr(mcp_saves, "refuse_unplaceable", refuse)
    monkeypatch.setattr(mcp_saves, "refuse_user_connector", AsyncMock())
    monkeypatch.setattr(mcp_saves, "create_catalog_server", create)
    add = mcp_saves.CatalogAdd(
        USER,
        McpServerInput(name="srv", transport="http", url="https://mcp.example.com/mcp"),
    )

    await add.refuse()
    await add._insert()

    assert refuse.await_args.kwargs["limit"] == limit
    assert create.await_args.kwargs["server_limit"] == limit


@pytest.mark.asyncio
async def test_an_import_lands_entries_up_to_the_plans_number(monkeypatch):
    from src.server.services import mcp_import

    monkeypatch.setattr(mcp_import, "get_user_secret_names", AsyncMock(return_value=[]))
    scope = await mcp_import.catalog_import_scope(
        USER,
        existing_names={"a", "b"},
        persist=AsyncMock(),
        exists_message="exists",
        check=None,
        limit=CountLimit(3, "Free"),
    )

    assert scope.cap == 3
    assert (
        scope.cap_message == "Plugins server cap (3) reached (your Free plan's limit)"
    )


def test_a_plugin_install_past_the_plans_room_is_refused_whole():
    from src.server.services.plugins import lifecycle

    with patch.object(lifecycle, "creatable_servers", return_value=["p1", "p2"]):
        with pytest.raises(ValueError) as refused:
            lifecycle._creatable([], {"a": {}, "b": {}}, [], {}, CountLimit(3, "Free"))
        assert str(refused.value) == (
            "this plugin adds 2 servers and your account has room for 1 more "
            "(the limit is 3) (your Free plan's limit)"
        )
        assert lifecycle._creatable([], {"a": {}}, [], {}, CountLimit(3, "Free")) == [
            "p1",
            "p2",
        ]


@pytest.mark.asyncio
async def test_the_insert_refuses_past_the_plans_number(monkeypatch):
    from src.server.database import mcp_servers

    class _Cur:
        async def execute(self, sql, params=None):
            pass

        async def fetchone(self):
            return {"cnt": 3}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def transaction(self):
            return _Tx()

        def cursor(self, row_factory=None):
            return _Cur()

    class _Get:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(mcp_servers, "get_db_connection", lambda conn=None: _Get())
    monkeypatch.setattr(mcp_servers, "lock_user_writes", AsyncMock())

    with pytest.raises(ValueError) as refused:
        await mcp_servers.create_catalog_server(
            USER, "new", server_limit=CountLimit(3, "Free")
        )
    assert str(refused.value) == (
        "Maximum of 3 MCP catalog servers per user reached (your Free plan's limit)"
    )
