"""The limits a user's plan sets on what they add and run.

``plan_limits`` in config.yaml gives, per access tier, how many skills,
connectors (MCP servers) and subagents of their own a user may add, and how
many subagent runs may be in progress at once. The tier is the plan's
(``membership.access_tier``), which Redis caches; nothing is kept here, so
every worker reads the same answer.

The server's own caps are the fallback and the ceiling: with no account
service, no plan on record (an outage with nothing to stand in), a tier the
block leaves out or no block at all, each limit is that cap, and a plan's
number above one is served as the cap. Runs had no cap before plans, so
without a plan they have none, and a plan's number is taken as it stands.

The caps are enforced where they always were, under each table's per-user
lock; callers pass the ``CountLimit`` read here in place of the constant.
Lowering a number takes nothing away: only an add is refused.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.server.contracts.plan_limits import CountLimit

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlanLimits:
    skills: CountLimit
    connectors: CountLimit
    custom_subagents: CountLimit
    # None: no cap on runs in progress (no plan sets one).
    running_subagents: CountLimit | None


def server_caps() -> PlanLimits:
    """The server's own caps: what applies with no plan, and the ceiling."""
    from src.server.database.mcp_servers import MAX_CATALOG_SERVERS_PER_USER
    from src.server.database.user_skills import MAX_SKILLS_PER_USER
    from src.server.services.subagents.rules import MAX_CUSTOM

    return PlanLimits(
        skills=CountLimit(MAX_SKILLS_PER_USER),
        connectors=CountLimit(MAX_CATALOG_SERVERS_PER_USER),
        custom_subagents=CountLimit(MAX_CUSTOM),
        running_subagents=None,
    )


def plans_limit() -> bool:
    """Whether any plan can set a limit here, answered without a read, so a
    caller can skip the reads a limit needs."""
    from src.config.settings import get_plan_limits
    from src.server.services import platform_client

    return platform_client.platform_gating_active() and bool(get_plan_limits())


async def limits_for(user_id: str | None) -> PlanLimits:
    """The limits that apply to ``user_id`` now."""
    caps = server_caps()
    if not user_id or not plans_limit():
        return caps
    from src.config.settings import get_plan_limits
    from src.server.database.shared_workspaces import is_holder
    from src.server.services.membership import plan_unknown, read_membership

    if is_holder(user_id):
        return caps
    try:
        membership = await read_membership(user_id)
    except Exception:
        logger.warning(
            "[plan_limits] membership unreadable, server caps apply: user_id=%s",
            user_id,
            exc_info=True,
        )
        return caps
    if plan_unknown(membership):
        return caps
    entry = get_plan_limits().get(int(membership.get("access_tier", -1)))
    if entry is None:
        return caps
    plan = membership.get("plan_display_name") or "current"

    def capped(number: int, cap: CountLimit) -> CountLimit:
        return CountLimit(min(number, cap.max), plan)

    return PlanLimits(
        skills=capped(entry.skills, caps.skills),
        connectors=capped(entry.connectors, caps.connectors),
        custom_subagents=capped(entry.custom_subagents, caps.custom_subagents),
        running_subagents=CountLimit(entry.running_subagents, plan),
    )
