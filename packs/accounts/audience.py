"""The audience source ``accounts_plan``: each user holds one role, the id of
their plan (``free``, ``retail``, ``enterprise``), so a built-in whose
audience is ``{roles: [enterprise], role_source: accounts_plan}`` is offered
only to users on the enterprise plan.

Read from ``account_plans`` each time it is asked, never through
``membership``'s cache and never kept: a plan change is refused or admitted
at the relay on the next call, and, since ``store.set_plan`` moves the user's
workspaces' MCP config version, a computer's tools follow on their next turn.
A read that fails is no answer, which withholds the server.
"""

from __future__ import annotations

from src.server.pack_api.relay import AudienceSource

WORD = "accounts_plan"


async def _roles(user_id: str) -> frozenset[str]:
    from src.packs.accounts import store

    return frozenset({(await store.current_plan(user_id)).id})


PLAN = AudienceSource(roles=_roles)
