# SPEC-001: Economic calendar

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Give users one calendar, served by the app's own API and shown on the Desk page, of the central bank decisions and data releases they trade around: FOMC, BOE, ECB and BOJ decisions, and CPI, PCE, NFP and ADP releases.

### 2. Requirements

- The calendar covers eight event types: FOMC, BOE, ECB, BOJ, CPI, PCE, NFP, ADP.
- A user can see upcoming and recent events with date and time, and the previous, forecast and actual values where they exist.
- A user can filter by event type.

### 3. Existing Codebase Integration

**Reuse**

- `GET /api/v1/calendar/economic` in `src/server/app/calendar.py`, mounted by the finance pack (`src/packs/finance/pack.py`). It takes `from` and `to`, calls `FMPClient().get_economic_calendar` (`src/data_client/fmp/fmp_client.py`) and returns every row unfiltered and uncached. Nothing in the web app calls it today.
- `EconomicEvent` and `EconomicCalendarResponse` in `src/server/models/calendar.py`.
- The earnings route in the same file and its `EarningsCacheService`, as the pattern for a Redis cache.
- The Desk page in `web/packs/desk/` and its Forecasts tab, as the pattern for a new tab.
- The agent already reads this data through the `get_economic_calendar` tool in `plugins/langalpha_market_data/macro_mcp_server.py`. Its docstring is snapshot-locked; leave the tool as it is.

**Extend**

- `src/server/app/calendar.py` and `src/server/models/calendar.py`.
- `web/packs/desk/`: a Calendar tab and its API call.

**New**

- One classification module in the finance pack that maps a provider row (country and event name) to one of the eight event types.
- A route test for `src/server/app/calendar.py`; none exists.

**Considerations**

- The route belongs to finance and the tab to desk. Desk already depends on finance's live prices, so this adds no new direction of dependency. The tab must render an empty state when the route returns nothing (FMP not configured).
- The dashboard's TradingView economic widgets are separate embeds and stay.

### 4. Scope

- Add an optional `category` field to `EconomicEvent` with the values `fomc`, `boe`, `ecb`, `boj`, `cpi`, `pce`, `nfp`, `adp`, or null for any other row. Existing callers are unaffected.
- Add optional query parameters to the economic route: `events` (a comma-separated list of the eight keys) and `impact`. With neither, the response is as today plus the new field.
- Classify by a small table of country plus event-name patterns. CPI covers the US, the UK, the euro area and Japan; PCE, NFP and ADP are US releases; each bank's row is its rate decision.
- Cache the provider read in Redis the way the earnings route does.
- Add a Calendar tab to the Desk page: events for the next 14 days and the past 7, grouped by day in the user's time zone, with a filter chip per event type, and previous, forecast and actual values.

### 5. Out of Scope

- Central bank officials and speeches (SPEC-002).
- Alerts, digests and schedules (SPEC-003).
- A new agent tool, or any change to the locked macro tool docstrings.
- A second data provider. If FMP lacks an event type, record it in the progress tracker and stop for a decision.
- Changing or removing the TradingView widgets.

### 6. Dependencies

- Prerequisite SPECs: none.
- Existing: an FMP key on the deployment, the finance and desk packs enabled.
- Depended on by: SPEC-003 (calendar digests).

### 7. Implementation Tasks

1. Call the live FMP economic calendar for a three-month range and save the rows for the eight event types as a test fixture. Note the exact country and event names FMP uses, and confirm all eight appear.
2. Write the classification table and its function from those names.
3. Add `category` to the model, the two query parameters and the filter to the route.
4. Add the Redis cache, following `EarningsCacheService`.
5. Add the Desk Calendar tab, its API client and translations, following the Forecasts tab.
6. Check the tab in the running app against live data, including the empty state.
7. Write the tests below.

### 8. Testing

- Unit: the classifier against the saved fixture, including rows that must stay unclassified (for example a regional CPI row that is not one of the four headline prints).
- Unit: the route with a stubbed FMP client: default response, `events` filter, `impact` filter, empty provider.
- Web: the Calendar tab renders grouped days, filters by chip and shows the empty state.
- Regression: `tests/unit/mcp_servers/test_mcp_macro.py`, `tests/unit/data_client/test_fmp_client.py`, the docstring lock test, and the desk pack tests with `LANGALPHA_TEST_PACK_ROOTS=packs LANGALPHA_TEST_PACKS=finance,desk`.

### 9. Acceptance Criteria

- `GET /api/v1/calendar/economic?events=fomc,cpi` returns only those rows, each with its `category`.
- A call with no new parameters returns the same rows as before, each with a `category` or null.
- The Desk Calendar tab shows the eight event types from live data and filters them.
- The macro tool docstring lock is unchanged.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/001-economic-calendar`
- Base branch: latest `master`
- Suggested commit message: `Economic calendar: classify central bank and data events, add the Desk Calendar tab`
