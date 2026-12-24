---
name: goldman-marquee
description: "Goldman Sachs Marquee data read in code: GIR forecasts (GDP, inflation, policy rates, FX, gold and XAUUSD, oil, gas, metals) and their revisions, GS indicators (Financial Conditions Index, Risk Appetite Indicator, Current Activity Indicator, MAP data surprises, Equity Risk Barometer, GSDEER/GSFEER FX fair value, fund positioning), GS FX spot and forwards, swap, swaption and cross-currency curves, GS baskets, and Goldman's view of single stocks (analyst rating, Conviction List, factor percentiles, M&A rank, thematic betas, ESG), implied volatility for indices, large US stocks, FX and WTI. Read it when building or checking a trade idea. Triggers on Goldman, GS, GIR or Marquee, GS forecasts, what Goldman rates a stock, financial conditions, risk appetite, activity nowcast, FX fair value."
---

# Goldman Sachs Marquee

Marquee is reached through the `gs_marquee` server, always from code. A dataset read can return thousands of rows. Keep them in the sandbox: load them into pandas there, and print only the numbers the answer uses. The model should never see a raw read.

Marquee holds macro, FX, rates, commodities, GS baskets and Goldman's research on single stocks for this deployment. Take company financials, and stock prices by default, from the built-in market data servers.

## Find, check, read, reduce

```python
import pandas as pd
from tools.gs_marquee import search_datasets, describe_dataset, query_dataset, resolve_assets

# 1. Find (skip when the map below names the dataset). Only entitled sets come back.
for d in search_datasets(query="financial conditions")["data"]:
    print(d["dataset_id"], "|", d["name"], "|", d["dimensions"], d["measures"])

# 2. Check its keys and the values they take before filtering on them.
meta = describe_dataset(dataset_id="FCI", coverage_limit=60)
print(meta["dimensions"], meta["latest"], sorted(c["geographyId"] for c in meta["data"]))

# 3. Read a range, or latest=True for the newest row of each key.
res = query_dataset(dataset_id="FCI", where={"geographyId": ["US", "EAagg", "CN"]},
                    start="2025-01-01", fields=["fci"])
if "error" in res:
    raise SystemExit(f'{res["error"]}: {res["detail"]}')  # auth_failed: say so, never substitute silently
df = pd.DataFrame(res["data"])
assert not res.get("truncated"), "narrow the window or the filter"

# 4. Reduce: a few lines that carry the answer.
wide = df.pivot(index="date", columns="geographyId", values="fci")
print("level", wide.iloc[-1].round(2).to_dict(), "| 1m change", (wide.iloc[-1] - wide.iloc[-22]).round(2).to_dict())
```

- FX, rates, commodity and basket sets filter on `assetId`, Marquee's own id. `resolve_assets(identifiers=["EURUSD", "XAUUSD"])` maps Bloomberg ids to it, and every read adds `bbid` beside each `assetId`.
- A key is every dimension of the set, horizons included. Filter them in `where` (`"forecastPeriod": ["3m", "6m", "12m"]`): a forecast set carries about 40 horizons a day, so a year of one asset unfiltered passes the 5,000-row cap.
- Save a frame you will reuse to the workspace (`df.to_parquet(...)`) and read it back, instead of reading it from Marquee again.
- Aggregates end in `agg`: the euro area is `EAagg`, the world `GLagg`. A filter value the set lacks returns no rows rather than an error, so check the values `describe_dataset` lists first.
- Third-party index members (S&P, MSCI) are refused; `get_basket_constituents` serves GS baskets and indices.
- Units are in `describe_dataset(...)["fields"]`. Read them before quoting a level: swap `rate` is a decimal (0.032 is 3.2%).

## Which dataset answers what

Checked against this deployment's app on 2026-12-24. `search_datasets` shows what is readable today.

| Question | Dataset | Filter | Value |
|---|---|---|---|
| GS forecast for GDP, inflation, policy and bond rates | `ECONOMIC_FORECASTS_V2_STANDARD` | `geographyId`, `metricName` (`gdp`, `core_pce`, `core_cpi`, `10_year_interest_rate`, ...) | `forecastValue` |
| GS FX forecasts | `FXFORECASTS` | `assetId` of a `USDxxx` cross; `relativePeriod` 3m/6m/12m | `fxForecast` |
| GS commodity forecasts: gold `GC`, WTI `CL`, Brent `CO`, gasoline `XB`, heating oil `HO`, US gas `NG`, TTF `QTTA`, JKM `BGLA`, copper `LP`, aluminium `LA`, nickel `LN`, iron ore | `COMMODITIESRESEARCHFORECASTS` | `bbid` (iron ore by `assetId`), `forecastType` `spot`; `forecastPeriod` 3m/6m/12m, months, quarters, years | `forecastValue` |
| FX fair value | `GSDEER_GSFEER` | `assetId` of a `USDxxx` cross | `gsdeer`, `gsfeer` |
| Financial conditions, and what drives them | `FCI` | `geographyId` | `fci`, `realFCI`, `*Contribution` |
| Risk appetite, by factor | `RAI` | `geographyId` `GLagg`; `metricName` `rai_headline`, `rai_equities`, `rai_fx_gold`, ... | `metricValue` |
| Growth nowcast (monthly) | `CAI` | `geographyId`; `metricName` `CAI_HEADLINE` or a sector contribution | `metricValue` |
| Data surprises | `MAP` | `geographyId`; `metricName` `map`, `map_21d_ma`, `map_sector_*` | `metricValue` |
| Equity drawdown risk | `EQUITY_RISK_BAROMETER_V1_STANDARD` | `geographyId`; `metricName` `erb_headline` or `erb_component_*` | `metricValue` |
| Bond fund positioning | `RATES_INDICATORS_V1_STANDARD` | `geographyId` `US`; `metricName` `fund_positioning_indicator`, ... | `metricValue` |
| FX spot: 183 crosses of USD, EUR and JPY, Asian and other emerging currencies included; no XAU | `FXSPOT` | `bbid` | `spot` |
| FX forward points | `FXFORWARDPOINTS_STANDARD` | `assetId` (EURUSD, USDJPY and their inverses) | `forwardPoint` |
| Swap curves, cross-currency basis, swaption vol | `SWAPRATES_STANDARD`, `IR_XC2`, `IR_SWAPTION_VOLS_V1_STANDARD` | `assetId` (`describe_dataset` lists the curves), `tenor` | `rate`, `basis`, `impliedNormalVolatility` |
| Goldman's rating of a stock, with percentiles and M&A rank | `get_stock_ratings(stocks=[...])`; daily history in `RATINGS_CL` | `bbid` | `rating`, `convictionList` |
| A stock's sensitivity to GS themes | `THEMATIC_FACTOR_BETAS_V2_STANDARD` | `bbid`; about 300 baskets a day, `basketBbid` names each | `beta` |
| A stock's ESG metrics (updated every few months: read a year by `start`, since `latest=True` looks back only weeks and returns nothing) | `ESG_DETAILED_METRICS` | `bbid`; `metricName` | `value`, unit in `valueUnit` |
| Index valuation: P/E, P/B, EPS, ROE, dividend yield | `EQUITY_INDEX_FUNDAMENTALS` | `bbid` (`SPX`, `MXCH`, ...); `metric`, `period` `1y`, `periodDirection` `forward` or `trailing` | `value` |
| The same for a GS basket | `BASKET_FUNDAMENTALS` | `bbid` of the basket; `metric`, `period`, `periodDirection` | `value` |
| Implied volatility by strike and tenor: 25 indices and ETFs; 49 large US stocks | `EDRVOL_PERCENT_BASELINE`; `EDRVOL_PERCENT_STOCK_BASELINE` | `bbid`, `tenor`, `relativeStrike` (1.0 is at the money), `strikeReference` `forward` (stocks also `spot`) | `impliedVolatility`, a decimal |
| Fair volatility of a variance swap, 10 indices | `EDRVS_INDEX_STANDARD` | `bbid`, `tenor` | `fairVolatility`, in points |
| At-the-money FX volatility: EURUSD, USDJPY, AUDUSD | `FXIMPLIEDVOL_STANDARD` | `bbid`, `tenor` | `impliedVolatility` |
| At-the-money WTI volatility by contract | `COMMODVOL_SHORT` | `bbid` `CL1 Comdty`, `contract` | `impliedVolatility` |
| Daily closes and volume of stocks and indices worldwide (LSEG) | `TREOD` | `bbid` | `adjustedClosePrice`, `adjustedVolume` |
| Economic mood on social media | `GS_SOCIAL_MEDIA_ECONOMIC_SENTIMENT_INDEX_V1_STANDARD` | `geographyId` | `metricValue` |
| Cross-Strait (Taiwan) risk | `CROSS_STRAIT_RISK_BAROMETER_V1_STANDARD` | `geographyId` `TW` | `metricValue` |
| GS thematic and flagship baskets | `GSCB_FLAGSHIP`, `CUSTOM_BASKETS_LEVELS`; members via `get_basket_constituents` | `assetId` | `closePrice` |

## Goldman on a stock

```python
from tools.gs_marquee import get_stock_ratings
res = get_stock_ratings(stocks=["NVDA US", "SAP GY", "7203 JT"])
for s in res["data"]:
    print(s["bbid"], s["rating"], s["conviction_list"], "| was", s["previous_rating"], "until", s["rating_changed"], "| integrated", s["integrated"])
print("no listing for", res["unresolved"])
```

- A null `rating` means Goldman does not cover the stock: say that, never "Neutral".
- Percentiles compare a stock with Goldman's Americas coverage, so they are null outside the US and Canada. `integrated` is the average of growth, returns and cheapness; a higher `multiple` is a more expensive stock.
- Price targets, estimates and factor risk models are not in this app's entitlement.

## Backing a trade idea

Test an idea against Goldman's view, then size its risk from what options price in. For a stock with a volatility surface:

```python
import numpy as np, pandas as pd
from tools.gs_marquee import get_stock_ratings, query_dataset

stock, tenor, months = "AAPL UW", "3m", 3
view = get_stock_ratings(stocks=[stock])["data"][0]
vol = pd.DataFrame(query_dataset(dataset_id="EDRVOL_PERCENT_STOCK_BASELINE", start="2024-12-24",
    where={"bbid": stock, "tenor": tenor, "relativeStrike": [0.9, 1.0, 1.1], "strikeReference": "forward"})["data"])
px = pd.DataFrame(query_dataset(dataset_id="TREOD", where={"bbid": stock}, start="2024-12-24",
    fields=["adjustedClosePrice"])["data"]).set_index("date")["adjustedClosePrice"]
iv = vol.pivot(index="date", columns="relativeStrike", values="impliedVolatility")
now = iv.iloc[-1]
realized = np.log(px).diff().tail(63).std() * np.sqrt(252)
move = now[1.0] * np.sqrt(months / 12)
print(view["rating"], view["previous_rating"], view["rating_changed"], view["integrated"])
print(f"close {px.iloc[-1]:.2f} on {px.index[-1]} | ATM vol {now[1.0]:.1%}, percentile {(iv[1.0] < now[1.0]).mean():.0%}, realized {realized:.1%}")
print(f"skew 90-110 {now[0.9] - now[1.1]:.1%} | one-sigma {tenor} range {px.iloc[-1]*(1-move):.0f} to {px.iloc[-1]*(1+move):.0f}")
```

- State the direction, horizon, entry, target, stop and what would prove the idea wrong. A target outside the one-sigma range, or a stop well inside it, needs a reason.
- Volatility alone gives no edge. Without drift, the odds of reaching the target before the stop are about stop distance / (stop distance + target distance), a further target is always less likely than a nearer one, and the expected value is about zero before costs. A simulation that says otherwise has a bug: fix it or leave the odds out. Any edge has to come from the reasons for the idea.
- One run of the recipe is enough for a short idea. Go further (backtests of Goldman's forecasts, macro sets) only when the user asks for depth.
- High implied volatility for its own history favours spreads over buying options outright; low favours the reverse.
- For macro and FX, compare a Goldman forecast with the forward, not with spot, and check fair value, `FCI` and `RAI` for the backdrop.
- The idea is yours, built on Goldman's data: never present it as a Goldman recommendation. Nothing on this server places an order.

## Gold and other commodities

Goldman gives the forecast and how it moved; the spot price and positioning come from the platform's own servers. Gold is `GC` here, whether the user says gold, XAU or XAUUSD:

```python
import pandas as pd
from tools.gs_marquee import query_dataset
from tools.yf_price import get_stock_history
from tools.cot import get_cot_positioning

fc = pd.DataFrame(query_dataset(dataset_id="COMMODITIESRESEARCHFORECASTS", start="2026-01-01",
    where={"bbid": "GC", "forecastType": "spot", "forecastPeriod": ["3m", "6m", "12m"]})["data"])
path = fc.pivot(index="date", columns="forecastPeriod", values="forecastValue")[["3m", "6m", "12m"]]
revisions = path["12m"][path["12m"].diff().fillna(0) != 0]
spot = get_stock_history(ticker="GC=F", period="1mo")["data"][-1]
gvol = pd.DataFrame(query_dataset(dataset_id="EDRVOL_PERCENT_BASELINE", start="2024-12-24",
    where={"bbid": "GLD UP", "tenor": "3m", "relativeStrike": 1.0})["data"]).set_index("date")["impliedVolatility"]
cot = get_cot_positioning(market="gold")
print("future", round(spot["close"], 1), spot["date"], "| GS", path.index[-1], (path.iloc[-1]).to_dict())
print("upside", (path.iloc[-1] / spot["close"] - 1).map("{:+.1%}".format).to_dict())
print("12m forecast revised", revisions.tail(4).to_dict())
print(f"GLD 3m vol {gvol.iloc[-1]:.1%}, percentile {(gvol < gvol.iloc[-1]).mean():.0%} | speculators", cot["as_of"], cot["summary"])
```

- Marquee has no XAUUSD price for this app. `GC=F` is the front future, usually a little above spot: give a level its venue.
- Direction of revisions often says more than the forecast: report the last two or three with their dates.
- Volatility: gold through `GLD UP`, WTI in `COMMODVOL_SHORT`. Other backdrop: `RAI` `rai_fx_gold`, miners' baskets such as `GSXEMINE`.
- Only the commodities in the table above are still updated. `describe_dataset` also lists silver, zinc, grains, cattle, softs and the GSCI and BCOM indices, whose forecasts stopped between 2022 and 2024: say Goldman has no current one, and never quote the last.

## Traps

- Meta is still `FB UW` in the stock volatility set, and stocks outside its 49 return no rows.

- A date range over a set with many keys fills the row cap: filter `metric`, `period` and `periodDirection` in the fundamentals sets.

- GIR quotes FX forecasts and fair values against the dollar: `USDEUR` is 1/EURUSD and `USDGBP` is 1/GBPUSD. Invert them before comparing with spot quoted the other way.
- The forecast sets mix horizons (`3m`, `12m`), calendar months (`2027M3`), quarters and years in one column. Pick one family, and state which one you used.
- Monthly sets (`CAI`, `ECONOMIC_FORECASTS_V2_STANDARD`) date each row by its period. A read through today ends at the last published month, so print the `date` beside the value.
- A forecast is GIR's view, not data: label it as Goldman's, with its date.

## Goldman's own framing

`search_research_widgets(query="gold")` returns the questions Goldman's analysts chart, each with the datasets behind it. Use it to find a lens or a dataset, never as a source of numbers:

```python
from tools.gs_marquee import search_research_widgets
for w in search_research_widgets(query="gold")["data"]:
    print(w["widget_id"], "|", w["title"], "|", w["datasets"])
```

## Goldman's published content

`list_research_content(from_date, to_date)` reads Goldman's published content from Content Services (GS Publishing), a separate entitlement from the datasets. Where the app lacks it, every call is `auth_failed` saying so: say that once and answer from the datasets. Records come back as Goldman sends them, so look at one record's keys before relying on a field, and keep the text in code:

```python
from tools.gs_marquee import list_research_content

res = list_research_content(from_date="2026-12-08", to_date="2026-12-15", limit=20)
if "error" in res:
    print(res["error"], res["detail"])          # not entitled: no content to cite
elif res["data"]:
    print(sorted(res["data"][0]))               # the fields, before reading any
```

## Citing

Give the source as Goldman Sachs Marquee, then the dataset name and its latest date: "GIR Commodities Research Forecasts (Marquee), 2026-12-15".
