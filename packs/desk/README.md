# Desk pack: the trader's board of open plans

Every trade plan the agent writes with entries, stops and targets is recorded
here in structure through the `TrackPlan` tool, and shown on the Desk page
(`/desk`) against the live price until its window closes. A newer plan on the
same market replaces the open one.

- **Server** (`packs/desk/`): the `desk_plans` table (migrations `0001`,
  `0002`; `0003` adds forecast memory and `0004` the central bank watch, below), routes under `/api/v1/desk/*`, the `TrackPlan` tool and its routing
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
