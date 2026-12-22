# Desk pack: the trader's board of open plans

Every trade plan the agent writes with entries, stops and targets is recorded
here in structure through the `TrackPlan` tool, and shown on the Desk page
(`/desk`) against the live price until its window closes. A newer plan on the
same market replaces the open one.

- **Server** (`packs/desk/`): the `desk_plans` table (migrations `0001`,
  `0002`; `0003` adds forecast memory and `0004` the central bank watch and `0005` backtests, below), routes under `/api/v1/desk/*`, the `TrackPlan` tool and its routing
  line. `plans.py` refuses levels that contradict their own side and computes
  every R from the middle of the entry zone.
- **Web** (`web/packs/desk/`): the Desk page, a card under each `TrackPlan`
  call in the chat, and the trader wording of the composer placeholder.
- **Live prices** come from the market-data snapshot route by `quote_symbol`,
  which must quote the plan's own venue. A plan without one shows its levels
  with no price, never another market's.
- **What a state means**: the Desk sees prices, not fills. `reference_price`,
  the price the plan was written at, tells an entry the price has yet to reach
  from one it has passed (`web/packs/desk/levels.ts`).

## Forecast memory

For a recurring event (a data release, an earnings print, a rate decision) the
agent keeps what the last one taught and scores its own calls. It follows
ReFoRM (Lee et al., ICAIF 2026, "From Hindsight to Foresight"), whose finding
is that the structure of a past event helps the next forecast only when each
remembered link is rechecked against current evidence, and that a past answer
carried forward does not help at all.

- **Reasoning maps** (`desk_reasoning_maps`): per event, its factors, the
  links between them, when each link holds or fails, and its source. A map has
  no field for an outcome or a probability.
- **Forecasts** (`desk_forecasts`): the options and their probabilities, the
  status the agent gave each recalled link (`preserved`, `reversed`,
  `contradicted`, `unverified`), and once resolved the outcome and Brier score
  (mean squared error over the options, 0 best).
- **The `event-forecast` skill** (`plugins/desk_forecasting/`) carries the
  procedure and unlocks three tools, hidden until it loads:
  `RecallEventMemory` (up to three maps of the series, with no past answers),
  `RecordForecast`, and `RecordOutcome` (scores the forecast and stores the
  event's map).
- **Refusals** (`forecasts.py`): probabilities that do not sum to 1; a top
  option above 0.50 when the evidence gives direction but no size, or above
  0.45 when it gives neither (0.65 and 0.55 with two options); a map whose
  links name factors it does not define.
- **Web**: the Desk's Forecasts tab shows the record against an even guess,
  the calls waiting for a result, the scored ones, and what is remembered per
  series, where a person can delete any of it.

Memory matches a series by its exact name (case and spacing aside), as the
paper matches by event family and metric.

## Central bank watch

The user follows officials of the Fed, the Bank of England, the ECB and the
Bank of Japan, or a whole bank, on the Desk's Central banks tab, and the agent
records what they said there.

- **Roster** (`officials.json`, read by `officials.py`): each policy committee
  as the banks' own pages listed it on the `compiled` date, with each
  official's role, vote by year (the Fed's rotation) or for every year, and
  speeches page. X handles are the banks' own accounts: none of these
  officials has a personal one linked from their bank. Recompile it when a
  seat or the Fed's rotation changes; a year the file does not cover shows no
  voter marks and the agent says so.
- **Tables** (migration `0004`): `desk_official_follows`, an official's key or
  a bank's per user; `desk_official_items`, each speech, announcement or post
  found, unique per user and address (`canonical_url` folds tracking
  parameters, trailing slashes and twitter.com into one spelling).
- **The `central-bank-watch` skill** (`plugins/central_bank_watch/`) carries
  a run and unlocks `ReadOfficialWatch` (whom the user follows, their sources
  and the addresses already recorded) and `RecordOfficialItem` (a batch,
  skipping what is there). X goes through the `x_api` connector and is skipped,
  with the reply saying so, without `X_BEARER_TOKEN` in the vault.
- **Web**: the Central banks tab lists the roster by bank with this year's
  voters marked, a follow toggle per official and per bank, and the recorded
  items newest first, narrowed by bank. `desk.officials_changed` refreshes it.

## Backtests

The agent tests a trading rule on past prices, built on technical indicators,
macro series or both, and keeps the run on the Desk's Backtests tab.

- **Engine** (`plugins/backtesting/skills/backtest/scripts/backtest.py`,
  carried by the `backtest` skill): runs on the agent's computer beside the
  data, on pandas alone. A signal is read at a bar's close and filled at the
  next open, with fees, slippage, financing, stops and targets; a bar that
  touches both counts as stopped. It re-runs the strategy on shortened
  histories and refuses one whose past signals move. `as_of` places a macro
  value on the first bar that closes after its release. Given several
  instruments it runs them as one account: the strategy returns target weights,
  traded back to on a schedule, and the run records what each holding added and
  how they moved together.
- **Prices** come from whatever the agent can read (Yahoo needs no key).
  TradingView has no data API and its terms bar automated collection, so its
  data enters as the CSV a user exports from their own chart.
- **Saving**: the engine publishes a `desk_backtest` record to the job's
  outbox. `backtests.py` checks it (its profit must match its own trades and
  equity) and stores it in `desk_backtests` (migration `0005`) for the
  workspace's owner: `save_from_call` for a call that saw its job end,
  `BacktestOutbox` for a command that ran past its call. A shared workspace's
  runs are saved for no one, and the agent is told.
- **Web**: `BacktestsTab.tsx` lists the runs side by side and draws the picked
  one: key figures, equity against buy and hold, drawdown, price with trades,
  monthly returns, results by regime and out of sample, the parameter sets
  tried, and every trade. `desk.backtests_changed` refreshes the list.

## Monitors

A monitor runs the central bank watch, or a digest of the economic calendar,
on a schedule the user picks, and is set up in the Monitors section of the
Central banks tab. It is web only: a monitor is an ordinary cron automation
(`web/packs/desk/monitors.ts` turns the form's choices into its cron and
instruction and reads them back), tagged `desk_monitor` in its `metadata`, so
the base's scheduler runs it, delivers it and lists it on the Automations page
too. The pack adds no table, route or trigger.

- **Officials**: the instruction loads the `central-bank-watch` skill, which
  records what it finds, and reports only what this run recorded. Banks or
  followed officials picked on the form narrow the run; none picked means
  everyone followed.
- **Calendar**: the instruction reads `get_economic_calendar` for the picked
  event types (all eight when none is picked) and reports what changed since
  the last digest, which it reads in the monitor's own thread
  (`thread_strategy: continue`).
- **Schedule**: every hour on weekdays, every four hours, daily, weekdays or
  weekly at a time, or a custom cron, in an IANA zone. Nothing more often than
  every 15 minutes (`shortestGap`).
- **Where it runs**: Home by default, or one of the user's own workspaces; an
  automation cannot run in a shared one. Results land in the monitor's thread
  and as a notification, and in any chat the user links and picks.

## Turn it on

```yaml
# config.<env>.yaml
pack_roots: [packs]
packs: [finance, desk]
```

```bash
APP_ENV=<env> uv run python -m src.packs.migrate upgrade
```

Web: `VITE_PACK_ROOTS=src/packs,packs`, `VITE_PACKS=finance,desk`, and
`VITE_OPENING=/desk` to open the app on the Desk. The Desk reads prices from
finance's market-data route, so it runs beside finance.
