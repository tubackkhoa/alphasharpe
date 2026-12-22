"""Backtests published by code on the computer, checked and saved to the Desk.

The ``backtest`` skill's engine (``plugins/backtesting/skills/backtest/scripts/
backtest.py``) runs beside the data and publishes each run worth keeping as one
outbox record. The call that saw its job end saves it through the agent part's
taker, and a command that ran past its call through the server part's, inside
the command's own finalize.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from harness.agent.parts import OutboxPublished

if TYPE_CHECKING:
    from harness.core.sandbox.jobs.protocol import Outbox
    from src.server.pack_api.commands import OutboxStore

logger = logging.getLogger(__name__)

PACK = "desk"
#: The kind of record this pack takes from a job's outbox, as the engine writes it.
KIND = "desk_backtest"
BACKTESTS_CHANGED = "backtests_changed"
#: Runs one job saves. A sweep belongs in one run's ``tried``, not in many runs.
MAX_PER_JOB = 10

Num = Annotated[float, Field(allow_inf_nan=False)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Param = bool | int | Num | str | None


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Input(_Closed):
    kind: Literal["technical", "macro"]
    name: Annotated[Text, Field(max_length=120)]


class SettingsIn(_Closed):
    capital: Annotated[Num, Field(gt=0)]
    exposure: Annotated[Num, Field(gt=0)]
    risk: Num | None = None
    fee_bps: Num
    slippage_bps: Num
    financing_pct: Num = 0
    risk_free_pct: Num = 0


class Metrics(_Closed):
    net_profit: Num
    return_pct: Num
    cagr_pct: Num | None
    max_drawdown_pct: Num
    volatility_pct: Num | None
    sharpe: Num | None
    sharpe_low: Num | None
    sharpe_high: Num | None
    sortino: Num | None
    max_drawdown: Num
    longest_drawdown_days: int
    recovery_factor: Num | None
    trades: Annotated[int, Field(ge=0)]
    win_rate_pct: Num | None
    profit_factor: Num | None
    expectancy: Num | None
    gross_profit: Num
    gross_loss: Num
    average_win: Num | None
    average_loss: Num | None
    largest_win: Num | None
    largest_loss: Num | None
    max_wins_in_a_row: int
    max_losses_in_a_row: int
    average_bars_held: Num | None
    costs: Num
    long_trades: int
    long_win_rate_pct: Num | None
    long_profit: Num
    short_trades: int
    short_win_rate_pct: Num | None
    short_profit: Num
    time_in_market_pct: Num
    benchmark_return_pct: Num
    benchmark_cagr_pct: Num | None
    benchmark_sharpe: Num | None
    benchmark_max_drawdown_pct: Num
    #: A portfolio's alone.
    rebalances: int | None = None
    turnover_pct: Num | None = None


class Period(_Closed):
    label: Literal["in_sample", "out_of_sample"]
    return_pct: Num | None
    sharpe: Num | None
    max_drawdown_pct: Num | None
    trades: int
    profit_factor: Num | None


class Regime(_Closed):
    label: Annotated[Text, Field(max_length=80)]
    time_pct: Num
    return_pct: Num
    benchmark_return_pct: Num
    sharpe: Num | None


class Tried(_Closed):
    params: dict[str, Param]
    trades: int
    in_sharpe: Num | None
    in_return_pct: Num | None
    in_max_drawdown_pct: Num | None
    out_sharpe: Num | None
    out_return_pct: Num | None


class Holding(_Closed):
    symbol: Annotated[Text, Field(max_length=64)]
    weight_pct: Num
    profit: Num
    return_pct: Num
    volatility_pct: Num | None
    trades: int


class Trade(_Closed):
    #: Named where the run holds several instruments.
    symbol: Annotated[Text, Field(max_length=64)] | None = None
    side: Literal["long", "short"]
    entry_time: int
    entry_price: Num
    exit_time: int
    exit_price: Num
    units: Num
    pnl: Num
    return_pct: Num
    reason: Literal["signal", "stop", "target", "end", "ruin"]


class BacktestIn(_Closed):
    """One run as the engine records it (``record`` in its ``backtest.py``)."""

    name: Annotated[Text, Field(max_length=160)]
    rules: Annotated[Text, Field(max_length=2000)]
    notes: Annotated[str, Field(max_length=2000)] | None = None
    file_path: Annotated[str, Field(max_length=500)] | None = None
    symbol: Annotated[Text, Field(max_length=64)]
    source: Annotated[Text, Field(max_length=200)]
    #: What it is measured against; None is holding the instrument itself.
    benchmark: Annotated[str, Field(max_length=64)] | None = None
    timeframe: Annotated[Text, Field(max_length=16)]
    start: date
    end: date
    bars: Annotated[int, Field(gt=0)]
    params: Annotated[dict[str, Param], Field(max_length=30)]
    #: Empty for a portfolio of fixed weights, which reads no indicator.
    inputs: Annotated[list[Input], Field(max_length=30)]
    holdings: Annotated[list[Holding], Field(max_length=40)] = []
    correlation: Annotated[list[list[Num | None]], Field(max_length=15)] = []
    rebalance: Annotated[str, Field(max_length=16)] | None = None
    settings: SettingsIn
    metrics: Metrics
    split: Annotated[str, Field(max_length=40)] | None = None
    periods: Annotated[list[Period], Field(max_length=2)]
    regimes: Annotated[list[Regime], Field(max_length=8)]
    tried: Annotated[list[Tried], Field(max_length=200)]
    warnings: Annotated[
        list[Annotated[str, Field(max_length=300)]], Field(max_length=12)
    ]
    #: Epoch seconds, equity, benchmark, and the price (a portfolio's invested percent).
    points: Annotated[
        list[tuple[int, Num, Num, Num]], Field(min_length=2, max_length=1500)
    ]
    #: Year, month, percent.
    monthly: Annotated[list[tuple[int, int, Num | None]], Field(max_length=1200)]
    trades: Annotated[list[Trade], Field(max_length=2000)]

    @model_validator(mode="after")
    def _adds_up(self) -> BacktestIn:
        """The figures agree with the run they came with, so numbers typed by
        hand in place of a run are refused."""
        capital, net = self.settings.capital, self.metrics.net_profit
        slack = capital * 1e-4 + 0.01 * len(self.trades) + 1
        if abs(self.points[-1][1] - capital - net) > slack:
            raise ValueError("net_profit does not match the last equity point")
        whole = len(self.trades) == self.metrics.trades
        ruined = any(t.reason == "ruin" for t in self.trades)
        if whole and not ruined and abs(sum(t.pnl for t in self.trades) - net) > slack:
            raise ValueError("net_profit does not match the sum of the trades")
        if any(b[0] <= a[0] for a, b in zip(self.points, self.points[1:])):
            raise ValueError("points are not in time order")
        return self


@dataclass(frozen=True)
class Checked:
    runs: tuple[BacktestIn, ...] = ()
    notes: tuple[str, ...] = ()


def check(outbox: Outbox) -> Checked:
    """The valid runs of a job, and what to say of the others. Parses up to the
    outbox's read limit, so callers run it in a thread."""
    runs: list[BacktestIn] = []
    notes: list[str] = []
    for n, line in enumerate(outbox.lines[:MAX_PER_JOB], 1):
        try:
            runs.append(BacktestRecord.model_validate_json(line).as_run())
        except ValidationError as e:
            first = e.errors(include_input=False, include_url=False)[0]
            where = ".".join(str(x) for x in first["loc"])
            notes.append(
                f"Backtest #{n} of this run NOT saved: {where + ': ' if where else ''}{first['msg']}. "
                "Publish what the engine's run() returned, unchanged."
            )
    if (extra := len(outbox.lines) - MAX_PER_JOB) > 0:
        notes.append(
            f"{extra} more backtests NOT saved: one run saves {MAX_PER_JOB} at most."
        )
    if outbox.truncated:
        notes.append(
            "Backtests past the outbox's size limit were cut off and NOT saved."
        )
    return Checked(tuple(runs), tuple(notes))


class BacktestRecord(BacktestIn):
    """The outbox line: a run under its kind."""

    kind: Literal["desk_backtest"]

    def as_run(self) -> BacktestIn:
        return BacktestIn.model_construct(
            **{k: getattr(self, k) for k in BacktestIn.model_fields}
        )


def _saved(runs: tuple[BacktestIn, ...]) -> str:
    names = ", ".join(f'"{r.name}"' for r in runs)
    return (
        f"Saved to the user's Desk, under Backtests: {names}. The page draws the equity, "
        "drawdown, monthly returns and trades, so the reply need not repeat them."
    )


_NOWHERE = (
    "Backtests NOT saved: a Desk is one person's, so runs save only from the user's "
    "own workspaces, not a shared one. Give the result in the reply."
)


async def save_from_call(outbox: Outbox, workspace_id: str | None) -> OutboxPublished:
    """The agent part's taker, for the call that saw its job end."""
    from src.packs.desk import backtest_store
    from src.server.pack_api.db import get_db_connection

    checked = await asyncio.to_thread(check, outbox)
    out = list(checked.notes)
    if checked.runs:
        owner = None
        if workspace_id:
            async with get_db_connection() as conn, conn.transaction():
                owner = await backtest_store.insert(conn, workspace_id, checked.runs)
        out.insert(0, _saved(checked.runs) if owner else _NOWHERE)
        if owner:
            await _tell(owner)
    return OutboxPublished(text="\n".join(out))


async def _tell(user_id: str) -> None:
    from src.server.pack_api.feed import publish_pack_event

    await publish_pack_event(user_id, PACK, BACKTESTS_CHANGED, change="saved")


#: Held so the loop does not drop a publish halfway.
_telling: set[asyncio.Task[None]] = set()


@dataclass
class StagedBacktests:
    """A handed-off command's runs, saved with the command's end."""

    checked: Checked
    workspace_id: str | None
    owner: str | None = field(default=None, init=False)
    label: ClassVar[str] = "backtests"
    entries: ClassVar[None] = None

    @property
    def report(self) -> str | None:
        head = (
            []
            if not self.checked.runs
            else [_saved(self.checked.runs) if self.owner else _NOWHERE]
        )
        return "\n".join([*head, *self.checked.notes]) or None

    @property
    def unsaved_report(self) -> None:
        return None

    async def prepare(self) -> OutboxStore | None:
        if not self.checked.runs or not self.workspace_id:
            return None
        from src.packs.desk import backtest_store

        workspace_id = self.workspace_id

        async def store(conn: Any) -> None:
            self.owner = await backtest_store.insert(
                conn, workspace_id, self.checked.runs
            )

        return store

    def emit(self) -> None:
        if self.owner:
            task = asyncio.get_running_loop().create_task(_tell(self.owner))
            _telling.add(task)
            task.add_done_callback(_telling.discard)


class BacktestOutbox:
    """The server part's taker."""

    async def stage(
        self, outbox: Outbox, workspace_id: str | None
    ) -> StagedBacktests | None:
        return StagedBacktests(await asyncio.to_thread(check, outbox), workspace_id)
