# admin

An operator dashboard at `/admin`. It lists everyone who has signed in to the
deployment and lets the operator sign them out everywhere or block them.

It has its own sign-in, separate from the app's accounts. The pack is server
only: the page is one self-contained HTML file (`page.html`), so it needs no
web build.

## What it shows

- **Totals:** users and new this week; signed in now and live sessions; active
  today and in the last 7 days; blocked; agent turns and model spend over 30 days.
- **A row per user,** searchable, filterable and sortable: sign-in providers,
  join date, last seen, sessions, workspaces, threads, turns and spend.
  Expanding a row shows the id, sign-up and sign-in times, last agent turn,
  computers, BYOK, email confirmation and time zone.
- **Actions:**
  - **Sign out** ends every Supabase Auth session the person holds.
  - **Block** signs them out and sets `banned_until`, which Supabase Auth
    checks at every sign-in and token refresh.
  - **Unblock** lifts the block.

  An access token issued before a block stays valid until it expires
  (`GOTRUE_JWT_EXP`, one hour by default).

## Plans

Where the deployment's account service serves plans (the `accounts` pack, at
`PLATFORM_SERVICE_URL`), the users table has a **Plan** column: each user's
plan, with a picker to change it. A change is sent to the account service with
the service token and `by: admin:<ADMIN_USERNAME>`; it records the plan and
tells the server, so the person's next request reads it. Someone who has never
opened the app has no profile yet and cannot be put on a plan. Without an
account service that answers `GET /api/auth/plans`, the column is left out.

## Organizations

Where the account service serves organizations (the `accounts` pack), an
**Organizations** card lists each one with its members and teams. The operator
creates an organization, adds someone who has opened the app (by email, picked
from the users list) as admin or member, changes a member's role, removes a
member, creates a team, puts members of the organization in it as admin or
member, takes them out, and deletes a team or an empty organization. Each
change is sent to the account service with the service token and
`by: admin:<ADMIN_USERNAME>`; it records the change and tells the server, so
the person's next request reads it and someone removed loses the
organization's shared workspaces at once. Members can then share workspaces
and conversations (the server's shared workspaces; see the accounts pack's
README for the features to turn on). Without an account service that answers
`GET /api/auth/orgs`, the card is left out.

The page's routes forward to the account service: `GET /admin/api/orgs`, and
`POST` to `/admin/api/orgs` (create), `/{org}/delete`, `/{org}/members`
(`{user_id, role}`: add or set the role), `/{org}/members/{user}/remove`,
`/{org}/teams` (create), `/{org}/teams/{team}/delete`,
`/{org}/teams/{team}/members` and `/{org}/teams/{team}/members/{user}/remove`.

## Data

- **App database:** `users`, `workspaces`, `conversation_threads`,
  `conversation_usages` and `computers`, read through the server's pool.
- **Supabase Auth's database:** `auth.users` and `auth.sessions`.
  - By default it is reached with the app's `DB_*` credentials and the database
    name `supabase_auth`, the self-hosted layout. `ADMIN_AUTH_DB_NAME` changes
    the name; `ADMIN_AUTH_DATABASE_URL` gives a full DSN.
  - Without it, the page still lists the app's users and turns the actions off.

Spend is the server's estimate at list price (`token_usage.total_cost`), the
same figure the usage page shows.

## Enable

1. Server: add `admin` to `packs` in the deployment's config (for example
   `config.dev.yaml`), with `packs` among `pack_roots`.
2. Set the operator account in `.env`, then restart:

   ```
   ADMIN_USERNAME=…
   ADMIN_PASSWORD=…          # long and random
   # ADMIN_SESSION_SECRET=…  # optional extra key for the session cookie
   ```

While either value is unset, every `/admin` route answers 404.

### On a host of its own

The page reads `/admin/...` by absolute path and its cookie is scoped to
`/admin`, so a subdomain needs only the proxy: on that host, rewrite every
path outside `/admin` to `/admin{uri}` (keeping the favicon), and send the main
domain's `/admin` to the subdomain. With Caddy:

```
@adminHost host admin.example.com
@adminRewrite {
	host admin.example.com
	not path /admin /admin/* /logo-favicon-dark.svg
}
rewrite @adminRewrite /admin{uri}
@adminOnApp {
	host example.com
	path /admin /admin/*
}
redir @adminOnApp https://admin.example.com/ 301
```

The page then links "Open app" to the parent domain.

## Background model

The panel above the users picks the deployment's Background model (the shared
market briefs, and titles, briefs and web reading for users who saved no model
of their own) and stores its provider's key. A save writes the two files the
server reads at boot, and nothing else:

- `llm.background` in the `APP_ENV` overlay beside `agent_config.yaml`
  (`agent_config.dev.yaml` here), edited in place so its comments stay; Default
  removes the override and runs the base config's model;
- `<PROVIDER>_API_KEY` in `.env`, written as mode 600, never sent back to the
  page, which sees only whether it is set. A key set outside `.env` (the
  service's own environment) shows as such and is changed there.

Off is the third choice: it writes `market_insight.enabled: false` to the
overlay beside `config.yaml` (`config.dev.yaml`), so the scheduled shared
briefs, the one job that spends a deployment key unasked, stop, and it drops
the model override. Users' own models and keys are untouched, and the stored
key stays for when it is turned back on; choosing a model again removes the
`enabled` override.

Each file keeps its previous copy beside it as `<name>.admin-prev`. The server
reads both only at start, so a save then runs `ADMIN_RESTART_COMMAND`, e.g.
`ADMIN_RESTART_COMMAND="systemctl restart langalpha"` in `.env`; anyone mid-turn
is interrupted for the restart and their turn resumes. Without it the page
says to restart by hand. Without `APP_ENV` there is no overlay to write and
the panel is read-only.

## Security

- **Sessions:** the session is an HttpOnly, `SameSite=Strict` cookie scoped to
  `/admin`. It lasts 12 hours and is signed with a key derived from the
  credentials, so changing the password ends every admin session.
- **Writes** must send a JSON body.
- **Failed sign-ins** are counted in Redis: 8 per client or 40 in total within
  15 minutes locks sign-in for the rest of that window.
- **Audit:** every sign-in and every action is logged (`admin:` in the server
  log).
