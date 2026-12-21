# SPEC-002: Central bank officials and their speeches

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Let a user follow the officials of the Fed, the Bank of England, the ECB and the Bank of Japan, see which of them currently vote on policy, and have the agent collect what they say: speeches, announcements and public posts.

### 2. Requirements

- A roster of central bank officials per bank, marking current voting members.
- A user chooses which officials or banks to follow.
- The agent finds new speeches, announcements and online posts by followed officials and keeps a record of each, with a link and a short summary.
- The user can read that record in the app.

### 3. Existing Codebase Integration

**Reuse**

- The desk pack (`packs/desk/`, web in `web/packs/desk/`): its migration chain, its routes under `/api/v1/desk`, its tool set in `agent.py` and its feed events.
- The `event-forecast` skill (`packs/desk/plugins/desk_forecasting/`) as the pattern: tools that stay hidden until their skill loads, registered in `packs/desk/agent.py`. Desk tools are bound only with the user's own data, never in a shared workspace; keep that.
- The agent's existing reading tools: `WebFetch` and `WebSearch` (`src/tools/web/`), and the X API tools in `plugins/alternative_data/x_mcp_server.py` (they need the user's `X_BEARER_TOKEN`).

**Extend**

- `packs/desk/agent.py`, `packs/desk/routes.py`, `packs/desk/pack.py`, the Desk page.

**New**

- A roster data file in the desk pack: for each official, a stable key, name, bank, role, whether they vote this year, the bank's speech page, and an X handle where one exists. The file carries the date it was compiled.
- Migration `0004` in the desk chain: `desk_official_follows` (user, official key or whole bank) and `desk_official_items` (user, official key, kind `speech`, `announcement` or `post`, title, URL, published time, summary, found time; unique per user and URL).
- A skill bundle `central-bank-watch` beside `desk_forecasting`, with two tools that it reveals: one to read the user's followed officials and their sources, one to record an item.
- A Central banks tab on the Desk page.

**Considerations**

- Nothing in the repo monitors people or pages today, and there is no RSS reader. The check is an agent procedure that uses the reading tools it already has; add no crawler service.
- The roster goes out of date: FOMC voting rotates every January and members change. Compile it from each bank's official pages at implementation time, never from memory, and show its date in the UI.

### 4. Scope

- The roster file for the four banks, with voting status.
- Routes: list the roster with the user's follow state, follow and unfollow an official or a whole bank, list recorded items newest first with a filter by bank and official.
- The skill: for each followed official, read the bank's speech and press pages, and the official's X posts when the X tools are available; record each new item once, with a two- or three-sentence summary of what was said about policy. Report nothing new plainly when that is the case.
- The Central banks tab: officials grouped by bank with a voter badge and a follow toggle, the items feed, and the roster date.
- A feed event so the tab refreshes when the agent records an item, like `desk.forecasts_changed`.

### 5. Out of Scope

- Running the check on a schedule and delivering results (SPEC-003).
- Telegram or WhatsApp delivery (SPEC-004, SPEC-005).
- Scoring a speech as hawkish or dovish, or forecasting from it.
- Sites that need a login, and any social network other than X.
- Editing the roster in the app.

### 6. Dependencies

- Prerequisite SPECs: none.
- Existing: the desk pack enabled; web tools configured. X posts need the user's X API token and are skipped without it.
- Depended on by: SPEC-003.

### 7. Implementation Tasks

1. Read `packs/desk/agent.py`, `forecast_tools.py` and the `desk_forecasting` bundle to see how a skill hides and reveals tools.
2. Compile the roster from the four banks' official pages and record the compile date. Confirm each speech page URL returns the listing through `WebFetch`.
3. Write migration `0004`, the store functions and the routes.
4. Write the two tools and the skill, following `src/tools/AGENTS.md` for the docstrings.
5. Run a real agent turn that loads the skill for two followed officials; confirm items are recorded once and a second run adds nothing.
6. Build the Central banks tab and the feed event.
7. Write the tests below.

### 8. Testing

- Unit: roster file loads, every official has a bank and a source, keys are unique.
- Unit: store and routes: follow, unfollow, list, and the unique rule on user and URL.
- Unit: the tools are hidden until the skill loads and are absent in a shared workspace.
- Integration: migration `0004` applies and rolls back in the desk chain.
- Web: the tab renders the roster, toggles a follow and lists items.
- Regression: `tests/unit/packs/desk/`, `tests/unit/packs/test_pack_roots.py`, and the unit suite with no packs.

### 9. Acceptance Criteria

- The Central banks tab lists officials of all four banks, marks voters, and shows the roster's date.
- Following an official and asking the agent to check produces recorded items with working links and summaries.
- Running the check twice records no duplicates.
- Without an X token the check still works from the banks' pages and says X was skipped.
- All listed tests and `make lint` pass.

### 10. Git Information

- Branch: `feature/002-central-bank-officials`
- Base branch: latest `master`
- Suggested commit message: `Desk: follow central bank officials and record their speeches and posts`
