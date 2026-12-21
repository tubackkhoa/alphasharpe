"""What the accounts pack adds: the account service's routes, the table of
plan assignments, and the audience source that offers a built-in by plan."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from src.packs import HttpPart, Pack, ServerPart

if TYPE_CHECKING:
    from src.server.pack_api.relay import AudienceSource


def _http() -> HttpPart:
    from src.packs.accounts.routes import router

    return HttpPart(routers=(router,))


def _audience_sources() -> Mapping[str, AudienceSource]:
    from src.packs.accounts.audience import PLAN, WORD

    return {WORD: PLAN}


PACK = Pack(
    name="accounts",
    server=ServerPart(
        http=_http, tables=("account_plans",), audience_sources=_audience_sources
    ),
)
