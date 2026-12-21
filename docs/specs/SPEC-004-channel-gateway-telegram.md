# SPEC-004: Channel gateway and Telegram

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Let a user link their Telegram account, talk to the agent from Telegram, and receive automation and monitor results there. This is an integration with Telegram's Bot API, not a chat product of our own.

### 2. Requirements

- A user links Telegram to their account from the app.
- A message sent to the bot becomes an agent turn; the answer comes back in Telegram.
- The agent can send messages and files to the user's Telegram chat, and automations can deliver results there.
- Telegram appears as a delivery choice wherever the app already offers chat apps.

### 3. Existing Codebase Integration

The server already contains the whole client side of chat apps. It expects a separate *channel gateway* at `CHANNEL_GATEWAY_URL` that owns the bots, the webhooks and the link between a chat account and a user. That gateway is not in this repo and this deployment runs none, so every chat-app feature is switched off (`channel_gateway_configured()` in `src/config/settings.py`). This SPEC builds the gateway side and changes almost nothing in the client.

**Reuse, unchanged**

- Outbound calls the server makes to the gateway, all with `X-Service-Token` and `X-User-Id`:
  - `POST /agent/send`, `GET /agent/targets` (`src/tools/messaging/tools.py`, the `send_message` and `list_message_targets` tools)
  - `GET` and `PUT /agent/settings`, `GET /agent/settings/available` (`src/server/services/channel_settings.py`; the schema is documented in `src/server/agent_files/channels.py`)
  - `POST /agent/check-target`, `GET /agent/automation-targets`, `PUT /agent/automation-output` (`src/server/services/automations/`)
  - `POST /agent/automation-runs`, `POST /agent/automation-runs/{id}/finish` (`src/server/services/automation_delivery.py`)
  - `POST /agent/apps/{app}/cli` (`src/server/services/app_cli.py`)
- Inbound: the gateway starts a turn with `POST /api/v1/threads/messages` or `POST /api/v1/threads/{id}/messages` using the service token, with `platform`, `external_thread_id` and `workspace_id` (`src/server/app/threads/messaging.py`, `ChatRequest` in `src/server/models/chat.py`), and reads the answer from the SSE stream. Threads are found again by `(platform, external_id)`.
- Telegram is already a known surface (`src/harness/agent/middleware/runtime_context/surface.py`), has an address form (`telegram:@me`), a branch in `automation_delivery._chat`, an entry in `web/src/pages/ChatAgent/components/messaging/messageDelivery.ts`, and documented behaviour in the `langalpha-doc` skill (`facts/channel-routing.md`, `references/chat.md`).
- Web: `useLinkedChatApps`, `DeliveryPicker`, `MessageDeliveryCard`, `ChatAppsPromptCard`.

**New**

- A pack `channels` in `packs/channels/` (web in `web/packs/channels/`) that is the gateway: the `/agent/*` routes above, a Telegram webhook route, its own migration chain, and a settings panel for linking. The deployment points `CHANNEL_GATEWAY_URL` at the backend's own address plus the pack's route prefix.
- Tables in the pack's chain: linked identities (app, external user id, user id), one-time link codes, per-user channel settings with a version, and processed inbound update ids.

**Considerations**

- The gateway's contract is defined only by this repo's client code and its tests (`tests/unit/tools/messaging/`, `tests/unit/server/services/test_automation_delivery.py`, `tests/unit/server/agent_files/test_channels.py`, `tests/unit/server/services/automations/`). Derive each request and response shape from them before writing a route.
- The service token may act as any user, so the pack's `/agent/*` routes must accept only the service token, and the webhook route must check Telegram's secret header.
- `web/src/pages/Settings/panels/IntegrationsPanel.tsx` links out to an external console for linking. That console does not exist here; the pack supplies its own panel through a settings slot, as the usage pack does (`web/packs/usage/slots/settings.ts`).
- Read `src/server/AGENTS.md` § Multi-worker. A webhook must answer Telegram quickly and run the turn afterwards, and a redelivered update must not start a second turn.
- Keep each app behind a small internal interface with only what Telegram needs (parse an inbound update, send text, send a file, format an address). SPEC-005 adds the second app; do not generalise further.

### 4. Scope

- The `channels` pack with every `/agent/*` route the server calls. `apps/{app}/cli` may answer that Telegram has no commands.
- Linking: the settings panel shows a one-time code as a `https://t.me/<bot>?start=<code>` link; the bot's `/start <code>` binds the Telegram user to the account. Unlinking from the same panel.
- Inbound direct messages: text, and files as attachments if the existing turn request accepts them; the in-chat commands `/new`, `/workspace` and `/stop` as `facts/channel-routing.md` describes them.
- Outbound: the final answer of a turn unless the agent already sent text to that chat during the turn; `send_message` text and files; automation results and failure notices; splitting at Telegram's 4,096-character limit as `references/chat.md` describes.
- Channel settings (`channels.json`): preferred chat, per-chat workspace, automation output, agent messages, with version-checked saves.
- Configuration: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, registered in `.env.example`; the pack's README covers enabling it, the webhook's public URL and `CHANNEL_GATEWAY_URL`.

### 5. Out of Scope

- WhatsApp (SPEC-005), Slack, Discord, Feishu, iMessage.
- Telegram groups, channels and topics.
- Any new messaging model, thread store or chat UI of our own.
- Changes to the agent's messaging tools, prompts or the delivery picker beyond what linking needs.

### 6. Dependencies

- Prerequisite SPECs: none.
- Existing: `INTERNAL_SERVICE_TOKEN`; a public HTTPS address for the webhook; a Telegram bot created with BotFather.
- Depended on by: SPEC-005. Works with SPEC-003.

### 7. Implementation Tasks

1. **Check the design first.** Confirm that a pack route can be the gateway for the same backend: the server reaches `{CHANNEL_GATEWAY_URL}/agent/targets` on its own address, a pack route can require the service token, a pack route can accept Telegram's unauthenticated webhook, and a pack background task can post a turn and read its stream. If any of these fails, record it and stop; the fallback is a small standalone service beside the backend, like `brokers/exness_mcp/`, with the same routes.
2. Write down the request and response of each gateway call from the client code and tests.
3. Create the pack, its migration chain and tables.
4. Implement linking, then inbound turns, then outbound sends, then settings, then automation delivery.
5. Add the settings panel.
6. Prove it with a real bot: link, chat, `/new`, a file each way, an automation delivering to Telegram, a turn longer than 4,096 characters.
7. Update the `langalpha-doc` pages only where behaviour differs from what they say.
8. Write the tests below.

### 8. Testing

- Unit: each `/agent/*` route against the shapes the client tests expect; service-token and webhook-secret refusals.
- Unit: link code lifecycle (single use, expiry), redelivered update ignored, message splitting, final-answer suppression when the agent already sent text.
- Integration: the pack's migrations; an inbound message creates a thread with `platform=telegram` and a second message continues it.
- Web: the linking panel.
- Regression: every test listed under Considerations, `tests/unit/server/app/test_threads_dispatch_auth.py`, `tests/unit/middleware/test_platform_contract.py`, and `scripts/multiworker_gate/` if turn lifecycle code is touched.

### 9. Acceptance Criteria

- A user links Telegram from Settings and sees it as linked in the automation delivery picker.
- A message to the bot gets the agent's answer in the same chat, and a follow-up continues the same thread.
- An automation with Telegram as its delivery target delivers there, including its failure notice.
- Requests to `/agent/*` without the service token and webhook calls without the secret are refused.
- With the pack disabled, the app behaves exactly as before.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/004-channel-gateway-telegram`
- Base branch: latest `master`
- Suggested commit message: `Channels pack: a channel gateway in the backend, with Telegram`
