"""A backtest is honest by construction: signals fill at the next open, a
macro value counts from its release, a look-ahead is refused, and the record
the Desk stores must agree with its own trades."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from harness.core.sandbox.jobs.protocol import Outbox
from src.packs.desk import backtests
from src.packs.desk.agent import BACKTEST_DESCRIPTION

pytestmark = pytest.mark.pack("desk")

SKILL = Path(__file__).parents[4] / "packs/desk/plugins/backtesting/skills/backtest"


def _engine():
    spec = importlib.util.spec_from_file_location(
        "desk_backtest_engine", SKILL / "scripts/backtest.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bt = _engine()
FREE = dict(fee_bps=0, slippage_bps=0)


def _bars(rows, start="2024-01-01"):
    """Rows of (open, high, low, close) on consecutive days."""
    days = pd.date_range(start, periods=len(rows))
    return bt.bars(
        [
            dict(date=str(d.date()), open=o, high=h, low=lo, close=c)
            for d, (o, h, lo, c) in zip(days, rows)
        ],
        symbol="TEST",
        source="made up",
    )


def _walk(n=900, seed=3):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, n)))
    open_ = np.concatenate([[100], close[:-1]]) * (1 + rng.normal(0, 0.001, n))
    high, low = np.maximum(open_, close) * 1.004, np.minimum(open_, close) * 0.996
    return _bars(list(zip(open_, high, low, close)), start="2020-01-01")


def _given(signal, **more):
    """A strategy whose signal is typed in, cut to the bars it is called with."""

    def strategy(b):
        cut = {k: v[: len(b)] for k, v in more.items()}
        return {"signal": signal[: len(b)], "technical": {"close": b.close}, **cut}

    return strategy


def _cross(b, n=20):
    mean = b.close.rolling(n).mean()
    return {"signal": np.where(b.close > mean, 1, -1), "technical": {"mean": mean}}


def test_a_signal_fills_at_the_next_open():
    b = _bars(
        [
            (10, 10, 10, 10),
            (11, 12, 11, 12),
            (13, 14, 13, 14),
            (15, 16, 15, 16),
            (17, 17, 17, 17),
        ]
    )
    r = bt.run(b, _given([0, 1, 1, 0, 0]), capital=1300, **FREE)
    (trade,) = r.trades
    assert (trade["entry_at"], trade["entry_price"]) == (2, 13)
    assert (trade["exit_at"], trade["exit_price"]) == (4, 17)
    assert r.metrics["net_profit"] == pytest.approx(100 * (17 - 13))


def test_costs_are_charged_on_both_sides():
    b = _bars([(100, 100, 100, 100)] * 5)
    r = bt.run(b, _given([1, 1, 0, 0, 0]), capital=10_000, fee_bps=10, slippage_bps=0)
    assert r.metrics["net_profit"] == pytest.approx(-20, abs=0.1)
    r = bt.run(b, _given([1, 1, 0, 0, 0]), capital=10_000, fee_bps=0, slippage_bps=10)
    assert r.metrics["net_profit"] == pytest.approx(-20, abs=0.1)
    assert r.metrics["costs"] == pytest.approx(20, abs=0.1)
    r = bt.run(b, _given([1, 1, 1, 1, 1]), capital=10_000, financing_pct=3.65, **FREE)
    assert r.metrics["net_profit"] == pytest.approx(-3, abs=0.01)


def test_a_bar_that_touches_both_is_stopped_and_a_gap_fills_at_the_open():
    stop, target = [2.0] * 5, [2.0] * 5
    b = _bars(
        [
            (10, 10, 10, 10),
            (10, 13, 7, 10),
            (10, 10, 10, 10),
            (10, 10, 10, 10),
            (10, 10, 10, 10),
        ]
    )
    r = bt.run(b, _given([1] * 5, stop=stop, target=target), capital=1000, **FREE)
    (trade,) = r.trades  # The side is not retaken while the signal stands.
    assert (trade["reason"], trade["exit_price"]) == ("stop", 8)
    assert any("both stop and target" in w for w in r.warnings)

    b = _bars(
        [(10, 10, 10, 10), (10, 10, 10, 10), (5, 6, 5, 6), (6, 6, 6, 6), (6, 6, 6, 6)]
    )
    (trade,) = bt.run(b, _given([1] * 5, stop=stop), capital=1000, **FREE).trades
    assert (trade["reason"], trade["exit_price"]) == ("stop", 5)

    b = _bars(
        [
            (10, 10, 10, 10),
            (10, 10, 10, 10),
            (10, 13, 10, 13),
            (13, 13, 13, 13),
            (13, 13, 13, 13),
        ]
    )
    (trade,) = bt.run(b, _given([1] * 5, target=target), capital=1000, **FREE).trades
    assert (trade["reason"], trade["exit_price"]) == ("target", 12)


def test_risk_sizing_loses_the_risk_at_the_stop():
    b = _bars(
        [
            (100, 100, 100, 100),
            (100, 100, 100, 100),
            (100, 100, 90, 95),
            (95, 95, 95, 95),
        ]
    )
    r = bt.run(b, _given([1] * 4, stop=[5.0] * 4), capital=10_000, risk=0.01, **FREE)
    assert r.metrics["net_profit"] == pytest.approx(-100)


@pytest.mark.parametrize(
    "strategy",
    [
        lambda b: dict(
            signal=np.where(b.close.shift(-1) > b.close, 1, 0), technical={"c": b.close}
        ),
        lambda b: dict(
            signal=np.where(b.close > b.close.mean(), 1, 0), technical={"c": b.close}
        ),
        lambda b: dict(
            signal=np.ones(len(b)),
            stop=b.high.rolling(5, center=True, min_periods=1).max(),
            technical={"c": b.close},
        ),
    ],
    ids=["next bar", "whole-history mean", "centred window"],
)
def test_a_strategy_that_looks_ahead_is_refused(strategy):
    with pytest.raises(bt.LookAheadError):
        bt.run(_walk(), strategy)


def test_a_macro_value_counts_from_its_release():
    index = pd.date_range("2024-01-01", periods=60)
    monthly = pd.Series([1.0, 2.0], index=pd.to_datetime(["2024-01-01", "2024-02-01"]))
    seen = bt.as_of(monthly, index, lag_days=10)
    assert np.isnan(seen["2024-01-10"]) and seen["2024-01-11"] == 1
    assert seen["2024-02-10"] == 1 and seen["2024-02-11"] == 2
    # A release with a clock time counts from the next daily bar.
    timed = pd.Series([5.0], index=pd.DatetimeIndex(["2024-01-05 13:30"], tz="UTC"))
    assert bt.as_of(timed, index, lag_days=0).first_valid_index() == pd.Timestamp(
        "2024-01-06"
    )
    # On intraday bars, a bare date is known once its day is over.
    hours = pd.date_range("2024-01-05", periods=72, freq="h", tz="UTC")
    dated = pd.Series([5.0], index=pd.to_datetime(["2024-01-05"]))
    assert bt.as_of(dated, hours, lag_days=0).first_valid_index() == pd.Timestamp(
        "2024-01-06", tz="UTC"
    )
    with pytest.raises(TypeError):
        bt.as_of(monthly, index)


def test_technical_and_macro_inputs_work_alone_and_together():
    b = _walk()
    rate = pd.Series(
        np.sin(np.arange(30)), index=pd.date_range("2020-01-01", periods=30, freq="MS")
    )

    def macro(b):
        m = bt.as_of(rate, b.index, lag_days=40)
        return {
            "signal": np.where(m > 0, 1, 0),
            "macro": {"Rate": m},
            "regime": np.where(m > 0, "high", "low"),
        }

    def both(b):
        t, m = _cross(b), macro(b)
        return {
            **t,
            **m,
            "signal": np.where((t["signal"] == 1) & (m["signal"] == 1), 1, 0),
        }

    alone, together = bt.run(b, macro), bt.run(b, both)
    assert [i["kind"] for i in alone.inputs] == ["macro"]
    assert {i["kind"] for i in together.inputs} == {"technical", "macro"}
    assert alone.equity.index[0] == pd.Timestamp("2020-02-10")
    assert {r["label"] for r in together.regimes} == {"high", "low"}
    with pytest.raises(bt.BacktestError, match="technical"):
        bt.run(b, lambda b: {"signal": np.ones(len(b))})


def _basket(n=700):
    return {name: _walk(n, seed) for name, seed in (("AAA", 1), ("BBB", 2), ("CCC", 3))}


def _fixed(**weights):
    return lambda p: {"weights": weights}


def test_a_portfolio_shares_one_account_and_returns_to_its_weights():
    up = _bars([(10, 10, 10, 10), (10, 10, 10, 10), (20, 20, 20, 20), (20, 20, 20, 20)], start="2024-01-30")
    flat = _bars([(10, 10, 10, 10)] * 4, start="2024-01-30")
    r = bt.run({"UP": up, "FLAT": flat}, _fixed(UP=0.5, FLAT=0.5), capital=1000, rebalance="year", **FREE)
    assert r.metrics["net_profit"] == pytest.approx(500)
    # The month turns on the third bar: half the gain moves to the other holding.
    r = bt.run({"UP": up, "FLAT": flat}, _fixed(UP=0.5, FLAT=0.5), capital=1000, rebalance="month", **FREE)
    assert r.metrics["rebalances"] == 2 and r.metrics["net_profit"] == pytest.approx(500)
    assert {h["symbol"]: h["profit"] for h in r.holdings} == {"UP": 500, "FLAT": 0}
    r = bt.run({"UP": up, "FLAT": flat}, _fixed(UP=1), capital=1000, fee_bps=10, slippage_bps=0)
    assert r.metrics["costs"] == pytest.approx(1 + 2, abs=0.01)


def test_a_portfolios_parts_add_up_and_the_desk_takes_it():
    def rotate(p, n=60):
        gain = p.close / p.close.shift(n) - 1
        best = gain.rank(axis=1, ascending=False) == 1
        return {"weights": best.astype(float).where(gain.notna().all(axis=1), np.nan), "technical": {"Momentum": gain}}

    data = _basket()
    rows = bt.sweep(data, rotate, {"n": [40, 60]}, split="2021-03-01", rebalance="week", financing_pct=1)
    r = bt.run(data, rotate, params=rows[0]["params"], tried=rows, split="2021-03-01", rebalance="week", financing_pct=1)
    net = r.metrics["net_profit"]
    assert sum(t["pnl"] for t in r.trades) == pytest.approx(net, abs=0.5)
    assert sum(h["profit"] for h in r.holdings) == pytest.approx(net, abs=0.5)
    assert np.diag(np.array(r.correlation, dtype=float)).tolist() == [1, 1, 1]
    (run,) = backtests.check(_outbox(bt.record(r, name="Rotation", rules="The best of three, weekly."))).runs
    assert [h.symbol for h in run.holdings] == ["AAA", "BBB", "CCC"] and run.trades[0].symbol


def test_long_and_short_legs_pay_each_their_own_way():
    data = _basket()
    r = bt.run(data, _fixed(AAA=0.5, BBB=-0.5), **FREE)
    assert {t["side"] for t in r.trades} == {"long", "short"}
    assert sum(t["pnl"] for t in r.trades) == pytest.approx(r.metrics["net_profit"], abs=0.5)


def test_a_portfolio_is_held_to_the_same_honesty():
    data = _basket()
    with pytest.raises(bt.LookAheadError):
        bt.run(data, lambda p: {"weights": (p.close.shift(-1) > p.close).astype(float) / 3})
    with pytest.raises(bt.BacktestError, match="above exposure"):
        bt.run(data, _fixed(AAA=0.8, BBB=0.8))
    with pytest.raises(bt.BacktestError, match="does not hold"):
        bt.run(data, _fixed(ZZZ=1))
    data["AAA"].attrs["currency"], data["BBB"].attrs["currency"] = "USD", "JPY"
    assert any("JPY and USD" in w for w in bt.run(data, _fixed(AAA=0.5)).warnings)


def test_a_benchmark_of_the_users_choice_is_measured_on_the_same_days():
    index = _walk(900, 9)
    index.attrs["symbol"] = "INDEX"
    r = bt.run(_basket(), _fixed(AAA=1), benchmark=index)
    assert r.benchmark_name == "INDEX"
    assert r.metrics["benchmark_return_pct"] == pytest.approx(100 * (index.close.iloc[699] / index.close.iloc[0] - 1), abs=0.01)


def test_near_keeps_the_event_bar_flat():
    index = pd.bdate_range("2024-01-01", periods=10)
    flat = bt.near(index, ["2024-01-04", "2030-01-01", "2020-01-01"], before=1, after=0)
    assert list(index[flat.to_numpy()].strftime("%d")) == ["03", "04"]


def test_a_tradingview_export_keeps_its_plotted_columns(tmp_path):
    f = tmp_path / "gold.csv"
    # Daily gold bars open at 22:00 UTC the evening before their own day.
    f.write_text(
        "time,open,high,low,close,Volume,My Trend\n"
        "1704146400,10,11,9,10,5,1\n1704232800,10,11,9,10,5,1\n1704319200,10,11,9,10,5,-1\n"
    )
    b = bt.tradingview_csv(f, symbol="XAUUSD")
    assert [str(d.date()) for d in b.index] == [
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
    ]
    assert list(b["my trend"]) == [1, 1, -1]
    assert b.attrs["source"] == "TradingView chart export"


def test_a_settlement_outside_the_range_is_widened_and_mixed_columns_refused():
    good = (10, 11, 9, 10)
    b = _bars([good] * 9 + [(10, 11, 9, 12)])
    assert b.high.iloc[-1] == 12 and b.attrs["widened"] == 1
    with pytest.raises(bt.BacktestError, match="check the columns"):
        _bars([(10, 9, 11, 10)] * 5)


def test_ratios_match_their_definitions():
    b = _walk()
    r = bt.run(b, _cross, split="2021-06-01")
    returns = r.equity.pct_change().dropna()
    per_year = len(returns) / ((r.equity.index[-1] - r.equity.index[0]).days / 365.25)
    assert r.metrics["sharpe"] == pytest.approx(
        returns.mean() / returns.std() * per_year**0.5, abs=0.01
    )
    assert r.metrics["max_drawdown_pct"] == pytest.approx(
        -100 * (r.equity / r.equity.cummax() - 1).min(), abs=0.05
    )
    assert sum(t["pnl"] for t in r.trades) == pytest.approx(
        r.metrics["net_profit"], abs=0.1
    )
    inside, outside = r.periods
    grown = (1 + inside["return_pct"] / 100) * (1 + outside["return_pct"] / 100)
    assert grown == pytest.approx(1 + r.metrics["return_pct"] / 100, abs=0.001)


def _outbox(*records, truncated=False):
    return Outbox(
        tuple(json.dumps({"kind": bt.KIND, **r}, allow_nan=False) for r in records),
        truncated,
    )


def _record(**change):
    rows = bt.sweep(_walk(), _cross, {"n": [10, 20]}, split="2021-06-01")
    r = bt.run(
        _walk(), _cross, params=rows[0]["params"], split="2021-06-01", tried=rows
    )
    return {
        **bt.record(r, name="Mean cross", rules="Long above the mean, short under it."),
        **change,
    }


def test_what_the_engine_records_is_what_the_desk_takes():
    assert bt.KIND == backtests.KIND
    checked = backtests.check(_outbox(_record()))
    assert not checked.notes
    (run,) = checked.runs
    assert (
        run.name == "Mean cross"
        and len(run.tried) == 2
        and run.model_dump(mode="json")["points"]
    )


def test_figures_that_disagree_with_their_run_are_refused():
    good = _record()
    typed = {**good, "metrics": {**good["metrics"], "net_profit": 9_999_999}}
    checked = backtests.check(_outbox(good, typed, {"name": "by hand"}))
    assert len(checked.runs) == 1
    assert len(checked.notes) == 2 and "net_profit does not match" in checked.notes[0]


def test_a_long_history_keeps_its_worst_point():
    b = _walk(n=6000)
    r = bt.run(b, _cross)
    points = bt.record(r, name="x", rules="y")["points"]
    assert len(points) <= bt.MAX_POINTS
    equity = np.array([p[1] for p in points])
    drawn = (
        -100 * (equity / np.maximum.accumulate(np.maximum(equity, 100_000)) - 1).min()
    )
    assert drawn == pytest.approx(r.metrics["max_drawdown_pct"], abs=0.05)


def test_the_skill_says_one_thing_in_both_places_and_its_sample_parses():
    text = (SKILL / "SKILL.md").read_text()
    assert (
        re.search(r'^description: "(.*)"$', text, re.M).group(1) == BACKTEST_DESCRIPTION
    )
    for code in re.findall(r"```python\n(.*?)```", text, re.S):
        compile(code, "SKILL.md", "exec")
