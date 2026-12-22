"""Backtests on bars, of one instrument or of a portfolio sharing one account,
with macro series lined up to the day they were known. pandas, numpy and the standard library only: it runs on whatever
computer the agent has.

A strategy is a function ``strategy(bars, **params)`` returning a dict. Its
signal, or a portfolio's weights, is decided at a bar's close and filled at the next bar's open, so a
value of the bar itself is never traded on. ``run`` also calls the strategy
again on shortened histories and refuses one whose past signals change, which
is what a look-ahead does.
"""

from __future__ import annotations

import io
import itertools
import math
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

KIND = "desk_backtest"
OHLC = ["open", "high", "low", "close"]
#: What a saved run may hold; the Desk refuses more.
MAX_POINTS = 1500
MAX_TRADES = 2000
MAX_SWEEP = 200
MAX_HOLDINGS = 40
#: More names than this make a correlation grid no one can read.
MAX_CORRELATED = 15
#: Fewer daily returns than this and a ratio of them says nothing.
MIN_RETURNS = 30

Strategy = Callable[..., Mapping[str, Any]]


class BacktestError(ValueError):
    """The inputs cannot give an honest result; the message says why."""


class LookAheadError(BacktestError):
    """A past signal changed once later bars were taken away."""


# ---------------------------------------------------------------- data in


def bars(rows: Any, *, symbol: str = "", source: str = "") -> pd.DataFrame:
    """Price bars from a data tool's result (its ``data`` rows), a list of rows
    or a DataFrame with a date/time column or index. Daily bars are indexed by
    date, intraday ones by UTC open time. Other columns are kept."""
    if isinstance(rows, Mapping):
        if "error" in rows:
            raise BacktestError(f"{rows['error']}: {rows.get('detail', '')}")
        symbol = symbol or str(rows.get("symbol") or "")
        treatment = rows.get("price_treatment")
        source = source or " ".join(
            str(x) for x in (rows.get("source"), f"({treatment})" if treatment else None) if x
        )
        in_progress = rows.get("in_progress")
        zone, currency = rows.get("timezone"), str(rows.get("currency") or "")
        rows = rows.get("data")
    else:
        in_progress, zone, currency = None, None, ""
    df = pd.DataFrame(rows).copy()
    if df.empty:
        raise BacktestError("no bars")
    df.columns = [str(c).strip().lower() for c in df.columns]
    for name in ("time", "date", "datetime", "timestamp"):
        if name in df.columns:
            when = _times(df.pop(name), zone)
            break
    else:
        if not isinstance(df.index, pd.DatetimeIndex):
            raise BacktestError("bars need a date or time column")
        when = _times(pd.Series(df.index), zone)
    missing = [c for c in OHLC if c not in df.columns]
    if missing:
        raise BacktestError(f"bars have no {', '.join(missing)} column")
    df.index = pd.DatetimeIndex(when, name="time")
    if in_progress:
        # The bar still forming has no close to decide on.
        df = df.iloc[:-1]
    df = df[df.index.notna() & ~df.index.duplicated(keep="last")].sort_index()
    df[OHLC] = df[OHLC].astype("float64")
    df = df.dropna(subset=OHLC)
    if len(df) < 3:
        raise BacktestError("fewer than 3 complete bars")
    if (df[OHLC] <= 0).any().any():
        raise BacktestError("bars hold a price at or below zero")
    # A futures close is a settlement and can sit outside the traded range, so a
    # few such bars are widened to hold it; many mean the columns are mixed up.
    top, bottom = df[OHLC].max(axis=1), df[OHLC].min(axis=1)
    off = (top > df["high"] * 1.0001) | (bottom < df["low"] * 0.9999)
    if off.mean() > 0.25:
        raise BacktestError(f"{off.mean():.0%} of bars open or close outside their high and low: check the columns")
    df["high"], df["low"] = top, bottom
    if _is_daily(df.index):
        # A session that opens the evening before (FX, futures) belongs to the
        # day it closes on; three hours carries 21:00-23:00 UTC over midnight.
        if df.index.tz is not None:
            df.index = (df.index + pd.Timedelta(hours=3)).tz_localize(None).normalize()
            df = df[~df.index.duplicated(keep="last")]
        else:
            df.index = df.index.normalize()
    elif df.index.tz is None:
        raise BacktestError("intraday times need a UTC offset or a timezone")
    df.attrs.update(symbol=symbol, source=source, widened=int(off.sum()), currency=currency)
    return df


def tradingview_csv(path: str, *, symbol: str = "") -> pd.DataFrame:
    """Bars from TradingView's own chart export. Columns the chart had plotted
    (a Pine indicator, say) stay, lower-cased, for the strategy to read."""
    df = pd.read_csv(path)
    return bars(df, symbol=symbol, source="TradingView chart export")


def series(rows: Any, value: str, *, date: str = "date") -> pd.Series:
    """One macro series from a data tool's rows, indexed by the row's date."""
    if isinstance(rows, Mapping):
        if "error" in rows:
            raise BacktestError(f"{rows['error']}: {rows.get('detail', '')}")
        rows = rows.get("data")
    df = pd.DataFrame(rows)
    if df.empty:
        raise BacktestError("no rows")
    out = pd.Series(pd.to_numeric(df[value], errors="coerce").to_numpy(), index=pd.DatetimeIndex(_times(df[date])))
    if out.index.has_duplicates:
        raise BacktestError("more than one row per date: filter to one series first")
    return out.dropna().sort_index()


def fred(series_id: str, start: str = "1990-01-01") -> pd.Series:
    """A series of the St. Louis Fed's FRED, as revised to today, dated by the
    period it covers and not by its release: give ``as_of`` the release lag."""
    query = urllib.parse.urlencode({"id": series_id, "cosd": start})
    with urllib.request.urlopen(f"https://fred.stlouisfed.org/graph/fredgraph.csv?{query}", timeout=30) as r:
        df = pd.read_csv(io.BytesIO(r.read()), na_values=".")
    if df.shape[1] != 2:
        raise BacktestError(f"FRED has no series {series_id!r}")
    return series(df.rename(columns={df.columns[0]: "date", df.columns[1]: "value"}).to_dict("records"), "value")


def _times(col: pd.Series, zone: str | None = None) -> pd.DatetimeIndex:
    if pd.api.types.is_numeric_dtype(col):
        unit = "ms" if float(col.abs().max()) > 1e11 else "s"
        return pd.DatetimeIndex(pd.to_datetime(col, unit=unit, utc=True))
    text = col.astype(str)
    if text.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$").any() and text.str.contains(":").any():
        return pd.DatetimeIndex(pd.to_datetime(col, utc=True))
    try:
        # Midnight comes without its clock, so rows of one column can differ.
        out = pd.DatetimeIndex(pd.to_datetime(col, format="ISO8601"))
    except ValueError:
        out = pd.DatetimeIndex(pd.to_datetime(col))
    if zone and (out != out.normalize()).any():
        out = out.tz_localize(zone, ambiguous="NaT", nonexistent="NaT").tz_convert("UTC")
    return out


def _is_daily(index: pd.DatetimeIndex) -> bool:
    return pd.Series(index).diff().median() >= pd.Timedelta(hours=20)


# ------------------------------------------------------------ macro inputs


def as_of(values: pd.Series, index: pd.DatetimeIndex, *, lag_days: int) -> pd.Series:
    """``values`` on the bars' ``index``, each only from the bar whose close
    comes after it was published.

    ``lag_days`` is the calendar days from the date a value carries to its
    publication: 0 for a series dated by its release or a market close, 1 for
    an end-of-day figure put out the next morning, about 45 for a monthly
    figure dated by the first of its month.
    """
    if not isinstance(lag_days, (int, np.integer)) or lag_days < 0:
        raise BacktestError("lag_days is a whole number of days, 0 or more")
    known = pd.DatetimeIndex(values.index)
    dated = known == known.normalize()
    if known.tz is not None:
        known = known.tz_convert("UTC")
    if index.tz is None:
        known = known.tz_localize(None) if known.tz is not None else known
        # A clock time says no more than "that day"; it counts from the next.
        known = known.ceil("D")
    elif known.tz is None:
        if not dated.all():
            raise BacktestError("macro times on intraday bars need a UTC offset")
        # A bare date on intraday bars: known once that day is over.
        known = (known + pd.Timedelta(days=1)).tz_localize("UTC")
    known = known + pd.Timedelta(days=int(lag_days))
    ready = pd.Series(values.to_numpy(dtype="float64"), index=known).dropna()
    ready = ready[~ready.index.duplicated(keep="last")].sort_index()
    return ready.reindex(index, method="ffill")


def near(index: pd.DatetimeIndex, dates: Iterable[Any], *, before: int = 1, after: int = 0) -> pd.Series:
    """True from ``before`` bars ahead of each date to ``after`` bars past it,
    for standing aside from (or trading) scheduled events. A signal fills on
    the next bar, so ``before=1`` is what keeps the event's own bar flat. Only
    for dates known in advance."""
    out = np.zeros(len(index), dtype=bool)
    days = index.tz_localize(None).normalize() if index.tz is not None else index
    for d in pd.DatetimeIndex(pd.to_datetime(list(dates))).normalize():
        first, last = days.searchsorted(d, "left"), days.searchsorted(d, "right") - 1
        # Dates outside the bars touch none of them.
        if first >= len(index) or last < 0:
            continue
        out[max(0, first - before) : max(first, last) + after + 1] = True
    return pd.Series(out, index=index)


def hold(enter: Any, leave: Any, *, index: pd.DatetimeIndex, side: int = 1) -> pd.Series:
    """A signal that turns on at ``enter`` and stays on until ``leave``."""
    on, off = (np.asarray(x, dtype=bool) for x in (enter, leave))
    out, held = np.zeros(len(on)), False
    for i in range(len(on)):
        held = (held or on[i]) and not off[i]
        out[i] = side if held else 0
    return pd.Series(out, index=index)


# ------------------------------------------------------------- the engine


@dataclass(frozen=True)
class Settings:
    capital: float = 100_000.0
    #: Share of equity put on per trade; above 1 is leverage.
    exposure: float = 1.0
    #: Share of equity lost if the stop fills, capped by ``exposure``.
    risk: float | None = None
    #: Per side, in basis points of the traded value.
    fee_bps: float = 1.0
    slippage_bps: float = 2.0
    #: Yearly percent of the held value, charged by calendar day.
    financing_pct: float = 0.0
    risk_free_pct: float = 0.0

    def __post_init__(self) -> None:
        if not self.capital > 0 or not 0 < self.exposure <= 50:
            raise BacktestError("capital must be above 0 and exposure in (0, 50]")
        if self.risk is not None and not 0 < self.risk <= 1:
            raise BacktestError("risk is a share of equity in (0, 1]")
        if min(self.fee_bps, self.slippage_bps, self.financing_pct) < 0:
            raise BacktestError("costs cannot be negative")


@dataclass
class Result:
    symbol: str
    source: str
    timeframe: str
    params: dict[str, Any]
    settings: Settings
    equity: pd.Series
    benchmark: pd.Series
    price: pd.Series
    trades: list[dict[str, Any]]
    metrics: dict[str, Any]
    inputs: list[dict[str, str]]
    warnings: list[str]
    split: str | None = None
    periods: list[dict[str, Any]] = field(default_factory=list)
    regimes: list[dict[str, Any]] = field(default_factory=list)
    tried: list[dict[str, Any]] = field(default_factory=list)
    #: What the run is measured against, where it is not the instrument held.
    benchmark_name: str | None = None
    #: A portfolio's instruments, what each added, and how they moved together.
    holdings: list[dict[str, Any]] = field(default_factory=list)
    correlation: list[list[float | None]] = field(default_factory=list)
    rebalance: str | None = None

    def __str__(self) -> str:
        m = self.metrics
        m = {k: "n/a" if v is None else v for k, v in m.items()}
        against = self.benchmark_name or ("equal split, held" if self.holdings else "buy and hold")
        lines = [
            f"{self.symbol} {self.timeframe} {_day(self.equity.index[0])} to {_day(self.equity.index[-1])} "
            f"| {self.source or 'source not given'}",
            f"net profit {m['net_profit']:,.0f} ({m['return_pct']}%) | CAGR {m['cagr_pct']}% | "
            f"{against} {m['benchmark_return_pct']}%",
            f"Sharpe {m['sharpe']} (95% {m['sharpe_low']} to {m['sharpe_high']}) | Sortino {m['sortino']} | "
            f"{against} {m['benchmark_sharpe']}",
            f"max drawdown {m['max_drawdown_pct']}% | {against} {m['benchmark_max_drawdown_pct']}%",
            f"{m['trades']} trades | win rate {m['win_rate_pct']}% | profit factor {m['profit_factor']} | "
            f"average {m['expectancy']} | costs {m['costs']:,.0f} | in the market {m['time_in_market_pct']}%",
        ]
        if self.holdings:
            lines.append(f"rebalanced {m['rebalances']} times ({self.rebalance}) | turnover {m['turnover_pct']}% a year")
        lines += [
            f"{h['symbol']}: average weight {h['weight_pct']}%, added {h['profit']:,.0f}, held alone {h['return_pct']}%"
            for h in self.holdings
        ]
        lines += [
            f"{p['label']}: return {p['return_pct']}%, Sharpe {p['sharpe']}, max drawdown {p['max_drawdown_pct']}%, "
            f"{p['trades']} trades"
            for p in self.periods
        ]
        lines += [
            f"regime {r['label']}: {r['time_pct']}% of the time, return {r['return_pct']}%, Sharpe {r['sharpe']}"
            for r in self.regimes
        ]
        return "\n".join(lines + [f"warning: {w}" for w in self.warnings])


def _signal(strategy: Strategy, b: pd.DataFrame, params: Mapping[str, Any]) -> dict[str, Any]:
    out = strategy(b.copy(), **params)
    if not isinstance(out, Mapping) or "signal" not in out:
        raise BacktestError('a strategy returns a dict with at least "signal"')
    unknown = set(out) - {"signal", "stop", "target", "technical", "macro", "regime"}
    if unknown:
        raise BacktestError(f"a strategy's dict has no place for {', '.join(sorted(map(str, unknown)))}")

    def column(name: str, v: Any, dtype: str | None = "float64") -> pd.Series:
        if isinstance(v, pd.Series):
            if not v.index.equals(b.index):
                raise BacktestError(f"{name} is not on the bars' index")
        elif np.ndim(v) == 0:
            v = pd.Series([v] * len(b), index=b.index)
        else:
            if len(v) != len(b):
                raise BacktestError(f"{name} has {len(v)} values for {len(b)} bars")
            v = pd.Series(np.asarray(v), index=b.index)
        return v.astype(dtype) if dtype else v

    read = {
        "signal": column("signal", out["signal"]),
        "stop": None if out.get("stop") is None else column("stop", out["stop"]),
        "target": None if out.get("target") is None else column("target", out["target"]),
        "regime": None if out.get("regime") is None else column("regime", out["regime"], None),
        "inputs": {
            kind: {str(k): column(str(k), v) for k, v in (out.get(kind) or {}).items()}
            for kind in ("technical", "macro")
        },
    }
    if not read["inputs"]["technical"] and not read["inputs"]["macro"]:
        raise BacktestError('name what the signal is built on under "technical" and/or "macro"')
    bad = set(read["signal"].dropna().unique()) - {-1.0, 0.0, 1.0}
    if bad:
        raise BacktestError(f"signal is 1 (long), -1 (short) or 0 (flat), not {sorted(bad)[:3]}")
    # Nothing trades before every input has a value.
    ready = read["signal"].notna()
    for group in read["inputs"].values():
        for v in group.values():
            ready &= v.notna().cummax()
    read["ready"] = ready
    return read


def _check_look_ahead(strategy: Strategy, b: pd.DataFrame, params: Mapping[str, Any], full: dict[str, Any]) -> None:
    n = len(b)
    start = int(np.argmax(full["ready"].to_numpy()))
    # The last bars first: a shift by one shows only at the cut.
    cuts = sorted({int(x) for x in np.linspace(start + 2, n - 1, 12)} | {n - 1, n - 2, n - 3})
    for cut in cuts:
        if cut <= start + 1 or cut >= n:
            continue
        part = _signal(strategy, b.iloc[:cut], params)
        for name in ("signal", "stop", "target"):
            if (full[name] is None) != (part[name] is None):
                raise LookAheadError(f"{name} comes and goes with the length of the history")
            if full[name] is None:
                continue
            was, now = full[name].iloc[start:cut].to_numpy(), part[name].iloc[start:].to_numpy()
            differs = ~np.isclose(was, now, rtol=1e-6, atol=1e-9, equal_nan=True)
            if differs.any():
                at = b.index[start + int(np.argmax(differs))]
                raise LookAheadError(
                    f"{name} on {_day(at)} changes when the bars after {_day(b.index[cut - 1])} are removed, so it "
                    "uses later data. Look for shift(-n), a mean or rank over the whole history, bfill, a centred window."
                )


def _simulate(b: pd.DataFrame, plan: dict[str, Any], s: Settings) -> dict[str, Any]:
    n = len(b)
    o, h, lo, c = (b[k].to_numpy() for k in OHLC)
    sig = plan["signal"].where(plan["ready"], 0.0).fillna(0.0).to_numpy()
    stop_d = None if plan["stop"] is None else plan["stop"].to_numpy()
    target_d = None if plan["target"] is None else plan["target"].to_numpy()
    if s.risk is not None and stop_d is None:
        raise BacktestError("risk sizing needs the strategy to return a stop")
    days = b.index.to_series().diff().dt.total_seconds().fillna(0).to_numpy() / 86_400
    slip, fee, carry = s.slippage_bps / 1e4, s.fee_bps / 1e4, s.financing_pct / 100 / 365

    cash = s.capital
    equity, held = np.empty(n), np.zeros(n, dtype=bool)
    pos: dict[str, Any] | None = None
    #: The side a stop or target closed; it is not retaken until the signal moves.
    spent = 0.0
    trades: list[dict[str, Any]] = []
    both_hit, ruined = 0, False

    def leave(i: int, price: float, reason: str, slipped: bool) -> None:
        nonlocal cash, pos
        assert pos is not None
        side = pos["side"]
        fill = price * (1 - side * slip) if slipped else price
        gross = pos["units"] * side * (fill - pos["entry"])
        out_fee = pos["units"] * fill * fee
        cash += gross - out_fee
        # Slippage is in the fills; it is priced here so costs show it too.
        slipped_away = pos["units"] * (pos["entry_mid"] * slip + (price * slip if slipped else 0))
        trades.append(
            {
                "side": "long" if side > 0 else "short",
                "entry_at": pos["at"],
                "entry_price": pos["entry"],
                "exit_at": i,
                "exit_price": fill,
                "units": pos["units"],
                "pnl": gross - out_fee - pos["fee"] - pos["carry"],
                "costs": out_fee + pos["fee"] + pos["carry"] + slipped_away,
                "return_pct": 100 * (gross - out_fee - pos["fee"] - pos["carry"]) / pos["equity"],
                "reason": reason,
            }
        )
        pos = None

    for i in range(n):
        want = sig[i - 1] if i else 0.0
        if pos is not None:
            charge = pos["units"] * c[i - 1] * carry * days[i]
            cash -= charge
            pos["carry"] += charge
            if want != pos["side"]:
                leave(i, o[i], "signal", True)
        if want != spent:
            spent = 0.0
        if pos is None and want and want != spent and not ruined:
            entry = o[i] * (1 + want * slip)
            units = cash * s.exposure / entry
            stop = target = None
            if stop_d is not None:
                if not stop_d[i - 1] > 0:
                    raise BacktestError(f"stop on {_day(b.index[i - 1])} is not a distance above 0")
                stop = entry - want * stop_d[i - 1]
                if s.risk is not None:
                    units = min(units, cash * s.risk / stop_d[i - 1])
            if target_d is not None:
                if not target_d[i - 1] > 0:
                    raise BacktestError(f"target on {_day(b.index[i - 1])} is not a distance above 0")
                target = entry + want * target_d[i - 1]
            in_fee = units * entry * fee
            pos = dict(side=want, entry=entry, entry_mid=o[i], units=units, stop=stop, target=target, at=i,
                       fee=in_fee, carry=0.0, equity=cash)
            cash -= in_fee
        if pos is not None:
            held[i] = True
            side, stop, target = pos["side"], pos["stop"], pos["target"]
            worst, best = (lo[i], h[i]) if side > 0 else (h[i], lo[i])
            stopped = stop is not None and side * (worst - stop) <= 0
            reached = target is not None and side * (best - target) >= 0
            # Which came first inside the bar is unknown: the stop is assumed.
            if stopped:
                both_hit += reached
                gapped = side * (o[i] - stop) <= 0
                leave(i, o[i] if gapped else stop, "stop", True)
                spent = side
            elif reached:
                leave(i, max(o[i], target) if side > 0 else min(o[i], target), "target", False)
                spent = side
        if pos is not None and i == n - 1:
            leave(i, c[i], "end", True)
        open_pnl = pos["units"] * pos["side"] * (c[i] - pos["entry"]) if pos is not None else 0.0
        equity[i] = cash + open_pnl
        if equity[i] <= 0:
            if pos is not None:
                leave(i, c[i], "ruin", True)
            ruined, equity[i:] = True, max(cash, 0.0)
            break
    return dict(equity=equity, held=held, trades=trades, both_hit=both_hit, ruined=ruined)


# --------------------------------------------------------------- portfolios


@dataclass(frozen=True)
class Panel:
    """Several instruments on the bars they all have: ``open``, ``high``,
    ``low`` and ``close`` are frames with one column per symbol."""

    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.close.index

    @property
    def symbols(self) -> list[str]:
        return list(self.close.columns)

    def bars(self, symbol: str) -> pd.DataFrame:
        """One instrument's bars, for an indicator that reads the whole bar."""
        return pd.DataFrame({k: getattr(self, k)[symbol] for k in OHLC})

    def each(self, f: Callable[[pd.Series], pd.Series]) -> pd.DataFrame:
        """``f`` of every instrument's closes, as one frame."""
        return self.close.apply(f)

    def head(self, n: int) -> Panel:
        return Panel(*(getattr(self, k).iloc[:n].copy() for k in OHLC))


def _panel(data: Mapping[str, pd.DataFrame]) -> Panel:
    if not 1 <= len(data) <= MAX_HOLDINGS:
        raise BacktestError(f"{len(data)} instruments; 1 to {MAX_HOLDINGS}")
    if len({b.index.tz is None for b in data.values()}) > 1 or len({_timeframe(b.index) for b in data.values()}) > 1:
        raise BacktestError("a portfolio's instruments need one timeframe")
    index = None
    for b in data.values():
        index = b.index if index is None else index.intersection(b.index)
    if len(index) < 3:
        raise BacktestError("the instruments share fewer than 3 bars")
    return Panel(*(pd.DataFrame({str(k): b[c].loc[index] for k, b in data.items()}) for c in OHLC))


def _weights(strategy: Strategy, p: Panel, params: Mapping[str, Any]) -> dict[str, Any]:
    out = strategy(p, **params)
    if not isinstance(out, Mapping) or "weights" not in out:
        raise BacktestError('a portfolio strategy returns a dict with at least "weights"')
    unknown = set(out) - {"weights", "technical", "macro", "regime"}
    if unknown:
        raise BacktestError(f"a portfolio strategy's dict has no place for {', '.join(sorted(map(str, unknown)))}")
    w = out["weights"]
    if isinstance(w, Mapping):
        w = pd.DataFrame({k: v for k, v in w.items()}, index=p.index)
    if not isinstance(w, pd.DataFrame) or not w.index.equals(p.index):
        raise BacktestError("weights is a dict of symbol to weight, or a frame on the panel's index")
    if strange := set(w.columns) - set(p.symbols):
        raise BacktestError(f"weights name {', '.join(sorted(map(str, strange)))}, which the portfolio does not hold")
    w = w.reindex(columns=p.symbols, fill_value=0.0).astype("float64")
    ready = w.notna().all(axis=1)
    inputs: dict[str, list[str]] = {"technical": [], "macro": []}
    for kind, names in inputs.items():
        for name, v in (out.get(kind) or {}).items():
            if not isinstance(v, (pd.Series, pd.DataFrame)) or not v.index.equals(p.index):
                raise BacktestError(f"{name} is not on the panel's index")
            has = v.notna() if isinstance(v, pd.Series) else v.notna().all(axis=1)
            ready &= has.cummax()
            names.append(str(name))
    regime = out.get("regime")
    if regime is not None and not isinstance(regime, pd.Series):
        regime = pd.Series(np.asarray(regime), index=p.index)
    return {"weights": w, "ready": ready, "inputs": inputs, "regime": regime}


def _check_weights_look_ahead(strategy: Strategy, p: Panel, params: Mapping[str, Any], full: dict[str, Any]) -> None:
    n = len(p.index)
    start = int(np.argmax(full["ready"].to_numpy()))
    for cut in sorted({int(x) for x in np.linspace(start + 2, n - 1, 12)} | {n - 1, n - 2, n - 3}):
        if cut <= start + 1 or cut >= n:
            continue
        was = full["weights"].iloc[start:cut].to_numpy()
        now = _weights(strategy, p.head(cut), params)["weights"].iloc[start:].to_numpy()
        differs = ~np.isclose(was, now, rtol=1e-6, atol=1e-9, equal_nan=True).all(axis=1)
        if differs.any():
            raise LookAheadError(
                f"weights on {_day(p.index[start + int(np.argmax(differs))])} change when the bars after "
                f"{_day(p.index[cut - 1])} are removed, so they use later data."
            )


def _due(index: pd.DatetimeIndex, w: np.ndarray, rebalance: str) -> np.ndarray:
    """Whether each bar's open trades to the weights of the bar before it."""
    n = len(index)
    due = np.zeros(n, dtype=bool)
    if rebalance == "bar":
        due[1:] = True
    elif rebalance == "change":
        due[2:] = (np.abs(np.diff(w, axis=0)) > 1e-9).any(axis=1)[: n - 2]
    else:
        codes = {"week": "W", "month": "M", "quarter": "Q", "year": "Y"}
        if rebalance not in codes:
            raise BacktestError(f"rebalance is one of {', '.join([*codes, 'bar', 'change'])}, not {rebalance!r}")
        period = (index.tz_localize(None) if index.tz is not None else index).to_period(codes[rebalance]).asi8
        due[1:] = np.diff(period) != 0
    due[1] = True
    return due


def _simulate_portfolio(p: Panel, plan: dict[str, Any], s: Settings, rebalance: str) -> dict[str, Any]:
    index, names = p.index, p.symbols
    n, k = len(index), len(names)
    o, c = p.open.to_numpy(), p.close.to_numpy()
    w = plan["weights"].to_numpy()
    if np.isnan(w).any():
        raise BacktestError(f"weights are missing on {_day(index[int(np.argmax(np.isnan(w).any(axis=1)))])}")
    gross = np.abs(w).sum(axis=1)
    if gross.max() > s.exposure + 1e-6:
        raise BacktestError(
            f"weights add up to {gross.max():.2f} on {_day(index[int(gross.argmax())])}, above exposure={s.exposure}: "
            "scale them down, or raise exposure to test leverage"
        )
    due = _due(index, w, rebalance)
    days = index.to_series().diff().dt.total_seconds().fillna(0).to_numpy() / 86_400
    cost_rate, carry = (s.fee_bps + s.slippage_bps) / 1e4, s.financing_pct / 100 / 365

    cash, units = s.capital, np.zeros(k)
    equity, held = np.empty(n), np.zeros(n, dtype=bool)
    weight_held, invested = np.zeros(k), np.zeros(n)
    #: One entry per holding from the day it is opened to the day it is closed or turns.
    book: list[dict[str, Any] | None] = [None] * k
    trades: list[dict[str, Any]] = []
    profit, traded, rebalances = np.zeros(k), 0.0, 0
    ruined = False

    def move(j: int, i: int, to: float, price: float, reason: str) -> None:
        nonlocal cash, traded
        step = to - units[j]
        cost = abs(step) * price * cost_rate
        cash -= step * price + cost
        traded += abs(step) * price
        profit[j] -= step * price + cost
        lot = book[j]
        if lot is None:
            lot = book[j] = dict(side=np.sign(to), at=i, price=price, units=0.0, flow=0.0, costs=0.0, equity=worth)
        lot["flow"] -= step * price + cost
        lot["costs"] += cost
        lot["units"] = max(lot["units"], abs(to))
        units[j] = to
        if to == 0:
            trades.append(
                {
                    "symbol": names[j], "side": "long" if lot["side"] > 0 else "short", "entry_at": lot["at"],
                    "entry_price": lot["price"], "exit_at": i, "exit_price": price, "units": lot["units"],
                    "pnl": lot["flow"], "costs": lot["costs"], "return_pct": 100 * lot["flow"] / lot["equity"],
                    "reason": reason,
                }
            )
            book[j] = None

    for i in range(n):
        if i and units.any():
            charge = np.abs(units) * c[i - 1] * carry * days[i]
            cash -= charge.sum()
            profit -= charge
            for j in np.flatnonzero(charge):
                book[j]["flow"] -= charge[j]
                book[j]["costs"] += charge[j]
        if i and due[i] and not ruined:
            worth = cash + float(units @ o[i])
            target = w[i - 1] * worth / o[i]
            # A change too small to matter is drift the next rebalance will meet.
            moves = [j for j in range(k) if abs(target[j] - units[j]) * o[i, j] > 1e-6 * worth or (not target[j] and units[j])]
            rebalances += bool(moves)
            for j in moves:
                if units[j] and target[j] and np.sign(target[j]) != np.sign(units[j]):
                    move(j, i, 0.0, o[i, j], "signal")
                move(j, i, float(target[j]), o[i, j], "signal")
        value = units * c[i]
        total = cash + float(value.sum())
        if total <= 0 and units.any():
            worth = max(total, 1.0)
            for j in np.flatnonzero(units):
                move(j, i, 0.0, c[i, j], "ruin")
            ruined, equity[i:] = True, max(cash, 0.0)
            break
        held[i] = bool(units.any())
        if held[i]:
            weight_held += np.abs(value) / total
            invested[i] = 100 * np.abs(value).sum() / total
        if i == n - 1:
            worth = total
            for j in np.flatnonzero(units):
                move(j, i, 0.0, c[i, j], "end")
            total = cash
        equity[i] = total
    trades.sort(key=lambda t: (t["exit_at"], t["entry_at"]))
    return dict(equity=equity, held=held, trades=trades, ruined=ruined, profit=profit, invested=invested,
                weight=weight_held / max(int(held.sum()), 1), traded=traded, rebalances=rebalances)


def _run_portfolio(
    data: Mapping[str, pd.DataFrame], strategy: Strategy, params: dict[str, Any], s: Settings, rebalance: str,
    benchmark: pd.DataFrame | None, split: str | None, tried: Sequence[Mapping[str, Any]], symbol: str, source: str,
    checked: bool,
) -> Result:
    if s.risk is not None:
        raise BacktestError("risk sizing is for one instrument; a portfolio's sizes are its weights")
    p = _panel(data)
    plan = _weights(strategy, p, params)
    if not plan["ready"].any():
        raise BacktestError("no bar has every input: get more history or a series that overlaps the bars")
    if not checked:
        _check_weights_look_ahead(strategy, p, params, plan)
    first = int(np.argmax(plan["ready"].to_numpy()))
    if len(p.index) - first < 3:
        raise BacktestError("fewer than 3 bars are left once every input has a value: get more history")
    p = Panel(*(getattr(p, k).iloc[first:] for k in OHLC))
    for key in ("weights", "regime"):
        if plan[key] is not None:
            plan[key] = plan[key].iloc[first:]
    sim = _simulate_portfolio(p, plan, s, rebalance)
    index, close = p.index, p.close
    years = max((index[-1] - index[0]).days / 365.25, 1e-9)
    equal = (close / close.iloc[0]).mean(axis=1)
    returns = close.pct_change()
    moved = returns.corr().to_numpy() if 2 <= len(p.symbols) <= MAX_CORRELATED and len(index) > MIN_RETURNS else []
    currencies = sorted({b.attrs.get("currency") for b in data.values()} - {"", None})
    sources = list(dict.fromkeys(b.attrs.get("source") for b in data.values() if b.attrs.get("source")))
    names = p.symbols
    attrs = {
        "symbol": (", ".join(names[:4]) + (f" +{len(names) - 4}" if len(names) > 4 else ""))[:64],
        "source": ", ".join(sources)[:200],
        "currencies": " and ".join(currencies) if len(currencies) > 1 else "",
        "widened": sum(b.attrs.get("widened", 0) for b in data.values()),
    }
    return _measure(
        pd.Series(sim["invested"], index=index), attrs, sim, plan, s, params=params, split=split, tried=tried,
        symbol=symbol, source=source,
        held_against=equal if benchmark is None else _rebase(benchmark, index),
        benchmark_name=_benchmark_name(benchmark),
        more={
            "rebalances": sim["rebalances"],
            # One side of the trading, against the average account.
            "turnover_pct": _r(100 * sim["traded"] / 2 / float(np.mean(sim["equity"])) / years, 1)
            if np.mean(sim["equity"]) > 0 else None,
        },
        holdings=[
            {
                "symbol": name,
                "weight_pct": _r(100 * sim["weight"][j], 1),
                "profit": _r(sim["profit"][j]),
                "return_pct": _r(100 * (close[name].iloc[-1] / close[name].iloc[0] - 1)),
                "volatility_pct": _r(100 * float(returns[name].std()) * math.sqrt((len(index) - 1) / years)),
                "trades": sum(t["symbol"] == name for t in sim["trades"]),
            }
            for j, name in enumerate(names)
        ],
        correlation=[[_r(x) for x in row] for row in moved],
        rebalance=rebalance,
    )


# ---------------------------------------------------------------- measures


def _r(x: float | None, digits: int = 2) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), digits) + 0.0


def _day(t: Any) -> str:
    t = pd.Timestamp(t)
    return t.strftime("%Y-%m-%d") if t == t.normalize() else t.strftime("%Y-%m-%d %H:%M UTC")


def _daily(eq: pd.Series) -> pd.Series:
    """Equity once per day, so an intraday run's ratios compare with a daily one's."""
    return eq if eq.index.tz is None else eq.groupby(eq.index.normalize()).last()


def _ratios(eq: pd.Series, first: float, risk_free_pct: float) -> dict[str, Any]:
    """Return, risk and drawdown of an equity curve that started at ``first``."""
    values = np.concatenate([[first], eq.to_numpy()])
    peak = np.maximum.accumulate(values)
    drawdown = values / peak - 1
    day = _daily(eq)
    years = max((day.index[-1] - day.index[0]).days / 365.25, 1e-9)
    total = values[-1] / first - 1
    out: dict[str, Any] = {
        "return_pct": _r(100 * total),
        # Under a quarter a year it is not; compounding it would only mislead.
        "cagr_pct": _r(100 * ((1 + total) ** (1 / years) - 1)) if years >= 0.25 and total > -1 else None,
        "max_drawdown_pct": _r(-100 * drawdown.min()),
        "volatility_pct": None, "sharpe": None, "sharpe_low": None, "sharpe_high": None, "sortino": None,
    }
    r = day.pct_change().dropna().to_numpy()
    if len(r) >= MIN_RETURNS and years > 0.05:
        per_year = len(r) / years
        excess = r - risk_free_pct / 100 / per_year
        sd = r.std(ddof=1)
        down = math.sqrt(float(np.mean(np.minimum(excess, 0) ** 2)))
        out["volatility_pct"] = _r(100 * sd * math.sqrt(per_year))
        if sd > 1e-12:
            sharpe = excess.mean() / sd * math.sqrt(per_year)
            spread = 1.96 * math.sqrt((1 + sharpe**2 / (2 * per_year)) / years)
            out.update(sharpe=_r(sharpe), sharpe_low=_r(sharpe - spread), sharpe_high=_r(sharpe + spread))
        if down > 1e-12:
            out["sortino"] = _r(excess.mean() / down * math.sqrt(per_year))
    return out


def _streak(wins: Sequence[bool], of: bool) -> int:
    return max((len(list(g)) for k, g in itertools.groupby(wins) if k is of), default=0)


def _trade_stats(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    pnl = np.array([t["pnl"] for t in trades])
    won, lost = pnl[pnl > 0], pnl[pnl <= 0]
    wins = [bool(p > 0) for p in pnl]
    out: dict[str, Any] = {
        "trades": len(trades),
        "win_rate_pct": _r(100 * len(won) / len(pnl)) if len(pnl) else None,
        "profit_factor": _r(won.sum() / -lost.sum()) if len(lost) and lost.sum() < 0 else None,
        "expectancy": _r(pnl.mean()) if len(pnl) else None,
        "gross_profit": _r(won.sum()),
        "gross_loss": _r(lost.sum()),
        "average_win": _r(won.mean()) if len(won) else None,
        "average_loss": _r(lost.mean()) if len(lost) else None,
        "largest_win": _r(won.max()) if len(won) else None,
        "largest_loss": _r(lost.min()) if len(lost) else None,
        "max_wins_in_a_row": _streak(wins, True),
        "max_losses_in_a_row": _streak(wins, False),
        "average_bars_held": _r(np.mean([t["exit_at"] - t["entry_at"] for t in trades]), 1) if len(trades) else None,
        "costs": _r(sum(t["costs"] for t in trades)),
    }
    for side in ("long", "short"):
        of = [t["pnl"] for t in trades if t["side"] == side]
        out[f"{side}_trades"] = len(of)
        out[f"{side}_win_rate_pct"] = _r(100 * sum(p > 0 for p in of) / len(of)) if of else None
        out[f"{side}_profit"] = _r(sum(of))
    return out


def _timeframe(index: pd.DatetimeIndex) -> str:
    gap = pd.Series(index).diff().median()
    if gap >= pd.Timedelta(days=25):
        return "1month"
    if gap >= pd.Timedelta(days=6):
        return "1week"
    if gap >= pd.Timedelta(hours=20):
        return "1day"
    minutes = int(gap.total_seconds() // 60)
    return f"{minutes // 60}hour" if minutes % 60 == 0 and minutes else f"{minutes}min"


def run(
    b: pd.DataFrame | Mapping[str, pd.DataFrame],
    strategy: Strategy,
    *,
    rebalance: str | None = None,
    benchmark: pd.DataFrame | None = None,
    params: Mapping[str, Any] | None = None,
    split: str | None = None,
    tried: Sequence[Mapping[str, Any]] = (),
    symbol: str = "",
    source: str = "",
    _checked: bool = False,
    **settings: Any,
) -> Result:
    """Backtest ``strategy`` on ``b``: one instrument's bars, or a dict of them
    by symbol for a portfolio, whose strategy takes a ``Panel`` and returns
    ``weights`` in place of ``signal``.

    ``rebalance`` (portfolio only) is when weights are traded back to target:
    ``month`` (the default), ``week``, ``quarter``, ``year``, ``bar``, or
    ``change`` for only when a target moves. ``benchmark`` is bars to compare
    with; the default is holding the instrument, or an equal split of them.

    ``split`` is a date the parameters were not chosen past: the result is also
    measured before and after it. ``tried`` is what ``sweep`` returned when the
    parameters came from one. The rest are ``Settings``.
    """
    params = dict(params or {})
    s = Settings(**settings)
    if isinstance(b, Mapping):
        return _run_portfolio(b, strategy, params, s, rebalance or "month", benchmark, split, tried, symbol, source, _checked)
    if rebalance is not None:
        raise BacktestError("rebalance is for a portfolio: pass a dict of bars by symbol")
    plan = _signal(strategy, b, params)
    if not plan["ready"].any():
        raise BacktestError("no bar has every input: get more history or a series that overlaps the bars")
    if not _checked:
        _check_look_ahead(strategy, b, params, plan)
    first = int(np.argmax(plan["ready"].to_numpy()))
    if len(b) - first < 3:
        raise BacktestError("fewer than 3 bars are left once every input has a value: get more history")
    # Measured from the first bar that could be decided on, both sides alike.
    b = b.iloc[first:]
    for key in ("signal", "stop", "target", "ready", "regime"):
        if plan[key] is not None:
            plan[key] = plan[key].iloc[first:]
    sim = _simulate(b, plan, s)
    return _measure(
        b["close"], b.attrs, sim, plan, s, params=params, split=split, tried=tried, symbol=symbol, source=source,
        held_against=_rebase(benchmark, b.index) if benchmark is not None else b["close"],
        benchmark_name=_benchmark_name(benchmark),
    )


def _benchmark_name(benchmark: pd.DataFrame | None) -> str | None:
    return None if benchmark is None else str(benchmark.attrs.get("symbol") or "the benchmark")


def _rebase(benchmark: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
    """The benchmark's closes on the run's bars, each no later than its bar."""
    if (benchmark.index.tz is None) != (index.tz is None):
        raise BacktestError("the benchmark's bars are daily and the run's are not, or the other way round")
    out = benchmark["close"].reindex(index, method="ffill")
    if out.isna().any():
        raise BacktestError(
            f"the benchmark starts on {_day(benchmark.index[0])}, after the run does ({_day(index[0])}): "
            "give it more history, or cut the bars to start with it"
        )
    return out


def _measure(
    third: pd.Series, attrs: Mapping[str, Any], sim: dict[str, Any], plan: dict[str, Any], s: Settings, *,
    params: Mapping[str, Any], split: str | None, tried: Sequence[Mapping[str, Any]], symbol: str, source: str,
    held_against: pd.Series, benchmark_name: str | None, more: Mapping[str, Any] | None = None, **portfolio: Any,
) -> Result:
    """A simulated run as its figures. ``third`` is the series drawn under the
    equity: the price, or a portfolio's invested share."""
    index = third.index
    equity = pd.Series(sim["equity"], index=index)
    benchmark = s.capital * held_against / held_against.iloc[0]
    trades = sim["trades"]

    ours = _ratios(equity, s.capital, s.risk_free_pct)
    theirs = _ratios(benchmark, s.capital, s.risk_free_pct)
    money = equity.to_numpy()
    peak = np.maximum.accumulate(np.concatenate([[s.capital], money]))[1:]
    under = pd.Series(money < peak - 1e-9)
    worst = float((peak - money).max())
    longest = 0
    since = None
    for t, is_under in zip(index, under):
        since = (since or t) if is_under else None
        longest = max(longest, (t - since).days if since is not None else 0)
    net = float(money[-1] - s.capital)
    metrics = {
        "net_profit": _r(net),
        **ours,
        "max_drawdown": _r(worst),
        "longest_drawdown_days": longest,
        "recovery_factor": _r(net / worst) if worst > 0 else None,
        **_trade_stats(trades),
        "time_in_market_pct": _r(100 * sim["held"].mean(), 1),
        **{f"benchmark_{k}": theirs[k] for k in ("return_pct", "cagr_pct", "sharpe", "max_drawdown_pct")},
        **(more or {}),
    }

    periods = []
    if split is not None:
        cut = pd.Timestamp(split)
        cut = cut.tz_localize("UTC") if index.tz is not None and cut.tz is None else cut
        at = int(index.searchsorted(cut))
        if at < 3 or len(index) - at < 3:
            raise BacktestError(f"split {split} leaves one side with fewer than 3 bars")
        for label, a, z in (("in_sample", 0, at), ("out_of_sample", at, len(index))):
            start = s.capital if a == 0 else float(money[a - 1])
            stats = _ratios(equity.iloc[a:z], start, s.risk_free_pct) if start > 0 else {}
            opened = [t for t in trades if a <= t["entry_at"] < z]
            periods.append(
                {
                    "label": label,
                    **{k: stats.get(k) for k in ("return_pct", "sharpe", "max_drawdown_pct")},
                    "trades": len(opened),
                    "profit_factor": _trade_stats(opened)["profit_factor"],
                }
            )

    regimes = _regimes(plan["regime"], equity, benchmark, s) if plan["regime"] is not None else []
    inputs = [{"kind": kind, "name": name} for kind, group in plan["inputs"].items() for name in group]
    return Result(
        symbol=symbol or attrs.get("symbol", ""),
        source=source or attrs.get("source", ""),
        timeframe=_timeframe(index),
        params={k: _plain(v) for k, v in params.items()},
        settings=s,
        equity=equity,
        benchmark=benchmark,
        price=third,
        trades=trades,
        metrics=metrics,
        inputs=inputs,
        warnings=_warnings(index, attrs, sim, metrics, s, split, tried, bool(portfolio)),
        split=split,
        periods=periods,
        regimes=regimes,
        tried=[dict(t) for t in tried],
        benchmark_name=benchmark_name,
        **portfolio,
    )


def _regimes(labels: pd.Series, equity: pd.Series, close: pd.Series, s: Settings) -> list[dict[str, Any]]:
    """The result under each label, a bar counted under the label known at the
    close before it."""
    prior = labels.shift(1)
    ours, theirs = equity.pct_change(), close.pct_change()
    names = [x for x in pd.unique(prior.dropna())]
    if len(names) > 8:
        raise BacktestError(f"regime has {len(names)} labels; 8 at most")
    per_year = len(equity) / max((equity.index[-1] - equity.index[0]).days / 365.25, 1e-9)
    out = []
    for name in names:
        r, m = ours[prior == name].dropna(), theirs[prior == name].dropna()
        enough = len(r) >= MIN_RETURNS and r.std() > 1e-12
        out.append(
            {
                "label": str(name),
                "time_pct": _r(100 * len(r) / max(len(equity) - 1, 1), 1),
                "return_pct": _r(100 * float(np.prod(1 + r) - 1)),
                "benchmark_return_pct": _r(100 * float(np.prod(1 + m) - 1)),
                "sharpe": _r(r.mean() / r.std() * math.sqrt(per_year)) if enough else None,
            }
        )
    return out


def _warnings(index: pd.DatetimeIndex, attrs: Mapping[str, Any], sim: dict[str, Any], m: dict[str, Any], s: Settings,
              split: str | None, tried: Sequence[Any], portfolio: bool) -> list[str]:
    out = []
    if sim["ruined"]:
        out.append("The account was wiped out before the end of the test.")
    # A portfolio's holdings are not separate bets, so their number says little.
    if m["trades"] < 30 and not portfolio:
        out.append(f"Only {m['trades']} trades: too few to tell skill from luck.")
    if m["sharpe_low"] is not None and m["sharpe_low"] <= 0 < m["sharpe"]:
        out.append("The Sharpe ratio's 95% range includes zero.")
    if (index[-1] - index[0]).days < 730:
        out.append("Less than two years of history: one market regime at most.")
    if len(tried) > 1 and split is None:
        out.append(f"{len(tried)} parameter sets were tried on the same data, with none held back to check the choice.")
    elif len(tried) > 1:
        out.append(f"The parameters are the pick of {len(tried)} sets; judge them by the out-of-sample part.")
    if sim.get("both_hit"):
        out.append(f"{sim['both_hit']} bars touched both stop and target; the stop was assumed to fill first.")
    if attrs.get("currencies"):
        out.append(f"Prices are in {attrs['currencies']} and are not converted, so exchange-rate moves are left out.")
    if attrs.get("widened"):
        out.append(f"{attrs['widened']} price bars opened or closed outside their own high and low and were widened to fit.")
    if s.fee_bps + s.slippage_bps == 0:
        out.append("Fees and slippage are set to zero.")
    return out


def sweep(
    b: pd.DataFrame | Mapping[str, pd.DataFrame], strategy: Strategy, grid: Mapping[str, Sequence[Any]], *, split: str, **settings: Any
) -> list[dict[str, Any]]:
    """Every combination in ``grid``, best in-sample Sharpe first. Choose by
    the in-sample figures alone; the out-of-sample ones are there to judge the
    choice, and picking by them uses them up."""
    names = list(grid)
    sets = [dict(zip(names, values)) for values in itertools.product(*grid.values())]
    if not 1 <= len(sets) <= MAX_SWEEP:
        raise BacktestError(f"{len(sets)} parameter sets; {MAX_SWEEP} at most")
    rows = []
    for params in sets:
        res = run(b, strategy, params=params, split=split, _checked=bool(rows), **settings)
        inside, outside = res.periods
        rows.append(
            {
                "params": res.params,
                "trades": inside["trades"],
                "in_sharpe": inside["sharpe"],
                "in_return_pct": inside["return_pct"],
                "in_max_drawdown_pct": inside["max_drawdown_pct"],
                "out_sharpe": outside["sharpe"],
                "out_return_pct": outside["return_pct"],
            }
        )
    return sorted(rows, key=lambda r: -math.inf if r["in_sharpe"] is None else r["in_sharpe"], reverse=True)


# ------------------------------------------------------------- the record


def _plain(v: Any) -> Any:
    v = v.item() if isinstance(v, np.generic) else v
    return v if isinstance(v, (int, float, str, bool)) or v is None else str(v)


def _epoch(t: Any) -> int:
    return int(pd.Timestamp(t).timestamp())


def _thin(equity: np.ndarray, keep: int) -> np.ndarray:
    """Positions to draw: evenly spread, plus each stretch's high and low, so
    the worst drawdown is on the chart however long the history."""
    n = len(equity)
    if n <= keep:
        return np.arange(n)
    edges = np.linspace(0, n, keep // 3 + 1).astype(int)
    at = {0, n - 1}
    for a, z in zip(edges[:-1], edges[1:]):
        part = equity[a:z]
        at |= {z - 1, a + int(part.argmin()), a + int(part.argmax())}
    return np.array(sorted(at))


def record(result: Result, *, name: str, rules: str, notes: str = "", file_path: str = "") -> dict[str, Any]:
    """``result`` as the Desk stores it. ``rules`` is the strategy in plain
    words: when it gets in, when it gets out, on what."""
    eq, bench, price = (x.to_numpy() for x in (result.equity, result.benchmark, result.price))
    index = result.equity.index
    at = _thin(eq, MAX_POINTS - 2)
    ends = result.equity.groupby([index.year, index.month]).last()
    starts = np.concatenate([[result.settings.capital], ends.to_numpy()[:-1]])
    kept = result.trades[-MAX_TRADES:]
    s = result.settings
    return {
        "name": name,
        "rules": rules,
        "notes": notes or None,
        "file_path": file_path or None,
        "symbol": result.symbol,
        "source": result.source,
        "timeframe": result.timeframe,
        "start": _day(index[0])[:10],
        "end": _day(index[-1])[:10],
        "bars": len(index),
        "params": result.params,
        "inputs": result.inputs,
        "settings": {
            "capital": s.capital, "exposure": s.exposure, "risk": s.risk, "fee_bps": s.fee_bps,
            "slippage_bps": s.slippage_bps, "financing_pct": s.financing_pct, "risk_free_pct": s.risk_free_pct,
        },
        "metrics": result.metrics,
        "split": result.split,
        "periods": result.periods,
        "regimes": result.regimes,
        "benchmark": result.benchmark_name,
        "holdings": result.holdings,
        "correlation": result.correlation,
        "rebalance": result.rebalance,
        "tried": result.tried[:MAX_SWEEP],
        "warnings": result.warnings,
        "points": [[_epoch(index[i]), _r(eq[i]), _r(bench[i]), _r(price[i], 6)] for i in at],
        "monthly": [
            [int(y), int(m), _r(100 * (v / a - 1)) if a > 0 else None]
            for (y, m), v, a in zip(ends.index, ends.to_numpy(), starts)
        ],
        "trades": [
            {
                **({"symbol": t["symbol"]} if "symbol" in t else {}),
                "side": t["side"],
                "entry_time": _epoch(index[t["entry_at"]]),
                "entry_price": _r(t["entry_price"], 6),
                "exit_time": _epoch(index[t["exit_at"]]),
                "exit_price": _r(t["exit_price"], 6),
                "units": _r(t["units"], 6),
                "pnl": _r(t["pnl"]),
                "return_pct": _r(t["return_pct"]),
                "reason": t["reason"],
            }
            for t in kept
        ],
    }


def publish(result: Result, *, name: str, rules: str, notes: str = "", file_path: str = "") -> None:
    """Save ``result`` to the user's Desk. Call it once per strategy worth
    keeping, from ExecuteCode or Bash; the call's result says whether it was
    saved."""
    from job_outbox import publish as send

    send(KIND, record(result, name=name, rules=rules, notes=notes, file_path=file_path))
