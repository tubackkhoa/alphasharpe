# channels

The channel gateway inside the backend, with Telegram and WhatsApp as its
apps: a user links their account, talks to the agent in a private chat with
the bot (on WhatsApp, the deployment's business number), and gets
`send_message` sends and automation results there.

The server already speaks to a gateway at `CHANNEL_GATEWAY_URL`
(`src/tools/messaging/`, `services/channel_settings`,
`services/automations/delivery`, `services/automation_delivery`,
`services/app_cli`). This pack is that gateway, mounted on the same backend,
so no other process runs.

- **Server** (`packs/channels/`), all routes under `/api/v1/channels`:
  - `/agent/*`: the calls the server makes, reached only with
    `INTERNAL_SERVICE_TOKEN` and `X-User-Id` (`gateway.py`).
  - `POST /telegram/webhook`: the deployment bot's updates, refused without
    `X-Telegram-Bot-Api-Secret-Token`. `POST /telegram/webhook/{bot_id}`: a
    user's own bot's, checked by that bot's own secret.
  - `GET /whatsapp/webhook`: Meta's check of the address (the verify
    token). `POST /whatsapp/webhook`: messages to the business number,
    refused unless `X-Hub-Signature-256` signs the body with the app secret.
  - `/apps`: the Settings panel's linking and own bot.
  - Tables (chain `alembic_version_channels`, `0001`): linked accounts
    (`channel_identities`), one-time link codes (`channel_link_codes`), the
    `channels.json` settings (`channel_settings`), each update received once
    (`channel_updates`), each `send_message` call sent once
    (`channel_sends`), each automation run's delivery (`channel_automation_runs`)
    and users' own bots (`channel_bots`). `0002`: when each account last
    wrote (`channel_identities.last_inbound_at`) and what waits for its
    reply past WhatsApp's 24-hour window (`channel_held`).
- **Web** (`web/packs/channels/`): Settings → Chat apps, to link and unlink
  the account and to connect a bot of one's own.
- `apps/` holds what is each app's (`telegram.py`, `telegram_format.py`,
  `whatsapp.py`, `whatsapp_format.py`) apart from the gateway, behind the
  `App` interface. `window.py` keeps an app's reply window (WhatsApp's).

## Enable

1. Create the bot with @BotFather and note its token.
2. In `.env`:
   ```
   INTERNAL_SERVICE_TOKEN=<openssl rand -hex 32>
   CHANNEL_GATEWAY_URL=<backend address>/api/v1/channels   # e.g. http://127.0.0.1:8000/api/v1/channels
   TELEGRAM_BOT_TOKEN=<from BotFather>
   TELEGRAM_WEBHOOK_SECRET=<openssl rand -hex 32>
   # optional
   TELEGRAM_BOT_USERNAME=<bot handle>    # saves one getMe per process
   CHANNELS_PUBLIC_URL=https://<public backend origin>   # lets users bring their own bot
   ```
   `CHANNEL_GATEWAY_URL` is the backend reaching itself, so a loopback address
   is right where every pod serves the same routes.
3. Add `channels` to `packs` (with `packs` among `pack_roots`) and to
   `VITE_PACKS` (with `packs` in `VITE_PACK_ROOTS`); rebuild the web.
4. Migrate: `uv run python -m src.packs.migrate upgrade channels`.
5. Point Telegram at the webhook, once, from anywhere:
   ```
   curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
     -d url=https://<public backend origin>/api/v1/channels/telegram/webhook \
     -d secret_token=$TELEGRAM_WEBHOOK_SECRET \
     -d 'allowed_updates=["message"]'
   ```

For WhatsApp, see [WhatsApp](#whatsapp) below.

Without a public address (a laptop), `uv run python -u packs/channels/dev_poll.py
--backend http://127.0.0.1:8000 --link-for <user_id>` long-polls the bot and
posts its updates to the local webhook. Telegram serves polling only while no
webhook is set, and the poller stops if one is.

## How it behaves

- **Linking**: Settings → Chat apps → Link opens `https://t.me/<bot>?start=<code>`;
  pressing Start sends `/start <code>`, which links the Telegram account to
  the person. A code works once, for 15 minutes, and only through the bot it
  was made for. One Telegram account per person per app; linking another
  replaces it.
- **Chats**: private chats only. Each chat has two conversations, one in All
  workspaces (the Chief of Staff, in Home) and one in the workspace the chat
  is set to; each starts over after four hours without a message. Commands:
  `/new` (`/reset`), `/workspace [n | name]`, `/stop` (`/cancel`), `/help`.
  A message while an answer runs joins it. Files and photos sent to the bot
  reach the turn as attachments (20 MB each).
- **Answers**: the final answer is posted unless the agent sent text to the
  chat during the turn. Markdown is posted as Telegram HTML, split at 4,096
  characters, and resent as plain text if Telegram refuses the markup. A
  question the agent asks (AskUserQuestion) is posted with numbered options
  and the user's reply answers it; other approvals wait in the app.
- **Automations**: a run naming `telegram` posts there; when the agent sent
  nothing, the final answer is posted, and a failed or stopped run posts a
  notice.
- **Across workers**: every update is recorded once and handled under a
  lease; a worker that dies mid-turn leaves its update to the sweeper on any
  worker, and the turn's `request_key` (from the update) makes the server
  answer the run it already started.

## WhatsApp

Through the WhatsApp Business Cloud API, on one business number of the
deployment's; users can't bring a number of their own.

1. In Meta's developer console make a Business app with the WhatsApp
   product, and add a phone number (the test number serves for
   development, sending only to the numbers listed on it). Note its
   phone number id, a permanent access token (a system user's, with
   `whatsapp_business_messaging`), and the app secret (App settings →
   Basic).
2. In WhatsApp Manager create a **Utility** template with no variables
   that says an update is waiting, for example "You have a new update.
   Reply to this message to see it.", and wait for its approval. A quick
   reply button on it ("Show me") delivers the update without asking
   the agent anything.
3. In `.env`, beside `INTERNAL_SERVICE_TOKEN` and `CHANNEL_GATEWAY_URL`:
   ```
   WHATSAPP_ACCESS_TOKEN=<permanent token>
   WHATSAPP_PHONE_NUMBER_ID=<phone number id>
   WHATSAPP_APP_SECRET=<app secret>
   WHATSAPP_VERIFY_TOKEN=<openssl rand -hex 32>
   WHATSAPP_NOTICE_TEMPLATE=<template name>[:<language code, default en_US>]
   ```
   The first four turn WhatsApp on.
4. Under WhatsApp → Configuration set the callback URL to
   `https://<public backend origin>/api/v1/channels/whatsapp/webhook`
   and the verify token to `WHATSAPP_VERIFY_TOKEN`, then subscribe to the
   `messages` field.

How it differs from Telegram:

- **Linking**: Link opens `https://wa.me/<number>?text=<code>`, a chat with
  the number with the code filled in; sending it links the number.
- **Commands** are plain text: `/new`, `/workspace`, `/stop`, `/help`.
  Photos and documents reach the turn as attachments (20 MB each), as on
  Telegram; voice notes and videos are passed on as files, and a shared
  location as its coordinates.
- **Answers** are written in WhatsApp's marks (`*bold*`, `_italic_`,
  `~strike~`, code), headings as bold lines, tables as monospace text,
  links as text and address, split at 4,096 characters. PNG and JPEG up
  to 5 MB go as images, other files as documents. There is no typing
  indicator.
- **The 24-hour window**: WhatsApp lets a business write freely only
  within 24 hours of the user's last message (counted here 10 minutes
  short). Past it, a send or an automation result is held, the user gets
  the notice template (once, however many wait), and what was held goes
  out when they next write, before their message is answered. The send's
  result says which way it went (`path`: `window`, `template`, or `held`
  when no notice could go), as does the automation run's record.

## A user's own bot

A person may use a bot they made instead of the deployment's (Settings →
Chat apps → Own bot). The token is kept in their vault as
`TELEGRAM_BOT_TOKEN`, never in the pack's tables; `channel_bots` records the
bot's id and owner. Connecting points the bot's webhook at
`CHANNELS_PUBLIC_URL/api/v1/channels/telegram/webhook/<bot id>` with a
secret derived from `TELEGRAM_WEBHOOK_SECRET` and the bot's id, so it needs
both. That bot serves its owner alone: only codes its owner made link
through it. Removing it drops its webhook and the link through it.

Like every vault secret, the token reaches the user's computers, so their
agent can read it.

## Tests

`tests/unit/packs/channels/` (WhatsApp in `test_whatsapp.py` and
`test_window.py`) (with `LANGALPHA_TEST_PACK_ROOTS=packs` and
`channels` in `LANGALPHA_TEST_PACKS`), `tests/integration/test_channels_pack_db.py`
(real Postgres; give it a `TEST_DB_NAME` of its own, since the fixture
recreates the schema), and `web/packs/channels/__tests__/`.
