# Implementation roadmap

Ten specifications that add calendars, central bank monitoring, chat apps, plans and collaboration to the existing application. Each is implemented alone, on its own branch from the latest `master`, and merged before the next one starts.

The specs were planned against `master` at `d382269` (2026-12-21). No requirements document was supplied; the source is the topic list in the planning brief. Where that list leaves a product decision open, the spec picks a default and the decision is listed under [Open decisions](#open-decisions).

## Sequence

| Order | SPEC | Feature | Branch | Depends on | Status |
|---|---|---|---|---|---|
| 1 | [SPEC-001](../specs/SPEC-001-economic-calendar.md) | Economic calendar | `feature/001-economic-calendar` | none | Merged |
| 2 | [SPEC-002](../specs/SPEC-002-central-bank-officials.md) | Central bank officials and their speeches | `feature/002-central-bank-officials` | none | Not started |
| 3 | [SPEC-003](../specs/SPEC-003-scheduled-monitoring.md) | Scheduled monitoring | `feature/003-scheduled-monitoring` | 001, 002 | Not started |
| 4 | [SPEC-004](../specs/SPEC-004-channel-gateway-telegram.md) | Channel gateway and Telegram | `feature/004-channel-gateway-telegram` | none | Not started |
| 5 | [SPEC-005](../specs/SPEC-005-whatsapp.md) | WhatsApp | `feature/005-whatsapp` | 004 | Not started |
| 6 | [SPEC-006](../specs/SPEC-006-accounts-and-plans.md) | Accounts pack: free, retail and enterprise plans | `feature/006-accounts-and-plans` | none | Not started |
| 7 | [SPEC-007](../specs/SPEC-007-plan-limits.md) | Plan limits for skills, connectors and subagents | `feature/007-plan-limits` | 006 | Not started |
| 8 | [SPEC-008](../specs/SPEC-008-enterprise-connectors.md) | Enterprise-only connectors | `feature/008-enterprise-connectors` | 006 | Not started |
| 9 | [SPEC-009](../specs/SPEC-009-organizations-collaboration.md) | Organizations, teams and shared work | `feature/009-organizations-collaboration` | 006 | Not started |
| 10 | [SPEC-010](../specs/SPEC-010-qr-invitations.md) | QR-code invitations | `feature/010-qr-invitations` | 009 | Not started |

The order runs three tracks one after another: research features (001 to 003), chat apps (004, 005), and accounts (006 to 010). The tracks do not depend on each other, so a track can be moved ahead of another without changing any spec. Details are in the [dependency matrix](dependency-matrix.md); status is kept in the [progress tracker](progress-tracker.md).

## What the planning found

Three facts about the codebase shape most of the specs.

1. **The chat-app half that lives in this repo is only a client.** The server sends messages, reads chat settings and delivers automation results by calling a *channel gateway* over HTTP (`CHANNEL_GATEWAY_URL`), and accepts turns from it. The gateway itself, with the bots, the webhooks and the link between a chat account and a user, is a separate service that is not in this repo and that this deployment does not run. Telegram is known to the server by name; WhatsApp is not mentioned anywhere. SPEC-004 therefore builds the gateway side once, with Telegram, and SPEC-005 adds WhatsApp to it.
2. **Plans, organizations and teams come from an external account service.** The server asks `PLATFORM_SERVICE_URL` for each user's `access_tier`, scopes, quotas, organization and teams. The gates that read those answers already exist (models, search, computers, feature flags, shared workspaces, organization connectors). This deployment sets no `PLATFORM_SERVICE_URL`, so every gate is skipped today. SPEC-006 supplies the missing side; 007 to 010 build on it.
3. **Most of the research features have a base to extend.** An economic-calendar route and agent tool exist (FMP data) but no page shows them. Recurring work exists as automations (cron, timezone, delivery targets). Shared workspaces, thread sharing and per-connector audiences exist. Nothing exists for central bank officials, QR codes, or plan-based limits on skills, connectors and subagents.

## Where each requirement is covered

| Requirement | SPEC |
|---|---|
| Economic calendars: FOMC, BOE, ECB, BOJ, CPI, PCE, NFP, ADP | 001 |
| Central bank officials and voting members | 002 |
| Speeches, announcements and online presence | 002 |
| Recurring monitoring and configurable schedules | 003 |
| Notifications and external integrations | 003 (what is sent and when), 004 and 005 (where it is delivered) |
| Telegram | 004 |
| WhatsApp | 005 |
| Free, paid retail and enterprise plans | 006 |
| Skills, connectors and subagent limits | 007 |
| Enterprise-only connectors and access restrictions | 008 |
| User collaboration and task sharing | 009 |
| QR-code user invitations | 010 |

## Rules for every implementation session

Each session receives one SPEC and works as follows.

1. Read the SPEC, then `AGENTS.md` at the repo root and every `AGENTS.md` or README the SPEC names. For a pack change, read `src/packs/REVIEW.md` first.
2. Check in the progress tracker that every prerequisite SPEC is merged.
3. Create the SPEC's branch from the latest `master`. Never base it on an unmerged feature branch.
4. Confirm the SPEC's claims about the code before building on them. File paths and symbol names were read from `master` at `d382269` and may have moved.
5. Implement only what the SPEC's Scope section lists. Reuse what the SPEC names; add no dependency or layer it does not name.
6. If a claim turns out wrong, a dependency is missing or the design does not fit, write it down in the progress tracker's notes and stop for a decision before widening the scope. Several SPECs start with a short check for exactly this reason and name the fallback.
7. Prove the change against the running backend and live upstreams first, then pin it with tests (the repo's own rule).
8. Test in two tiers. The whole unit suite is about 37,000 tests and takes about 5 minutes per pack mode, so it is not the inner loop.
   - **Fast gate, while working and before merge (about 1 minute):** the tests the SPEC lists, the tests beside every changed file, and the cross-cutting guards, in both pack modes, in parallel:

     ```bash
     GUARDS="tests/unit/packs tests/unit/test_layer_boundaries.py tests/unit/test_harness_alone.py"
     uv run pytest -q -n auto $GUARDS <the SPEC's and the changed files' tests>
     LANGALPHA_TEST_PACKS= uv run pytest -q -n auto $GUARDS
     ```

     For a root pack add `LANGALPHA_TEST_PACK_ROOTS=packs LANGALPHA_TEST_PACKS=finance,<pack>` and its folder under `tests/unit/packs/`. For web changes run `cd web && pnpm typecheck`, `pnpm vitest run <the changed pack or page>`, `src/locales` and `src/packs/__tests__`.
   - **Full suite, once per branch, in the background:** `uv run pytest tests/unit/ -q -n auto` when the change touches the harness, the pack contract (`src/harness/agent/parts.py`, `host.py`, `src/server/pack_api/`), turn lifecycle, or more than one area; add the no-pack run (`LANGALPHA_TEST_PACKS=`) when it also touches `src/packs/` or base code a pack imports. CI runs both modes on every push regardless.
   - Then `make lint` (or `ruff` and `eslint` on the changed files).
   - Two tests already fail on `master` (2026-12-21): `test_docstrings_match_tuned_lock` and `test_the_committed_catalog_is_what_the_code_says`. Don't fix them inside a SPEC; report them as pre-existing unless the diff changes what they check.
9. Review the diff, commit to the feature branch, and report a summary with test results. Do not merge without approval.
10. After the merge, update the progress tracker and the Status column above.

Repo facts that apply to most of the SPECs:

- New product areas go in packs under the root `packs/` folder, with their web side in `web/packs/`, like `desk`, `calls` and `institutional`. They run only where a deployment lists them (`pack_roots` and `packs` in a config overlay, `VITE_PACK_ROOTS` and `VITE_PACKS` for the web). Tests for them run with `LANGALPHA_TEST_PACK_ROOTS=packs LANGALPHA_TEST_PACKS=finance,<pack>`.
- Each pack has its own raw-SQL migration chain. There is no ORM.
- A request, its stream and its background jobs may land on different processes. Keep truth in Postgres, use Redis for coordination, and add no module-level state that a request path reads (`src/server/AGENTS.md` § Multi-worker).
- Tool docstrings and prompt text are paid for on every turn. Follow `src/tools/AGENTS.md`, and never reword a snapshot-locked docstring as a side effect.

## Open decisions

Each SPEC proceeds on the default shown. Changing a default changes only that SPEC.

| # | Decision | Default used | SPEC |
|---|---|---|---|
| 1 | Which economies the CPI rows cover | US, UK, euro area and Japan, matching the four central banks; PCE, NFP and ADP are US releases | 001 |
| 2 | What "online presence" covers | Official speech and press pages of the four banks, plus X posts when the user has an X API token | 002 |
| 3 | How often a monitor may run | Presets from hourly to weekly, plus a custom cron; no monitor runs more often than every 15 minutes | 003 |
| 4 | Telegram and WhatsApp chat types | Direct chats with the bot only; groups are left out | 004, 005 |
| 5 | How a user gets a paid plan | An operator assigns it; no payment or billing is built | 006 |
| 6 | The limit numbers per plan | Placeholder numbers in `config.yaml`, to be replaced by the product owner | 007 |
| 7 | Which connectors are enterprise-only | The three in the institutional pack: Goldman Sachs Marquee, J.P. Morgan DataQuery, Bloomberg | 008 |
| 8 | Which plans may collaborate | Any member of an organization; an operator creates organizations | 009 |
| 9 | What an invitation grants | Membership of one organization and optionally one team | 010 |
