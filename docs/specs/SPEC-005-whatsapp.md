# SPEC-005: WhatsApp

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Add WhatsApp as a second chat app in the channel gateway, so a user can link their WhatsApp number, talk to the agent there and receive automation and monitor results. This is an integration with the WhatsApp Business Cloud API, not a messaging product of our own.

### 2. Requirements

- A user links WhatsApp to their account from the app.
- A WhatsApp message to the business number becomes an agent turn; the answer comes back in WhatsApp.
- The agent and automations can send messages and files to the user's WhatsApp chat.
- WhatsApp appears as a delivery choice beside Telegram.

### 3. Existing Codebase Integration

**Reuse**

- The `channels` pack from SPEC-004: its `/agent/*` routes, identity and link-code tables, settings, turn posting and the per-app interface. WhatsApp is one more implementation of that interface.

**Extend**

WhatsApp is not mentioned anywhere in the repo, so the name must be added to the lists that Telegram is already in:

- `KNOWN_SURFACES` and `CHAT_APP_NAMES` in `src/harness/agent/middleware/runtime_context/surface.py`.
- The address parsing in `_chat()` in `src/server/services/automation_delivery.py`, if the fallback branch does not already fit `whatsapp:@me`.
- `APP_NAMES`, `MESSAGING_APPS` and `APP_DOMAINS` in `web/src/pages/ChatAgent/components/messaging/messageDelivery.ts`.
- The channels README text in `src/server/agent_files/channels.py`, and the `langalpha-doc` pages `facts/channel-routing.md` and `references/chat.md`: a WhatsApp section in each.
- The pack's linking panel.

**New**

- A WhatsApp module in the `channels` pack and a webhook route for Meta.

**Considerations**

- `surface.py` is in the harness and the texts above are read by the agent. Read `src/harness/agent/prompts/templates/AGENTS.md` and keep each addition to the minimum the agent needs.
- WhatsApp differs from Telegram in ways the module must handle:
  - Meta verifies the webhook with a `GET` challenge and signs each `POST` with `X-Hub-Signature-256` using the app secret.
  - A business may send free-form messages only within 24 hours of the user's last message. Outside that window only a pre-approved template message is allowed. Automation and monitor results often fall outside it.
  - Formatting is narrower: no tables, its own bold and italic marks, a 4,096-character text limit.
- External prerequisites that code cannot supply: a Meta business account, a registered phone number, and an approved utility template for out-of-window notices.

### 4. Scope

- Webhook verification and signature check; inbound text and media in direct chats.
- Linking: the panel shows a `https://wa.me/<number>?text=<code>` link that opens a chat with the code filled in; the first message carrying a valid code binds the number to the account. Unlinking.
- Outbound text and files through the Cloud API, with WhatsApp formatting and splitting.
- The 24-hour rule: inside the window send the message as is; outside it send the approved template telling the user that an update is waiting, and deliver the full text when they reply. Record which path was taken in the delivery result.
- The same in-chat commands as Telegram (`/new`, `/workspace`, `/stop`), as plain text commands.
- The name-list, README and doc additions above.
- Configuration: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_NOTICE_TEMPLATE`, in `.env.example` and the pack README.

### 5. Out of Scope

- WhatsApp groups, interactive buttons and lists, voice calls, payments.
- Unofficial WhatsApp clients or libraries that drive a personal account.
- Template management in the app; the template is created in Meta's console.
- Any change to the gateway's contract or to Telegram behaviour.

### 6. Dependencies

- Prerequisite SPECs: 004.
- Existing: a public HTTPS address for the webhook.
- External: Meta business verification, a phone number and one approved template. Development can use Meta's test number before these are complete.
- Works with SPEC-003.

### 7. Implementation Tasks

1. Read the `channels` pack's per-app interface and the Telegram module. If WhatsApp needs something the interface lacks (the template path is the likely case), extend the interface by that one thing.
2. Add the webhook route with verification and signature check.
3. Implement linking, inbound turns and outbound sends.
4. Implement the 24-hour rule and the waiting-update hand-over.
5. Add WhatsApp to the name lists, the README text and the two doc pages; add it to the linking panel.
6. Prove it with Meta's test number: link, chat, a file each way, an automation delivering inside the window and one delivering outside it.
7. Write the tests below.

### 8. Testing

- Unit: challenge verification, signature acceptance and refusal, inbound parsing, redelivered message ignored.
- Unit: in-window send, out-of-window template send, and delivery of the waiting text on the user's reply.
- Unit: formatting and splitting.
- Unit: `whatsapp` is a known chat app in `surface.py`, parses as an automation delivery entry, and passes the `platform` pattern in `ChatRequest`.
- Web: WhatsApp in the linking panel and the delivery picker.
- Regression: all SPEC-004 tests, `tests/unit/harness/agent/prompts/test_runtime_context_templates.py`, `tests/unit/server/models/test_chat_models.py`, the web messaging tests, and the unit suite with no packs.

### 9. Acceptance Criteria

- A user links WhatsApp from Settings and sees it in the automation delivery picker.
- A WhatsApp message gets the agent's answer in the same chat, and a follow-up continues the same thread.
- An automation result reaches WhatsApp inside the 24-hour window as text, and outside it as the template followed by the text once the user replies.
- Unsigned webhook calls are refused.
- Telegram behaves exactly as before.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/005-whatsapp`
- Base branch: latest `master`
- Suggested commit message: `Channels pack: WhatsApp through the Business Cloud API`
