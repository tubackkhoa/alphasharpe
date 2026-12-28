# accounts

The account service for a deployment that has no hosted one: every user is on
one plan (free, retail or enterprise), and the server's existing plan gates act
on it. The server already asks an account service for each user's plan at
`PLATFORM_SERVICE_URL` (`src/server/services/platform_client.py`); this pack
answers there, on the server's own address.

- **Server** (`packs/accounts/`): the routes the server calls under
  `PLATFORM_SERVICE_URL`, the plan definitions (`plans.json`), the tables
  `account_plans` and `account_plan_settings`, organizations with their
  members and teams (`orgs.py`, `org_routes.py`), invitations to an
  organization (`invitations.py`, `invitation_routes.py`), and the backfill
  command for switching plans on (`assign.py`); its own migration chain.
- **Web** (`web/packs/accounts/`): a **Plan** section in Settings → Account
  showing base's `PlanPanel` (the user's plan, no upgrade or payment link).
  Base's own Plan section shows only beside a hosted account console. An
  **Organization** section beside it: the user's organization, where an
  invitation link lands, and for a manager the Invite dialog (below).
- **Operator**: the admin dashboard (`/admin`, the `admin` pack) shows a
  **Plans** card (each plan's models and queries a day), a **Plan** column
  with a picker on each user, and an **Organizations** card, behind its own
  sign-in. It reads and changes plans and organizations through
  this pack's operator routes below.

## Plans

`plans.json` defines them. Each has an `id`, a `display_name`, an
`access_tier` (what `membership.access_tier()` returns to every gate), the
`models` it runs (`"all"`, or a list of names from
`src/llms/manifest/models.json`), `daily_queries` (agent turns a UTC day,
`null` for no limit), the `scopes` the scope gates check, and `quotas`. A user
with no row in `account_plans` is on `default` (`free`), so a new user starts
there with no write, and a row naming a plan no longer defined reads as the
default.

| Plan | `access_tier` | Models | Queries a day | Scopes | Quotas |
|---|---|---|---|---|---|
| `free` (Free) | 0 | `deepseek-flash` | 20 | all of the list below | none stated |
| `retail` (Retail) | 1 | `deepseek-flash` (Free's, until the product sets its own) | 200 | all of the list below | none stated |
| `enterprise` (Enterprise) | 2 | all | no limit | all of the list below | none stated |

`models` and `daily_queries` are defaults: the operator changes either on the
admin page's **Plans** card, which writes `account_plan_settings` (one row per
plan it changed, both values, `NULL` for all models or no limit) and tells
every user on that plan's server, so the change applies from each one's next
request, with no restart.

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

Beside their models and queries, what tells the plans apart is the tier:
anything that reads
`access_tier` against a minimum (`SEARCH_PROVIDER_MIN_TIER`, a feature's
`min_tier`, a model's `tier` in the manifest), and the limits `plan_limits` in
`config.yaml` sets by tier: how many skills, connectors and subagents of their
own a user may add, and how many subagents may run at once
(`src/server/services/plan_limits.py`; placeholder numbers until the product
sets them). The server's own caps stay the ceiling, and apply with no plan.

### Models by plan

`validate` sends the plan's list as `models` (left out for all models). The
server reads it as a policy layer of the plan's, between the deployment's
policy and an organization's (`account.read_standing`, `policy.merge`), so it
narrows `models.allowed` as a deployment's list does: the model picker
and `/users/me/models` leave out what it does not name, and a turn naming one
is refused (`policy_denied`, "your plan limits which models can be used").
Unlike a deployment's or an organization's list, it says what the deployment
pays for, so where the policy allows own API keys it also lets through every
model the user's own key serves, custom models included
(`services/llm/own_models.py`); a model only a sign-in serves still has to be
on the list. It is read for every user, in an organization or not; with the `teams` flag off,
only the callers that judge a model read it.

Every model in the manifest carries `"tier": 0`, so any plan reaches any model
the deployment holds a key for, and the plan's list is what narrows it. A
model on the list whose provider the deployment has no key for cannot run on
credits: `/users/me/models` marks it `needs: "key"`, and a turn naming it is
refused up front (`byok_key_required`, "this server has no API key for its
provider"), not failed mid-turn.

### Queries a day

`validate`, asked `check_quota: "chat"` (every turn's admission,
`enforce_credit_limit`), counts the user's turns since 00:00 UTC and, at the
plan's `daily_queries`, answers the gate's refusal, which the server returns
as a 429 with `Retry-After` set to the seconds until midnight UTC:

```json
{"allowed": false, "limit_type": "daily_query_limit",
 "message": "You have used today's 20 queries on the Free plan. They reset at 00:00 UTC, in 10 h 29 min.",
 "retry_after": 37752, "resets_at": "…T00:00:00+00:00", "used": 20, "limit": 20}
```

The day is UTC for everyone: `users.timezone` is free text nothing validates.

What counts (`store.turns_since`, one indexed read of `conversation_usages`):
each agent turn of the user's on the deployment's keys that ended today:
typed messages, follow-ups, steering, regenerations, wakeups, market-target
alerts, automations and chat-app messages. Not counted: a subagent's run
(`task` rows), a report-back to the main agent (`system`), a reply to an
interrupt (`resume_feedback`), and a turn on the user's own key or sign-in
(`is_byok`; such a turn is not refused either). A turn counts once it ends,
so turns started at the same moment can pass the limit by as many as run at
once, and a retried turn counts again.

Every path that starts a turn on the deployment's keys asks the same check:
`POST /api/v1/threads/messages` and `/threads/{id}/messages` (the web, `la`,
chat apps, service-token dispatch, and the server's own wakeup, market-target
and report-back notifications, which post there), thread creation, forks,
personal market insights (`insights.py`; asked, but they write no turn row,
so they are not counted) and automations (`automation_executor.py`).
Egress metering (`spendable_credits`) asks it too, so at the limit a turn
already running is refused paid egress. A wakeup refused at the limit is held
for the thread's next turn; a report-back waits and asks again.

### Reading a user's plan

- **The rest of the server** reads it through `membership`
  (`access_tier(user_id)`, `read_membership(user_id)` for
  `plan_display_name`), which asks `validate` below and caches the answer in
  Redis for five minutes. Never from this pack's table.
- **Inside this pack** (an audience source, an operator route):
  `await store.current_plan(user_id)` returns the `Plan`
  (`id`, `display_name`, `access_tier`, `models`, `daily_queries`, `scopes`,
  `quotas`) as `plans.json` defines it; `await store.plan_in_force(user_id)`
  applies the operator's models and queries a day (one read more).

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
| `POST /api/auth/validate` (service token, `X-User-Id`) | `platform_client.call_validate`, `membership` | `{valid, user_id, plan, access_tier, plan_display_name, scopes}`, plus `models` where the plan names its models, plus `quota` only where the plan refuses `check_quota` (for `chat`, the day's queries used up), plus the organization blocks (below) where `X-Account-Contract` is sent |
| `POST /api/auth/validate` (`X-Api-Key`, no service token) | `auth/pats.py` | `{valid: false}`: no personal access tokens are issued |
| `POST /api/auth/billing/leases/acquire` | `credit_gate_port` | granted, ceiling `1e12` credits, 3600 s: nothing is metered |
| `POST /api/auth/billing/leases/release` | `credit_gate_port` | 200 |
| `GET /api/auth/billing/leases/capability` | boot check | enabled, TTL 3600 s, multiplier bounds 0.1–100 |
| `GET /api/auth/teams/{id}/roster?org_id=` | `shared_workspaces/teams.py` | `{team: {id, name, organization_id}, members: [{user_id, name, email, role, active}]}`; 404 for a team `org_id` does not have |
| `POST /api/auth/connectors/credential` | `org_connectors.py` | 404: no organization connectors |
| `POST /api/auth/data-tokens/computer` | `data_tokens.py` | 404: no data tokens (asked only with `LANGALPHA_DATA_URL` set) |
| `POST /api/auth/data-tokens/computer/revoke` | `data_tokens.py` | 200: nothing to revoke |
| `POST /api/auth/connect/verify` | `auth/oauth_resource.py` | active, with the user's plan's scopes (only with `OAUTH_RESOURCE_*` set) |
| `POST /api/auth/reports`, `.../{id}/replies`, `.../{id}/withdraw` | `services/reports.py` | accepted; written to the server log as `accounts: report …` |
| `GET /api/auth/plans` | the admin dashboard | `{default, plans: [{…, models: "all"\|[…], daily_queries, settings: {updated_by, updated_at}\|null}], assignments: {user_id: {plan, updated_by, updated_at}}}` |
| `PUT /api/auth/plans/{plan_id}/settings` `{models, daily_queries, by}` | the admin dashboard | records the plan's models (`"all"` or manifest names) and queries a day (`null` for none), then posts `membership-changed` for every user on the plan; `{plan, models, daily_queries, users, notified}`; 400 for an unknown plan, model or count |
| `PUT /api/auth/plans/users/{user_id}` `{plan, by}` | the admin dashboard | records the plan (moving the user's workspaces' MCP config version with it), then posts the server's `POST /api/v1/users/me/membership-changed` for the user, so their next request reads it; `{user_id, plan, notified}` |
| `GET /api/auth/orgs` | the admin dashboard | `{orgs: [{id, name, created_by, created_at, members: [{user_id, email, name, role, added_by, added_at}], teams: [{id, name, created_by, created_at, members: [{user_id, role}]}]}]}` |
| `POST /api/auth/orgs` `{name, by}` | the admin dashboard | 201, the organization; 409 for a name taken (case ignored) |
| `DELETE /api/auth/orgs/{org_id}?by=` | the admin dashboard | deletes an organization with no members, and its teams; 409 while it has members |
| `PUT /api/auth/orgs/{org_id}/members/{user_id}` `{role, by}` | the admin dashboard | adds the user as `admin` or `member` (default), or sets their role; `{…, outcome: added\|changed\|same, notified}`; 404 for no such user, 409 for someone in another organization |
| `DELETE /api/auth/orgs/{org_id}/members/{user_id}?by=` | the admin dashboard | takes the user out of the organization and its teams |
| `POST /api/auth/orgs/{org_id}/teams` `{name, by}` | the admin dashboard | 201, the team; 409 for a name the organization has |
| `DELETE /api/auth/orgs/{org_id}/teams/{team_id}?by=` | the admin dashboard | deletes the team; 409 while a live shared workspace is open to it |
| `PUT /api/auth/orgs/{org_id}/teams/{team_id}/members/{user_id}` `{role, by}` | the admin dashboard | puts a member of the organization in the team as `admin` or `member`, or sets their role; 409 for someone not in the organization |
| `DELETE /api/auth/orgs/{org_id}/teams/{team_id}/members/{user_id}?by=` | the admin dashboard | takes the user out of the team |
| `GET /api/auth/orgs/{org_id}/invitations` | the operator | the organization's open invitations |
| `POST /api/auth/orgs/{org_id}/invitations` `{team_id, role, hours, max_uses, by}` | the operator | 201, `{invitation, code, link}` |
| `DELETE /api/auth/orgs/{org_id}/invitations/{id}?by=` | the operator | revokes it |

A settings change notifies every user on the plan, eight at a time: one
request per user, which a deployment with many users on the default plan
waits for.

Every organization change that moves someone's organization, role or teams
posts `membership-changed` for each person it moves (a deleted team: its
people), as a plan change does, and answers `notified`. On that notice the
server also stops what someone taken out runs in the organization's shared
workspaces.

The notice goes to the server's own listener (`SERVER_LOOPBACK_URL`, else the
address `server.py` started on). If it fails, the change is saved and shows
within the five-minute cache (`notified: false`).

## Invitations

A manager of an organization (a member with the `admin` role) invites people
with a QR code: Settings → Organization → **Invite people** draws the link
`{PUBLIC_APP_URL}/?invite=<code>` as a QR code (`qrcode.react`, loaded with
the dialog only), with a copy button, when it expires and how many may use
it, and the open invitations with **Revoke**. Whoever opens the link and
signs in or signs up joins the organization, as the role it grants (member
by default) and in its team if it names one.

- **Through sign-in.** The web shell keeps the `invite` parameter in the
  browser for a day when the app loads (`ShellPart.entryParams`,
  `web/src/lib/entryParams.ts`), since a sign-in can leave the page (an
  emailed link opens a new tab). The first signed-in visit to the app's entry
  opens `/settings?tab=organization&invite=<code>`, which redeems it once and
  says which organization (and team) the person joined, or why not.
- **Defaults:** seven days, one use; at most 30 days and 500 uses.
- **The code is a credential:** 12 characters of 62 (about 71 bits, as share
  links), kept only as its SHA-256, shown once to its maker and never logged
  (logs name the invitation's id). Redeeming locks the invitation's row, so
  two people redeeming a single-use code at once get one membership.
- **Refused, adding no one,** with a code the web words:
  `accounts.invitation_not_found` (404), `..._revoked`, `..._expired`,
  `..._used_up` (410), `..._other_org` (409, with `org_name`: a user is in one
  organization at most), `..._not_ready` (409: a new account whose
  `/auth/sync` has not written its user row yet; the web asks again).
  Someone already in the organization is answered `joined: false` and the use
  is not counted.
- Creating, listing and revoking need a manager (`accounts.not_a_manager`,
  403); the operator does the same for any organization through the
  service-token routes above.

Routes for the signed-in person (the app's own auth), under `/api/v1/accounts`:

| Route | Answers |
|---|---|
| `GET /organization` | `{org: {id, name} \| null, role, teams, can_invite}`: every team of the organization for a manager, else the person's own |
| `GET /invitations` | the open invitations of the organization the person manages |
| `POST /invitations` `{team_id?, role?, hours?, max_uses?}` | 201, `{invitation, code, link}`; the code is not shown again |
| `DELETE /invitations/{id}` | revokes it |
| `POST /invitations/redeem` `{code}` | `{org, team, role, joined, notified}`; posts `membership-changed` for someone it adds |

Table (migration `0004`): `account_invitations` (`invitation_id`,
`code_hash`, `org_id`, optional `team_id`, `role`, `created_by`,
`expires_at`, `max_uses`, `use_count`, `revoked_at`, `revoked_by`); an
invitation goes with its organization and its team.

The Setup step's access code (`web/src/api/invitations.ts`, `POST
/api/auth/invitations/redeem`) is a different thing, a hosted account
service's plan access code, and is left as it was: this pack serves no route
at that path.

## Organizations and teams

An operator groups users into organizations, with teams inside them, so their
members can work together: share a workspace and share a conversation with it
(the server's shared workspaces, `src/server/services/shared_workspaces/`).

- A user is in **one organization at most**, as `admin` or `member`. A user the
  app has no row for (never opened the app) cannot be added.
- A **team** belongs to one organization; its people are members of that
  organization, each `admin` or `member` of the team. Leaving the organization
  leaves its teams. A team's admins manage the shared workspaces open to it.
- An organization is deleted only once it has no members; a team only while
  no live shared workspace is open to it.
- The organization `role` is kept here (for invitations: an `admin` may
  invite) and sent to no one: the server reads no organization role.

Tables (migration `0002`): `account_orgs` (`org_id`, `name`), keyed by user
`account_org_members` (`user_id`, `org_id`, `role`), `account_teams`
(`team_id`, `org_id`, `name`) and `account_team_members` (`team_id`,
`org_id`, `user_id`, `role`), whose `(org_id, user_id)` references the
organization membership so a team member is always in the team's
organization. Ids are UUIDs.

### What `validate` sends

Only where the server declares the account contract (`X-Account-Contract`,
sent once the deployment turns `teams` on with an account service), and only
what that version reads (`src/server/services/account_contract.py`). For a
member:

```json
{"org": {"id": "…", "name": "Acme", "suspended": false},
 "groups": [],
 "features": {"teams": true, "shared_workspaces": true},
 "teams": [{"id": "…", "name": "Semis", "role": "admin"}]}
```

`shared_workspaces` from contract 3, `teams` from contract 4. No `policy` layer
is sent, so the deployment's policy alone applies and every member may create
a shared workspace; no `connectors`; `groups` is empty (the server reads
none). Collaboration is not limited by plan. A user in no organization gets
none of these blocks, so they see no collaboration features.

### For another part of this pack

`orgs.py` is the store; the server never reads its tables.

- `await orgs.account_of(user_id)`: the user's `OrgAccount` (`org_id`,
  `org_name`, `role`, `teams`), or None.
- `await orgs.put_member(conn, org_id, user_id, role, by=…)` and
  `orgs.put_team_member(conn, org_id, team_id, user_id, role, by=…)` write in
  the transaction `conn` has open (an invitation redeemed under its own lock)
  and raise `orgs.OrgRefused` (`status`, `message`); `set_member` and
  `set_team_member` open their own. None of them tells the server: send
  `notify.membership_changed(user_id)` after the commit.

### Turning shared workspaces on

On top of the steps in Switching plans on, the deployment's config overlay turns the two
features on (both are off in every deployment by default):

```yaml
features:
  teams:
    enabled: true
  shared_workspaces:
    enabled: true
```

A shared workspace runs on a cloud computer of its own, on the deployment's
default `sandbox.provider` (`docker`, `daytona` or `e2b`, or `local` where the
build offers it; never an SSH machine). Two limits of the shared workspace stand: an automation cannot
target one, and the agent's chat-app messaging tools are refused in one.

## Switching plans on

The sequence for a deployment that runs without plans today (production:
`APP_ENV=production`, the server on port 8000). Each step is safe to repeat.

1. **Config overlay** (`config.production.yaml`; gitignored, so edit it on the
   host): add `accounts` and `admin` to `packs`, with `packs` among
   `pack_roots`. Users may run any model on an API key of their own, which
   neither the plan's model list nor its daily limit holds. Turn off their
   sign-ins (and `api_keys: false` too, where every turn must run on the
   deployment's keys and under the plan):

   ```yaml
   packs: [finance, …, admin, accounts]
   policy:
     own_model_access:
       subscriptions: false
   ```

2. **Migrate**: `APP_ENV=production uv run python -m src.packs.migrate upgrade`
   creates `account_plans`, the organization tables, `account_plan_settings`
   (accounts `0003`) and `account_invitations` (`0004`); `… migrate current`
   shows `accounts 0004 0004`. Rollback of the invitations alone: `… migrate
   downgrade accounts 0003`; of the plan settings too: `… downgrade accounts
   0002`; of the organizations too: `… downgrade accounts 0001`.
3. **Server environment** (`.env`), with `HOST_MODE=platform`,
   `INTERNAL_SERVICE_TOKEN` and the admin sign-in (`ADMIN_USERNAME`,
   `ADMIN_PASSWORD`) set:

   ```
   PLATFORM_SERVICE_URL=http://127.0.0.1:8000/accounts
   SEARCH_PROVIDER_MIN_TIER=0
   ```

   The first is the server's own listener plus `/accounts` (use the port it
   listens on); the second keeps search and crawl choices for Free. Set
   `PUBLIC_APP_URL` to the address people open the app at (an invitation link
   is built on it; unset, `SERVER_BASE_URL`).
4. **Web**: add `accounts` to `VITE_PACKS` (with `packs` in
   `VITE_PACK_ROOTS`) and rebuild, so Settings shows the plan and the
   organization.
5. **Backfill**, so nobody who uses the app today lands on Free. First the
   counts, then the write:

   ```
   APP_ENV=production uv run python packs/accounts/assign.py --dry-run \
       --existing retail --set enterprise --user <owner-email>
   APP_ENV=production uv run python packs/accounts/assign.py --no-notify \
       --existing retail --set enterprise --user <owner-email>
   ```

   `--existing PLAN` puts every user of the app with no plan on record on
   `PLAN`; `--set PLAN --user WHO` (email or user id, repeats) puts the named
   users on `PLAN` whatever they were on, and wins over `--existing`. Rows
   record `updated_by='rollout'`, each user written as the plan picker writes
   one (its workspaces' MCP config version moved with it, for connectors by
   plan), so a run stopped halfway is finished by running it again. A
   `--user` matching no user or several writes nothing. Without `--no-notify` it posts
   `membership-changed` for each user, as the operator's plan picker does
   (`--server` names the server's address, else `SERVER_LOOPBACK_URL`):
   needed when the server already runs with plans, not before the restart
   below, as nothing is cached yet. Run it from the repository root by its
   path.
6. **Restart** the server (and the web, rebuilt above).
7. **Check**:
   - `/admin` (signed in): the **Plans** card lists Free, Retail and
     Enterprise with their models and queries a day; the users table shows
     Retail, and Enterprise for the named users.
   - As an existing user: Settings → Account shows **Retail**; the model
     picker offers only Retail's models; a message runs.
   - As the owner: **Enterprise**, every model the deployment holds a key
     for; a model without one is refused with "this server has no API key".
   - The server log has no `quota service gave no verdict`.
8. **Set the plans** on `/admin` → **Plans**: tick each plan's models (or
   **All models**) and its queries a day, then **Save**. It applies from each
   user's next request, no restart. Retail starts with Free's list
   (`deepseek-flash`), so widen it before existing users notice.

**Rollback**: unset `PLATFORM_SERVICE_URL` in `.env` and restart. Every plan
gate is skipped again, as before; the rows stay for next time. To give users
their own sign-ins back, drop the `policy.own_model_access` lines too. The
tables roll back as step 2 lists: the invitations with `… migrate downgrade
accounts 0003`, the operator's settings too with `… 0002`, the organizations
too with `… 0001`.

### What turning it on changes for existing users

Every caller of `PLATFORM_SERVICE_URL` switches on at once. A user with no
row is on Free (tier 0); the backfill above puts existing users on Retail:

- **Chat without a key of their own works.** With no account service the tier
  reads -1, so a user with no API key or sign-in of their own is refused
  (`no_provider`) and sent to setup. At tier 0 their turns run on the
  deployment's model and key, ungated by credit.
- **Models narrow to the plan's list.** Every manifest model is tier 0, so
  the plan's `models` decide, on the deployment's keys: Free and Retail run
  `deepseek-flash` until the operator widens them, Enterprise every model the
  deployment holds a key for. A turn naming no model runs the first the plan
  allows. A user's own API key runs its models on any plan, uncounted, unless
  the policy turns own keys off.
- **Queries a day**: 20 on Free, 200 on Retail, none on Enterprise (above).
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

Payment, credits and metering by plan; the count limits by tier, which live
in `config.yaml` (above); sending invitations by email or a chat app; an
organization's suspension, policy layer, groups and connectors; renaming an
organization or a team.
