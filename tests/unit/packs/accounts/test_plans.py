"""The plan definitions: three plans, free the default, and today's
entitlements granted to all of them."""

from __future__ import annotations

import pytest

from src.packs.accounts import plans as plans_mod
from src.packs.accounts.plans import QUOTA_KINDS, PlanFileError, parse, plans
from src.server.dependencies import usage_limits
from src.server.services import cli_tokens


def test_three_plans_with_their_tiers_and_free_the_default():
    defined = plans()
    assert defined.default == "free"
    assert {p.id: p.access_tier for p in defined.ordered} == {
        "free": 0,
        "retail": 1,
        "enterprise": 2,
    }
    assert [p.display_name for p in defined.ordered] == ["Free", "Retail", "Enterprise"]


def test_a_name_no_longer_defined_reads_as_the_default():
    assert plans().get(None).id == "free"
    assert plans().get("gold").id == "free"
    assert plans().get("retail").id == "retail"


@pytest.mark.parametrize("plan_id", ["free", "retail", "enterprise"])
def test_every_plan_keeps_what_users_have_today(plan_id):
    """No plan narrows a user: every scope a gate or an API route checks is
    granted, and no quota is stated, which every gate admits."""
    plan = plans().get(plan_id)
    gate_scopes = {scope for scope, _ in usage_limits.DISPLAYED_ENTITLEMENTS.values()}
    providers = {
        usage_limits.provider_scope(kind)
        for kind in ("daytona", "docker", "e2b", "local", "ssh")
    }
    assert gate_scopes <= set(plan.scopes)
    assert providers <= set(plan.scopes)
    assert set(cli_tokens.SCOPES) <= set(plan.scopes)
    assert all(plan.quota(kind) is None for kind in QUOTA_KINDS)


def test_a_quota_set_false_is_refused_in_the_gates_shape():
    defined = parse(
        {
            "default": "free",
            "plans": [
                {
                    "id": "free",
                    "display_name": "Free",
                    "access_tier": 0,
                    "quotas": {"always_on": False, "chat": False},
                }
            ],
        }
    )
    free = defined.get("free")
    assert free.quota("always_on") == {
        "allowed": False,
        "limit_type": "always_on",
        "message": "The Free plan does not include this.",
    }
    assert free.quota("chat")["limit_type"] == "credit_limit"
    assert free.quota("workspace") is None


@pytest.mark.parametrize(
    "raw",
    [
        {"default": "free", "plans": []},
        {
            "default": "free",
            "plans": [{"id": "free", "display_name": "F", "access_tier": -1}],
        },
        {
            "default": "free",
            "plans": [
                {
                    "id": "free",
                    "display_name": "F",
                    "access_tier": 0,
                    "quotas": {"chat": 5},
                }
            ],
        },
        {
            "default": "free",
            "plans": [
                {
                    "id": "free",
                    "display_name": "F",
                    "access_tier": 0,
                    "quotas": {"seats": False},
                }
            ],
        },
        {
            "default": "free",
            "plans": [
                {"id": "free", "display_name": "F", "access_tier": 0},
                {"id": "free", "display_name": "G", "access_tier": 1},
            ],
        },
    ],
)
def test_a_file_that_does_not_say_what_a_plan_is_is_refused(raw):
    with pytest.raises(PlanFileError):
        parse(raw)


def test_the_shipped_file_parses():
    plans_mod.plans.cache_clear()
    assert plans_mod.plans().by_id
