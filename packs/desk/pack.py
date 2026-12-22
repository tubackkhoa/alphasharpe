"""What the desk pack adds: its routes, its table and its agent part."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from src.packs import HttpPart, Pack, ServerPart
from src.packs.desk.agent import AGENT

if TYPE_CHECKING:
    from src.server.pack_api.commands import CommandOutboxTaker


def _http() -> HttpPart:
    from src.packs.desk.routes import router

    return HttpPart(routers=(router,))


def _command_outbox() -> Mapping[str, CommandOutboxTaker]:
    from src.packs.desk.backtests import KIND, BacktestOutbox

    return {KIND: BacktestOutbox()}


PACK = Pack(
    name="desk",
    agent=AGENT,
    server=ServerPart(
        http=_http,
        # A backtest run past its call; the agent part takes one that ended in it.
        command_outbox=_command_outbox,
        tables=(
            "desk_plans",
            "desk_forecasts",
            "desk_reasoning_maps",
            "desk_official_follows",
            "desk_official_items",
            "desk_backtests",
        ),
    ),
)
