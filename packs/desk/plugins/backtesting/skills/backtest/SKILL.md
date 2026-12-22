---
name: backtest
description: "Testing a trading rule on past prices: technical indicators, macro data (FRED, Goldman Marquee, rates, VIX) or both together, on one instrument or a whole portfolio: stocks, ETFs, indices, FX, metals, futures, crypto. Fees, stops, rebalancing, no look-ahead, out-of-sample split, parameter sweeps, and a report on the user's Desk with equity, drawdown, Sharpe and trades. Triggers on backtest, would this strategy have worked, test this signal or rule, how would my portfolio or this allocation have done, rotation or rebalancing rules, Sharpe or drawdown of a strategy, optimise parameters, a TradingView chart export or Pine strategy to test."
---

# Backtest

The engine is `.agents/skills/backtest/scripts/backtest.py`. Use it rather than a loop or a library of your own: it fills at the next bar's open, charges costs, refuses a strategy that reads later bars, and its result is what the user's Desk draws. One instrument, long, short or flat, or a portfolio of up to 40 sharing one account.

```python
import sys; sys.path.insert(0, ".agents/skills/backtest/scripts")
import numpy as np
from backtest import bars, fred, as_of, run, sweep, publish
from chartkit import ta
from tools.yf_price import get_stock_history

spy = bars(get_stock_history("SPY", period="max", interval="1d")).loc["2005":]
vix = bars(get_stock_history("^VIX", period="max", interval="1d")).close
unrate = fred("UNRATE")                       # dated by the month it covers

def strategy(b, fast=50, slow=200, calm=30):
    up, base = ta.sma(b.close, fast), ta.sma(b.close, slow)
    fear = as_of(vix, b.index, lag_days=0)    # a market close, known that day
    jobs = as_of(unrate, b.index, lag_days=38)  # released in the following month
    jobs_avg = as_of(unrate.rolling(12).mean(), b.index, lag_days=38)
    return {
        "signal": np.where((up > base) & (fear < calm) & (jobs < jobs_avg), 1, 0),
        "stop": 3 * ta.atr(b, 14),
        "technical": {f"SMA {fast}": up, f"SMA {slow}": base},
        "macro": {"VIX": fear, "US unemployment": jobs, "US unemployment, 12-month average": jobs_avg},
        "regime": np.where(jobs < jobs_avg, "jobs improving", "jobs worsening"),
    }

settings = dict(fee_bps=1, slippage_bps=2)
rows = sweep(spy, strategy, {"fast": [20, 50, 100], "slow": [150, 200]}, split="2018-01-01", **settings)
best = run(spy, strategy, params=rows[0]["params"], split="2018-01-01", tried=rows, **settings)
print(best)
publish(best, name="SPY trend with a macro filter",
        rules="Long SPY while its fast average is above the slow one, the VIX closed under 30 and unemployment is below its 12-month average. Flat otherwise. Stop 3 ATR under entry.")
```

## The strategy

`strategy(bars, **params)` returns a dict:

- `signal`: 1 long, -1 short, 0 flat, decided on each bar's close. `hold(enter, leave, index=b.index)` turns entry and exit conditions into one.
- `technical` and `macro`: every series the signal reads, by the name the user will see. At least one is required, both are normal. The test starts at the first bar where all have a value.
- `stop`, `target`: a distance in price from the fill, not a level. Optional. After either one closes a trade, the same side is not taken again until the signal changes.
- `regime`: a label per bar, 8 at most. The result is split by it, which shows whether an edge lives in one macro regime only.

Compute everything inside the function from the bars it is given: the engine calls it again on shorter histories and stops with `LookAheadError` if a past signal moves. It cannot see inside a macro series, so its dates are yours to get right.

## A portfolio

Pass `run` a dict of bars by symbol. The strategy then takes a panel (`p.close`, `p.open`, `p.high`, `p.low`: frames with a column per symbol, and `p.bars("SPY")` for one instrument) and returns `weights` instead of `signal`:

```python
symbols = ["SPY", "TLT", "GLD"]
data = {s: bars(get_stock_history(s, period="max", interval="1d")) for s in symbols}

def fixed(p):                      # holdings as they are
    return {"weights": {"SPY": 0.6, "TLT": 0.3, "GLD": 0.1}}

def rotate(p, n=126, calm=30):     # the strongest one, in cash while the VIX is high
    gain = p.close / p.close.shift(n) - 1
    fear = as_of(vix, p.index, lag_days=0)
    w = (gain.rank(axis=1, ascending=False) == 1).astype(float).mul(fear < calm, axis=0)
    return {"weights": w, "technical": {f"{n}-day momentum": gain}, "macro": {"VIX": fear}}

held = run(data, fixed, rebalance="month", benchmark=data["SPY"])
print(held)
print(run(data, rotate, rebalance="month", benchmark=data["SPY"]))
```

- Weights are shares of the account, negative for a short. What they leave out stays in cash. Together they may not pass `exposure`.
- `rebalance` is `month` (default), `week`, `quarter`, `year`, `bar`, or `change` (only when a target moves). Between rebalances the weights drift.
- The same rule on many markets: `p.each(lambda c: ta.sma(c, 50))` computes an indicator per column; divide each signal by the number of markets.
- There are no stops or risk sizing here; express them as weights, or test the instruments one by one.
- The test runs on the days every instrument traded, so the youngest one sets the start. Say so when it cuts the history short, and offer the test without it.
- **The user's own portfolio**: take the holdings from the connected brokerage, else `.agents/user/profile/portfolio.json`, price them, and use today's market-value weights. Today's holdings were picked knowing how the past went, so a good result says how this mix would have ridden, not that the picks were skilled. Say that. The same goes for any list of stocks chosen today.
- `benchmark=` takes bars to compare with. Without it a portfolio is compared with an equal split of its instruments, held.

## Macro series

`as_of(values, b.index, lag_days=...)` puts each value on the first bar that closes after it was published. Read `references/macro.md` for where to get each series and its lag before using one.

- `near(b.index, dates, before=1, after=0)` marks the bars around scheduled events (FOMC, CPI), to stand aside or to trade them.
- A monthly series gives few independent observations however many daily bars there are: 15 years of a recession signal is two or three events. Say how many times it switched.

## Price data

- **Yahoo** (`tools.yf_price`) covers stocks, ETFs, indices, futures (`GC=F`), FX (`EURUSD=X`) and crypto, daily for decades. Intraday reaches back weeks (1 minute) to about two years (1 hour).
- **TradingView**: it has no data API and its terms bar scraping, so never fetch from it. The user exports the chart from TradingView's own menu and uploads the CSV; `tradingview_csv(path, symbol="XAUUSD")` reads it. Indicators plotted on the chart come along as columns, lower-cased, so a Pine indicator can be tested as drawn. The export holds only the bars loaded on the chart.
- Any other tool's rows, or a user's CSV, go through `bars(rows, symbol=..., source=...)`: open, high, low, close and a date or time.

Dividend-adjusted prices are right for returns, but old levels are not the ones that traded, so a rule on absolute prices needs raw ones.

## Settings of `run` and `sweep`

`capital=100_000`, `exposure=1.0` (share of equity per trade, above 1 is leverage), `risk=None` (share of equity lost at the stop; needs `stop`), `fee_bps=1`, `slippage_bps=2` (each side), `financing_pct=0` (yearly, on the value held: set it for FX, CFDs and leverage), `risk_free_pct=0`. Raise the costs for thin markets and intraday rules, and say what you used.

## Telling the user

- Lead with whether it beat what it is compared with after costs, in return and in drawdown, then the Sharpe with its range. A range that includes zero is not an edge.
- Pass on every warning the result prints.
- Choose parameters on the in-sample part only, prefer a set whose neighbours also work, and report the out-of-sample figures as they are, a failure as plainly as a success. Changing the rule after seeing them turns them into in-sample ones; say so.
- `publish` saves the run to the user's Desk, Backtests tab, with charts and every trade. Publish the final version once, not each attempt, and give the user the numbers that decide it in the reply.
