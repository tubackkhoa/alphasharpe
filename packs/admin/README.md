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

## Security

- **Sessions:** the session is an HttpOnly, `SameSite=Strict` cookie scoped to
  `/admin`. It lasts 12 hours and is signed with a key derived from the
  credentials, so changing the password ends every admin session.
- **Writes** must send a JSON body.
- **Failed sign-ins** are counted in Redis: 8 per client or 40 in total within
  15 minutes locks sign-in for the rest of that window.
- **Audit:** every sign-in and every action is logged (`admin:` in the server
  log).
