# SPEC-003: Scheduled monitoring

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Let a user set up a monitor that runs on a schedule they choose, checks followed central bank officials or the upcoming economic calendar, and sends them what is new.

### 2. Requirements

- Recurring monitoring with a schedule the user configures: how often, at what time, in which time zone.
- Two kinds of monitor: followed officials (SPEC-002) and a digest of upcoming calendar events (SPEC-001).
- The user chooses where results are delivered, and can pause, resume, edit and delete a monitor.

### 3. Existing Codebase Integration

**Reuse**

- Automations do all of the scheduling and delivery. An automation has a cron expression, an IANA time zone, an instruction, a workspace, a thread strategy and `delivery_config.methods` (`src/server/models/automation.py`, routes in `src/server/app/automations.py`). The scheduler, executor, pause and resume, failure handling and result delivery already exist.
- The calls pack's Briefings (`web/packs/calls/briefings.ts` and `web/packs/calls/tools/Briefings.tsx`) is the pattern to copy: a web-only feature that builds ordinary cron automations from a few choices (`cronOf`, `instructionOf`) and tags them with a metadata key so it can list its own.
- `DeliveryPicker` (`web/src/pages/Automations/components/`) and `GET /api/v1/automations/delivery-options` for choosing where results go.
- The cron helpers in `web/src/pages/Automations/utils/`.

**Extend**

- `web/packs/desk/`: a Monitors section on the Central banks tab.

**New**

- A small module in `web/packs/desk/` that turns a monitor's choices into an automation and back, tagged with the metadata key `desk_monitor`.

**Considerations**

- This needs no server change, no new trigger type and no new table. A monitor is an automation; it also appears on the Automations page, which is intended.
- An automation must target a workspace the user owns, so a monitor cannot run in a shared workspace. Default to Home.
- A monitor's instruction tells the agent to load the `central-bank-watch` skill, or to read the calendar with `get_economic_calendar`, and to send only what is new since the last run.
- Results reach chat apps through the automation's delivery targets. Until SPEC-004 or SPEC-005 is merged and the user links an app, results land in the monitor's thread and as push notices.

### 4. Scope

- A Monitors section listing the user's monitors with their schedule, next run, last result and state.
- A form to create and edit a monitor: kind (officials or calendar), what to watch (banks and officials, or event types), cadence, time, time zone, workspace (default Home), delivery targets.
- Cadence presets: every hour on weekdays, every four hours, daily at a chosen time, weekdays at a chosen time, weekly; plus a custom cron. Refuse anything more frequent than every 15 minutes.
- Pause, resume, run now and delete, through the existing automation routes.
- The two instruction templates.

### 5. Out of Scope

- Any change to the automation scheduler, executor, models or routes.
- A new automation trigger type, such as firing a set time before an event.
- Building chat-app delivery (SPEC-004, SPEC-005).
- Monitors in shared workspaces.

### 6. Dependencies

- Prerequisite SPECs: 001 (calendar categories for the digest) and 002 (the skill and the follow list).
- Existing: automations; the desk pack.
- Works with: 004 and 005, with no code change here.

### 7. Implementation Tasks

1. Read `web/packs/calls/briefings.ts` and `Briefings.tsx`, and how they call the automation API.
2. Confirm with a real run that an automation in Home can load the `central-bank-watch` skill and use the desk tools. If the Home role cannot, default the monitor to a workspace instead and record the finding.
3. Write the monitor module: choices to cron and instruction, and automation back to choices.
4. Build the Monitors section and form, reusing `DeliveryPicker`.
5. Create one monitor of each kind in the running app, trigger it, and confirm the result arrives and a second run with nothing new stays short.
6. Write the tests below.

### 8. Testing

- Web unit: cadence to cron for every preset, the 15-minute floor, and the round trip from automation to form.
- Web unit: the section lists only automations tagged `desk_monitor`, and pause, resume and delete call the right routes.
- Regression: `web/src/pages/Automations/__tests__/`, the calls pack's Briefings tests, `web/packs/desk/__tests__/`.

### 9. Acceptance Criteria

- A user can create an officials monitor and a calendar monitor with a chosen cadence, time and time zone.
- The monitor runs at the scheduled time and its result appears in its thread and at every chosen delivery target that is available.
- Pause, resume, edit, run now and delete work from the Desk page.
- No file under `src/` changes.
- All listed tests, `pnpm typecheck` and `make lint` pass.

### 10. Git Information

- Branch: `feature/003-scheduled-monitoring`
- Base branch: latest `master`
- Suggested commit message: `Desk: scheduled monitors for central bank officials and the economic calendar`
