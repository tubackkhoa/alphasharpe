# SPEC-008: Enterprise-only connectors

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Offer the institutional connectors, Goldman Sachs Marquee, J.P. Morgan DataQuery and Bloomberg, only to users on the enterprise plan. Other users neither see nor can call them.

### 2. Requirements

- Some connectors are available only on the enterprise plan.
- A user without access does not see those connectors or their skills, and the agent acting for them cannot call their tools.
- Access follows the plan: it starts when a user moves to enterprise and ends when they leave it.

### 3. Existing Codebase Integration

A mechanism for restricting a built-in connector to an audience already exists. No server uses it yet; the institutional pack's README only recommends it.

**Reuse**

- `MCPAudience` on `MCPServerConfig` (`src/harness/config/core.py`): `users`, `roles` and `role_source`.
- `src/server/services/mcp_audience.py`: `admitted` and `admits` decide who is offered a server; `withheld_skills` hides a connector's skills with it.
- Where the audience is already applied: the built-in server list (`src/server/app/mcp_builtin.py`), per-turn resolution (`resolve_mcp_config` in `src/server/services/mcp_config.py`), and each call at the egress relay.
- `AudienceSource` (`src/server/pack_api/relay.py`, declared through `ServerPart.audience_sources`): a pack supplies who holds a role. `examples/packs/example/audience.py` is the worked example.
- The institutional pack (`packs/institutional/`) and its three bundles.
- The accounts pack from SPEC-006, which knows each user's plan.

**Extend**

- `packs/accounts/`: declare an audience source whose role `enterprise` is held by users on the enterprise plan.
- The institutional pack's configuration: an audience of that role on its servers.

**Considerations**

- At planning time `MCPAudience` was documented as applying only to credentialed built-in servers reached through the relay. Bloomberg and J.P. Morgan DataQuery fit. Goldman Sachs Marquee is a stdio server that runs inside the user's sandbox, with keys from the environment or the user's vault, so the audience may not reach it. Settle this first (task 1).
- Audiences are set in deployment configuration (`agent_config.<env>.yaml`), and overlays are not committed. Check whether a bundle's `plugin.json` can carry a default audience; if not, ship the setting as a documented snippet in the institutional README.
- A plan change must take effect when the membership cache is cleared, not at restart.

### 4. Scope

- The `enterprise` audience source in the accounts pack.
- The audience on the institutional connectors, so that a deployment running both packs restricts them by default or by one documented setting.
- Whatever the first task shows is needed for Marquee, limited to the smallest change that withholds it and its skill from non-enterprise users.
- A short section in `packs/institutional/README.md` replacing the current per-user recommendation.

### 5. Out of Scope

- Changing the audience mechanism itself, except as the first task requires and after recording it.
- Restricting connectors a user adds themselves; that is the organization policy rule `user_connectors` and is untouched.
- Showing locked connectors with an upgrade prompt. Withheld connectors stay hidden, as the mechanism does today.
- Per-organization connector lists (organization connectors already exist and are separate).

### 6. Dependencies

- Prerequisite SPECs: 006.
- Existing: the institutional pack enabled, with credentials for at least one of its servers to verify against.

### 7. Implementation Tasks

1. **Check the design first.** Read `mcp_audience.py`, `MCPAudience` and the example audience source. Establish whether an audience can be set on each of the three servers, in particular the stdio Marquee server. If it cannot, record the finding and the smallest way to withhold a stdio built-in by audience, and stop for a decision before changing base code.
2. Add the audience source to the accounts pack.
3. Set the audience on the institutional servers, in the bundle if supported, otherwise as a documented configuration snippet.
4. Verify in the running app with one enterprise and one free user: the connector list, the skills offered, a tool call by each, and a plan change in both directions.
5. Update the institutional README.
6. Write the tests below.

### 8. Testing

- Unit: the audience source admits an enterprise user and refuses free, retail and unknown users.
- Unit: for a non-enterprise user the institutional servers are absent from the built-in list and from the resolved per-turn configuration, and their skills are withheld.
- Unit: a relay call to a restricted server by a non-enterprise user is refused.
- Unit: clearing the membership cache changes the answer.
- Regression: `tests/unit/config/test_mcp_audience.py`, `tests/unit/server/services/test_mcp_audience_lookup.py`, `tests/unit/server/app/test_mcp_builtin_audience.py`, `test_egress_relay_audience.py`, `tests/unit/server/test_plugin_withheld_connectors.py`, `tests/unit/packs/institutional/`, and the unit suite with no packs.

### 9. Acceptance Criteria

- An enterprise user sees and can use the institutional connectors.
- A free or retail user sees none of them, is offered none of their skills, and a direct call is refused.
- Moving a user to or from enterprise changes their access without a restart.
- A deployment running the institutional pack without the accounts pack behaves as before.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/008-enterprise-connectors`
- Base branch: latest `master`
- Suggested commit message: `Institutional connectors are offered only on the enterprise plan`
