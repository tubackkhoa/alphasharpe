"""What the accounts pack adds: the account service's routes, the table of
plan assignments, and organizations with their members and teams."""

from __future__ import annotations

from src.packs import HttpPart, Pack, ServerPart


def _http() -> HttpPart:
    from src.packs.accounts.org_routes import router as org_router
    from src.packs.accounts.routes import router

    return HttpPart(routers=(router, org_router))


PACK = Pack(
    name="accounts",
    server=ServerPart(
        http=_http,
        tables=(
            "account_plans",
            "account_orgs",
            "account_org_members",
            "account_teams",
            "account_team_members",
        ),
    ),
)
