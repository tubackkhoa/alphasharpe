"""What the accounts pack adds: the account service's routes and the table of
plan assignments."""

from __future__ import annotations

from src.packs import HttpPart, Pack, ServerPart


def _http() -> HttpPart:
    from src.packs.accounts.routes import router

    return HttpPart(routers=(router,))


PACK = Pack(name="accounts", server=ServerPart(http=_http, tables=("account_plans",)))
