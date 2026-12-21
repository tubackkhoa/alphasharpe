# Dependency matrix

A row depends on a column where the cell is marked. **R** means the prerequisite must be merged first. **s** means the two work together once both are merged, but neither needs the other to be built or tested.

| | 001 | 002 | 003 | 004 | 005 | 006 | 007 | 008 | 009 | 010 |
|---|---|---|---|---|---|---|---|---|---|---|
| **001** Economic calendar | | | | | | | | | | |
| **002** Central bank officials | | | | | | | | | | |
| **003** Scheduled monitoring | R | R | | s | s | | | | | |
| **004** Channel gateway and Telegram | | | | | | | | | | |
| **005** WhatsApp | | | | R | | | | | | |
| **006** Accounts and plans | | | | | | | | | | |
| **007** Plan limits | | | | | | R | | | | |
| **008** Enterprise-only connectors | | | | | | R | | | | |
| **009** Organizations and collaboration | | | | | | R | | | | |
| **010** QR invitations | | | | | | | | | R | |

## Notes on each dependency

- **003 needs 001 and 002.** A monitor runs either the officials check from 002 or a digest of the calendar from 001.
- **003 works with 004 and 005.** A monitor's results go to whatever delivery targets the automation names. Before a chat app is linked they land in the thread and as push notices; after 004 or 005 the same monitor can deliver to Telegram or WhatsApp with no code change.
- **005 needs 004.** WhatsApp is a second app inside the gateway that 004 builds.
- **007, 008 and 009 need 006.** Each reads the plan or organization that the accounts pack serves. They do not depend on each other and can be done in any order.
- **010 needs 009.** An invitation adds a person to an organization, which 009 creates.

## What each SPEC rests on in the existing code

| SPEC | Existing modules it extends or calls |
|---|---|
| 001 | `src/server/app/calendar.py`, `src/server/models/calendar.py`, `FMPClient.get_economic_calendar`, the earnings calendar's Redis cache, the Desk page in `web/packs/desk/` |
| 002 | The desk pack (`packs/desk/`): its tool set, migration chain, routes and the `event-forecast` skill bundle as the pattern; the agent's `WebFetch`, `WebSearch` and X API tools |
| 003 | Automations (`src/server/app/automations.py`, `src/server/models/automation.py`), the calls pack's Briefings (`web/packs/calls/briefings.ts`) as the pattern, the `DeliveryPicker` component |
| 004 | The gateway client: `src/tools/messaging/tools.py`, `src/server/services/channel_settings.py`, `src/server/services/automation_delivery.py`, `src/server/services/automations/delivery.py`, `src/server/services/app_cli.py`; the inbound turn routes in `src/server/app/threads/messaging.py`; the `langalpha-doc` pages on chat apps |
| 005 | The gateway from 004; the chat-app name lists in `surface.py`, `automation_delivery.py` and `messageDelivery.ts` |
| 006 | `src/server/services/platform_client.py`, `src/server/services/membership.py`, `src/server/dependencies/usage_limits.py`, the `PlanPanel` settings panel, the admin pack's operator check |
| 007 | The fixed caps in `src/server/database/user_skills.py`, `src/server/database/mcp_servers.py`, `src/server/services/subagents/rules.py`; run admission in `src/server/services/subagent_run_coordinator.py` |
| 008 | `MCPAudience` (`src/harness/config/core.py`), `src/server/services/mcp_audience.py`, `AudienceSource` in `src/server/pack_api/relay.py`, the institutional pack |
| 009 | Shared workspaces (`src/server/services/shared_workspaces/`), thread visibility, `src/server/services/account_contract.py`, the feature flags `teams` and `shared_workspaces` |
| 010 | The accounts pack from 006 and 009, `web/src/api/invitations.ts`, the Setup step that redeems an access code, `src/server/database/share_codes.py` for minting codes |
