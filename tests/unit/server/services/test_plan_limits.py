"""The limits a user's plan sets: by tier from ``plan_limits``, the server's
own caps without a plan, and those caps as the ceiling."""

from unittest.mock import AsyncMock

import pytest

from src.config.models import PlanLimitsConfig
from src.server.database.mcp_servers import MAX_CATALOG_SERVERS_PER_USER
from src.server.database.user_skills import MAX_SKILLS_PER_USER
from src.server.services import plan_limits
from src.server.services.subagents.rules import MAX_CUSTOM

USER = "u-1"
TIERS = {
    0: PlanLimitsConfig(
        skills=5, connectors=3, custom_subagents=2, running_subagents=1
    ),
    1: PlanLimitsConfig(
        skills=30, connectors=15, custom_subagents=10, running_subagents=3
    ),
    2: PlanLimitsConfig(
        skills=200, connectors=100, custom_subagents=20, running_subagents=8
    ),
}


@pytest.fixture
def plans(monkeypatch):
    """Plans on, with the tiers above; ``plans(membership)`` sets the answer."""
    monkeypatch.setattr(
        "src.server.services.platform_client.platform_gating_active", lambda: True
    )
    monkeypatch.setattr("src.config.settings.get_plan_limits", lambda: TIERS)
    read = AsyncMock()
    monkeypatch.setattr("src.server.services.membership.read_membership", read)

    def answer(membership):
        read.return_value = membership
        return read

    return answer


def _numbers(limits):
    running = limits.running_subagents
    return (
        limits.skills.max,
        limits.connectors.max,
        limits.custom_subagents.max,
        running.max if running else None,
    )


SERVER_CAPS = (MAX_SKILLS_PER_USER, MAX_CATALOG_SERVERS_PER_USER, MAX_CUSTOM, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tier", "name", "numbers"),
    [
        (0, "Free", (5, 3, 2, 1)),
        (1, "Retail", (30, 15, 10, 3)),
        (2, "Enterprise", (200, 100, 20, 8)),
    ],
)
async def test_each_tier_gets_its_own_numbers_named_by_its_plan(
    plans, tier, name, numbers
):
    plans({"access_tier": tier, "plan_display_name": name})

    limits = await plan_limits.limits_for(USER)

    assert _numbers(limits) == numbers
    assert {
        limits.skills.plan,
        limits.connectors.plan,
        limits.custom_subagents.plan,
        limits.running_subagents.plan,
    } == {name}


@pytest.mark.asyncio
async def test_without_an_account_service_every_limit_is_the_servers_own(
    plans, monkeypatch
):
    read = plans({"access_tier": 0, "plan_display_name": "Free"})
    monkeypatch.setattr(
        "src.server.services.platform_client.platform_gating_active", lambda: False
    )

    limits = await plan_limits.limits_for(USER)

    assert _numbers(limits) == SERVER_CAPS
    assert limits.skills.plan is None
    read.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "membership",
    [
        None,  # an outage with nothing to stand in
        {"suspended_hint": True},  # the hint alone: no plan on record
        {"access_tier": 7, "plan_display_name": "Gold"},  # a tier the block leaves out
        {"access_tier": -1, "plan_display_name": None},  # no access
    ],
)
async def test_no_plan_on_record_or_a_tier_left_out_keeps_the_servers_caps(
    plans, membership
):
    plans(membership)

    assert _numbers(await plan_limits.limits_for(USER)) == SERVER_CAPS


@pytest.mark.asyncio
async def test_a_failed_read_keeps_the_servers_caps(plans):
    plans(None).side_effect = RuntimeError("redis away")

    assert _numbers(await plan_limits.limits_for(USER)) == SERVER_CAPS


@pytest.mark.asyncio
async def test_without_a_plan_limits_block_nothing_is_read(plans, monkeypatch):
    read = plans({"access_tier": 0, "plan_display_name": "Free"})
    monkeypatch.setattr("src.config.settings.get_plan_limits", lambda: {})

    assert _numbers(await plan_limits.limits_for(USER)) == SERVER_CAPS
    assert plan_limits.plans_limit() is False
    read.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_plan_goes_above_the_servers_caps(plans, monkeypatch):
    big = PlanLimitsConfig(
        skills=10_000, connectors=10_000, custom_subagents=10_000, running_subagents=50
    )
    monkeypatch.setattr("src.config.settings.get_plan_limits", lambda: {3: big})
    plans({"access_tier": 3, "plan_display_name": "Unlimited"})

    limits = await plan_limits.limits_for(USER)

    # Runs had no cap before plans, so the plan's number stands.
    assert _numbers(limits) == (
        MAX_SKILLS_PER_USER,
        MAX_CATALOG_SERVERS_PER_USER,
        MAX_CUSTOM,
        50,
    )
    assert limits.skills.plan == "Unlimited"


@pytest.mark.asyncio
async def test_a_plan_without_a_name_is_named_as_the_users_current_one(plans):
    plans({"access_tier": 0, "plan_display_name": None})

    limits = await plan_limits.limits_for(USER)

    assert limits.skills.says("Maximum of 5 skills per user reached") == (
        "Maximum of 5 skills per user reached (your current plan's limit)"
    )


@pytest.mark.asyncio
async def test_no_user_or_a_shared_workspaces_holder_reads_no_plan(plans, monkeypatch):
    read = plans({"access_tier": 0, "plan_display_name": "Free"})
    monkeypatch.setattr(
        "src.server.database.shared_workspaces.is_holder", lambda user_id: True
    )

    assert _numbers(await plan_limits.limits_for(None)) == SERVER_CAPS
    assert _numbers(await plan_limits.limits_for(USER)) == SERVER_CAPS
    read.assert_not_awaited()


def test_the_config_refuses_a_plan_with_no_runs_or_an_unknown_key():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PlanLimitsConfig(
            skills=1, connectors=1, custom_subagents=1, running_subagents=0
        )
    with pytest.raises(ValidationError):
        PlanLimitsConfig(
            skills=1, connectors=1, custom_subagents=1, running_subagents=1, plugins=2
        )


def test_the_committed_config_has_a_number_for_each_plan_tier():
    from src.config.core import get_infrastructure_config

    configured = get_infrastructure_config().plan_limits
    assert set(configured) >= {0, 1, 2}
