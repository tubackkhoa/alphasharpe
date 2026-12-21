"""The plans a user can be on, read from ``plans.json`` beside this file.

Each plan names its ``access_tier`` (what ``membership.access_tier`` returns
to every gate), the name people read, the scopes the scope gates check and the
quotas the count gates ask (``check_quota``). Loaded once per process and the
same on every worker, since it is a file shipped with the code.

Two settings of a plan are the operator's to change on the admin page: the
models it runs and the agent turns a day it allows. The file holds their
defaults; ``account_plan_settings`` holds what the operator set
(``store.plan_in_force`` applies it).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

_FILE = Path(__file__).with_name("plans.json")

#: Every ``check_quota`` the server sends to ``validate`` (``usage_limits``):
#: the credit check of a turn, and the computer counts.
QUOTA_KINDS = (
    "chat",
    "workspace",
    "computer_count",
    "always_on",
    "spec_performance",
    "spec_max",
    "spec_xlarge",
)

#: The refusal type each gate reports when the plan says no, as the gate
#: itself names it when the answer gives none.
_LIMIT_TYPES = {
    "chat": "credit_limit",
    "workspace": "workspace_limit",
    "computer_count": "workspace_limit",
}


@dataclass(frozen=True)
class Plan:
    id: str
    display_name: str
    access_tier: int
    scopes: tuple[str, ...]
    #: ``check_quota`` kind -> False where the plan refuses it. A kind left
    #: out states no quota, which every gate reads as admitted, as it reads a
    #: deployment with no account service. Counts are not supported yet.
    quotas: Mapping[str, bool]
    #: The models the plan runs, in the order a default is picked from; None
    #: for every model the deployment offers.
    models: tuple[str, ...] | None = None
    #: The agent turns a user on the plan may start in a UTC day; None for
    #: no limit.
    daily_queries: int | None = None

    def with_settings(self, models: object, daily_queries: object) -> Plan:
        """The plan with the operator's settings (a row of
        ``account_plan_settings``) over the file's."""
        return replace(
            self,
            models=None if models is None else tuple(models),
            daily_queries=daily_queries,
        )

    def quota(self, kind: str | None) -> dict | None:
        """The ``quota`` block of a validate answer for ``kind``; None when
        the plan states none."""
        if not kind or self.quotas.get(kind, True):
            return None
        return {
            "allowed": False,
            "limit_type": _LIMIT_TYPES.get(kind, kind),
            "message": f"The {self.display_name} plan does not include this.",
        }


@dataclass(frozen=True)
class Plans:
    default: str
    by_id: Mapping[str, Plan]

    def get(self, plan_id: str | None) -> Plan:
        """The plan named, or the default for a name no longer defined."""
        return self.by_id.get(plan_id or "", self.by_id[self.default])

    @property
    def ordered(self) -> tuple[Plan, ...]:
        return tuple(sorted(self.by_id.values(), key=lambda p: p.access_tier))


#: How a plan's models read when it runs every model the deployment offers.
ALL_MODELS = "all"


def valid_model_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(m, str) and m for m in value)


def valid_daily_queries(value: object) -> bool:
    return value is None or (
        isinstance(value, int) and not isinstance(value, bool) and value >= 0
    )


class PlanFileError(ValueError):
    """``plans.json`` does not say what a plan is."""


def parse(raw: object) -> Plans:
    if not isinstance(raw, dict) or not isinstance(raw.get("plans"), list):
        raise PlanFileError("plans.json needs a 'plans' list")
    by_id: dict[str, Plan] = {}
    for item in raw["plans"]:
        if not isinstance(item, dict):
            raise PlanFileError(f"a plan is not an object: {item!r}")
        plan_id = item.get("id")
        name = item.get("display_name")
        tier = item.get("access_tier")
        scopes = item.get("scopes", [])
        quotas = item.get("quotas", {})
        if not isinstance(plan_id, str) or not plan_id or plan_id in by_id:
            raise PlanFileError(f"plan id missing or repeated: {plan_id!r}")
        if not isinstance(name, str) or not name:
            raise PlanFileError(f"plan {plan_id}: display_name")
        if isinstance(tier, bool) or not isinstance(tier, int) or tier < 0:
            raise PlanFileError(f"plan {plan_id}: access_tier must be 0 or more")
        if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
            raise PlanFileError(f"plan {plan_id}: scopes must be strings")
        if not isinstance(quotas, dict):
            raise PlanFileError(f"plan {plan_id}: quotas must be an object")
        models = item.get("models", ALL_MODELS)
        if models != ALL_MODELS and not valid_model_list(models):
            raise PlanFileError(
                f'plan {plan_id}: models must be "all" or a list of names'
            )
        daily = item.get("daily_queries")
        if not valid_daily_queries(daily):
            raise PlanFileError(
                f"plan {plan_id}: daily_queries must be null or 0 or more"
            )
        for kind, value in quotas.items():
            if kind not in QUOTA_KINDS:
                raise PlanFileError(f"plan {plan_id}: unknown quota {kind!r}")
            if not isinstance(value, bool):
                raise PlanFileError(
                    f"plan {plan_id}: quota {kind} must be true or false (counts are not supported)"
                )
        by_id[plan_id] = Plan(
            id=plan_id,
            display_name=name,
            access_tier=tier,
            scopes=tuple(dict.fromkeys(scopes)),
            quotas=MappingProxyType(dict(quotas)),
            models=None if models == ALL_MODELS else tuple(dict.fromkeys(models)),
            daily_queries=daily,
        )
    default = raw.get("default")
    if default not in by_id:
        raise PlanFileError(f"default plan {default!r} is not defined")
    return Plans(default=default, by_id=MappingProxyType(by_id))


@lru_cache(maxsize=1)
def manifest_models() -> frozenset[str]:
    """Every model in the deployment's catalog, by the name a turn names it:
    what a plan's list may hold. Read from the manifest file, as the admin
    page reads it, since a pack does not import the model layer."""
    path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "llms"
        / "manifest"
        / "models.json"
    )
    return frozenset(json.loads(path.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def plans() -> Plans:
    return parse(json.loads(_FILE.read_text(encoding="utf-8")))
