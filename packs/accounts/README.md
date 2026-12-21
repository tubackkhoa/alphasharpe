# accounts

The account service for a deployment that has no hosted one: every user is on
one plan (free, retail or enterprise), and the server's existing plan gates act
on it. The server already asks an account service for each user's plan at
`PLATFORM_SERVICE_URL` (`src/server/services/platform_client.py`); this pack
answers there, on the server's own address.

- **Server** (`packs/accounts/`): the routes the server calls under
  `PLATFORM_SERVICE_URL`, the plan definitions (`plans.json`), and the table
  `account_plans` (its own migration chain).
- **Web** (`web/packs/accounts/`): a **Plan** section in Settings → Account
  showing base's `PlanPanel` (the user's plan, no upgrade or payment link).
  Base's own Plan section shows only beside a hosted account console.
- **Operator**: the admin dashboard (`/admin`, the `admin` pack) shows a
  **Plan** column with a picker on each user, behind its own sign-in. It reads
  and changes plans through this pack's operator routes below.

## Plans

`plans.json` defines them. Each has an `id`, a `display_name`, an
`access_tier` (what `membership.access_tier()` returns to every gate), the
`scopes` the scope gates check, and `quotas`. A user with no row in
`account_plans` is on `default` (`free`), so a new user starts there with no
write, and a row naming a plan no longer defined reads as the default.

| Plan | `access_tier` | Scopes | Quotas |
|---|---|---|---|
| `free` (Free) | 0 | all of the list below | none stated |
| `retail` (Retail) | 1 | all of the list below | none stated |
| `enterprise` (Enterprise) | 2 | all of the list below | none stated |

Every plan grants every scope the server checks today, so no plan narrows what
a user could do before the pack was turned on:

- API scopes (outside apps and `la`): `agent:read`, `agent:run`,
  `workspace:write`, `computer:write`, `data:read`, `drive:read`, `drive:write`;
- computers: `workspace:always_on`, `workspace:spec:performance`,
  `workspace:spec:max`, `workspace:spec:xlarge`, and
  `workspace:provider:<kind>` for `daytona`, `docker`, `e2b`, `local`, `ssh`.

A sandbox provider kind added later needs its `workspace:provider:<kind>`
added here, or creating a computer on it is refused.

`quotas` maps a `check_quota` kind (`chat`, `workspace`, `computer_count`,
`always_on`, `spec_performance`, `spec_max`, `spec_xlarge`) to `false` to
refuse it on that plan (the gate's 429). A kind left out states no quota,
which every gate admits, as it does with no account service. Counts are not
supported yet; a number is refused when the file loads.

What tells the plans apart today is the tier alone: anything that reads
`access_tier` against a minimum (`SEARCH_PROVIDER_MIN_TIER`, a feature's
`min_tier`, a model's `tier` in the manifest). SPEC-007 adds limits by tier.

### Reading a user's plan

- **The rest of the server** reads it through `membership`
  (`access_tier(user_id)`, `read_membership(user_id)` for
  `plan_display_name`), which asks `validate` below and caches the answer in
  Redis for five minutes. Never from this pack's table.
- **Inside this pack** (an audience source, an operator route):
  `await store.current_plan(user_id)` returns the `Plan`
  (`id`, `display_name`, `access_tier`, `scopes`, `quotas`).

### Connectors by plan

The pack declares the audience source `accounts_plan` (`audience.py`): each
user holds one role, their plan's id. A built-in MCP server whose `audience`
names it is offered only to users on the plans it lists, for example

```yaml
# agent_config.<env>.yaml
mcp:
  servers:
    - name: bloomberg
      audience: {roles: [enterprise], role_source: accounts_plan}
```

(`packs/institutional/README.md` has the setting for its three connectors).
The source reads `account_plans` at each ask, never `membership`'s cache, so
the relay refuses a user's next call once they leave the plan. `set_plan`
moves the MCP config version of each of the user's workspaces in the same
transaction, so their computers drop or gain the server's tools and skills
on their next turn. A config naming `accounts_plan` where this pack does not
run stops the load, so the setting goes only where it runs.

## Routes

All under `/accounts`, so `PLATFORM_SERVICE_URL` is the server's own address
plus `/accounts`. Every route but the personal-access-token form of `validate`
and the connector credential takes the service token (`X-Service-Token`,
`INTERNAL_SERVICE_TOKEN`). None asks the server anything back, so a request
that waits on one of them never waits on itself.

| Route | Called by | Answers |
|---|---|---|
| `POST /api/auth/validate` (service token, `X-User-Id`) | `platform_client.call_validate`, `membership` | `{valid, user_id, plan, access_tier, plan_display_name, scopes}`, plus `quota` only where the plan refuses `check_quota`. No organization blocks |
| `POST /api/auth/validate` (`X-Api-Key`, no service token) | `auth/pats.py` | `{valid: false}`: no personal access tokens are issued |
| `POST /api/auth/billing/leases/acquire` | `credit_gate_port` | granted, ceiling `1e12` credits, 3600 s: nothing is metered |
| `POST /api/auth/billing/leases/release` | `credit_gate_port` | 200 |
| `GET /api/auth/billing/leases/capability` | boot check | enabled, TTL 3600 s, multiplier bounds 0.1–100 |
| `GET /api/auth/teams/{id}/roster` | `shared_workspaces/teams.py` | 404: no teams |
| `POST /api/auth/connectors/credential` | `org_connectors.py` | 404: no organization connectors |
| `POST /api/auth/data-tokens/computer` | `data_tokens.py` | 404: no data tokens (asked only with `LANGALPHA_DATA_URL` set) |
| `POST /api/auth/data-tokens/computer/revoke` | `data_tokens.py` | 200: nothing to revoke |
| `POST /api/auth/connect/verify` | `auth/oauth_resource.py` | active, with the user's plan's scopes (only with `OAUTH_RESOURCE_*` set) |
| `POST /api/auth/reports`, `.../{id}/replies`, `.../{id}/withdraw` | `services/reports.py` | accepted; written to the server log as `accounts: report …` |
| `GET /api/auth/plans` | the admin dashboard | `{default, plans: [...], assignments: {user_id: {plan, updated_by, updated_at}}}` |
| `PUT /api/auth/plans/users/{user_id}` `{plan, by}` | the admin dashboard | records the plan (moving the user's workspaces' MCP config version with it), then posts the server's `POST /api/v1/users/me/membership-changed` for the user, so their next request reads it; `{user_id, plan, notified}` |

The notice goes to the server's own listener (`SERVER_LOOPBACK_URL`, else the
address `server.py` started on). If it fails, the change is saved and shows
within the five-minute cache (`notified: false`).

## Enable

1. Server: add `accounts` to `packs` in the deployment's config overlay (for
   example `config.production.yaml` or `config.dev.yaml`), with `packs` among
   `pack_roots`. Add `admin` too for the operator's page.
2. Migrate: `python -m src.packs.migrate upgrade` (or `upgrade accounts`),
   which creates `account_plans`.
3. In the server's environment (`.env`), with `HOST_MODE=platform` and
   `INTERNAL_SERVICE_TOKEN` set:

   ```
   PLATFORM_SERVICE_URL=http://127.0.0.1:8000/accounts
   ```

   That is the server's own listener plus `/accounts`; use the port it listens
   on. Restart.
4. Web: add `accounts` to `VITE_PACKS` (with `packs` in `VITE_PACK_ROOTS`) and
   rebuild, so Settings shows the plan.

Unset `PLATFORM_SERVICE_URL` (or leave the pack out) and every plan gate is
skipped again, as before.

### What turning it on changes for existing users

Every caller of `PLATFORM_SERVICE_URL` switches on at once. Everyone starts on
Free (tier 0):

- **Chat without a key of their own works.** With no account service the tier
  reads -1, so a user with no API key or sign-in of their own is refused
  (`no_provider`) and sent to setup. At tier 0 their turns run on the
  deployment's model and key, ungated by credit.
- **System models on the deployment's key narrow to the deployment's own.**
  No model in `src/llms/manifest/models.json` carries a `tier`, so the plan
  covers only the deployment's main model (and its Background model in that
  slot). A user who picked another system model runs it only on a key of their
  own for its provider; before, any user with any key of their own could run
  any system model on the deployment's key.
- **Search and crawl choices need tier 1.** A non-default search provider or
  depth, and the `site_crawl` tools, need `SEARCH_PROVIDER_MIN_TIER` (default
  1). Set `SEARCH_PROVIDER_MIN_TIER=0` to keep them for Free.
- **Reports turn on**: the Report item and thumbs-down notes are accepted and
  logged here (nowhere else).
- `/users/me` returns the plan; the web stops sending a user with no key to
  setup; `la` is told the server takes personal access tokens (none are
  issued, so each is refused) and asks no scopes at `la login`.
- An outside app's OAuth token (only with `OAUTH_RESOURCE_*` set) now needs a
  `sid` claim, and gets the plan's API scopes rather than its own claim's.
- Each turn and each computer action asks `validate` (one indexed read), and a
  turn takes and releases a lease.
- At boot the credit gate's capability check runs before the server listens,
  so it logs "capability check unreachable" once; turns are unaffected.

## Not here

Payment, credits and metering by plan; limits on skills, connectors and
subagents (SPEC-007); organizations, teams and
invitations (SPEC-009, SPEC-010), for which `validate` sends no organization.
