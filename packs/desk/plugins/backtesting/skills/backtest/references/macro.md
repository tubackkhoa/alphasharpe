# Macro series: where from, and when each was known

`lag_days` counts from the date a value carries to the day it was published. When unsure take the longer: a lag too long costs a little, one too short invents an edge.

## FRED (`fred("ID")`, no key)

US and some world series. Monthly and quarterly ones are dated by the **first day of the period they cover**, weeks before release.

| Series | IDs | `lag_days` |
|---|---|---|
| Unemployment, payrolls | `UNRATE`, `PAYEMS` | 38 |
| CPI, core CPI | `CPIAUCSL`, `CPILFESL` | 45 |
| Retail sales | `RSAFS` | 47 |
| Industrial production | `INDPRO` | 48 |
| PCE, core PCE | `PCEPI`, `PCEPILFE` | 62 |
| M2 | `M2SL` | 58 |
| Real GDP (quarterly) | `GDPC1` | 120 |
| Initial claims (dated by the week's last day) | `ICSA` | 6 |
| Fed balance sheet (weekly) | `WALCL` | 1 |
| Chicago Fed financial conditions (weekly) | `NFCI` | 6 |
| Treasury yields, curve, breakevens, real yields (daily) | `DGS2`, `DGS10`, `T10Y2Y`, `T10YIE`, `DFII10` | 1 |
| Credit spreads (daily) | `BAMLH0A0HYM2`, `BAMLC0A0CM` | 2 |
| Fed funds target (daily) | `DFEDTARU`, `DFEDTARL` | 0 |

A release delayed by a government shutdown came later than these lags. FRED serves the figures **as revised to today**: payrolls, GDP and industrial production were first printed with other numbers, so a rule that turns on small moves in them is flattered. Say so in the reply when the signal uses one. CPI not seasonally adjusted (`CPIAUCNS`), unemployment and market series are barely revised.

## Goldman Marquee (`tools.gs_marquee`, where connected)

Read with `query_dataset` as the `goldman-marquee` skill says, then `series(rows, "metricValue")` or the set's own value field. Filter to one key first; `series` refuses two rows for one date.

- `RAI` (risk appetite), `FCI` (financial conditions), `EQUITY_RISK_BAROMETER_V1_STANDARD`, `MAP` (data surprises), daily: `lag_days=1`.
- `CAI` (growth nowcast) is monthly and re-estimated as data arrives: `lag_days=45`, and its history is not what was published at the time.
- `GSDEER_GSFEER` (FX fair value) and the forecast sets: use the publication date where the rows carry one, else `lag_days=35`.

## Market prices as macro inputs

`^VIX`, `^TNX` (10-year yield), `DX-Y.NYB` (dollar index), `CL=F`, `HG=F`, `^MOVE` through Yahoo: `bars(...).close` with `lag_days=0`. Nothing to revise and no release to date, so prefer them where they say the same thing. For an instrument whose day closes before New York's, use 1.

## Calendar events

Dates for `near` must have been public in advance. FOMC, CPI and payrolls dates are; an unscheduled cut is not.
