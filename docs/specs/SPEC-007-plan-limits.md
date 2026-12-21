# SPEC-007: Plan limits for skills, connectors and subagents

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Limit how many skills, connectors and subagents a user may have, and how many subagents may run at once, according to their plan.

### 2. Requirements

- Per plan, a limit on: custom skills, connectors (MCP servers) a user adds, custom subagents, and subagents running at the same time.
- A user who reaches a limit is told so and can add no more; nothing they already have is removed.
- The app shows the limit that applies to the user.

### 3. Existing Codebase Integration

Fixed caps already exist for each of these. They are constants, the same for every user, and none reads the plan. This SPEC makes the number depend on the plan and leaves the enforcement where it is.

**Reuse**

- Skills: `MAX_SKILLS_PER_USER` in `src/server/database/user_skills.py`, enforced in `_check_skill_caps` under a per-user advisory lock, raised as `SkillCapReached` and mapped to a 409 in `src/server/services/user_skills/store.py`. Plugin installs check it in `src/server/services/plugins/skill_fanout.py`. `GET /api/v1/skills/limits` reports it.
- Connectors: `MAX_CATALOG_SERVERS_PER_USER` in `src/server/database/mcp_servers.py`, enforced in `create_catalog_server` and in `refuse_unplaceable` (`src/server/services/mcp_catalog.py`), and checked by imports and plugin installs. The server list returns `max_servers`.
- Custom subagents: `MAX_CUSTOM` in `src/server/services/subagents/rules.py`, enforced in `validate_new_name`. `GET /api/v1/subagents` returns `limits.max_custom`.
- Running subagents: `SubagentRunCoordinator.start_task_run` (`src/server/services/subagent_run_coordinator.py`) already refuses a run with `ClaudeCodeCapError`, counted under an advisory lock in `src/server/database/runs/subagent_runs.py` and surfaced to the harness as `TaskRunRejected`. That cap is per computer and only for Claude Code. `DEFAULT_MAX_CONCURRENT_TASK_UNITS` in `src/harness/agent/agent.py` is only a number in the prompt and is not enforced.
- `membership.access_tier(user_id)` for the user's plan.
- The web surfaces that already show these caps: `web/src/pages/Plugins/components/McpServers.tsx`, `subagents/SubagentNew.tsx`, `skillUploadProblems.ts`.

**New**

- A `plan_limits` block in `config.yaml`: for each tier, the four numbers.
- One small server module, `src/server/services/plan_limits.py`, that returns the four limits for a user.

**Considerations**

- This is a base server change, not a pack: the caps are enforced in base code, and the pack contract has no limit hook.
- When the plan is unknown (no account service, or an outage) the limits are today's constants, so a deployment without plans behaves as before. Today's constants are also the ceiling: no plan may exceed them.
- A limit resolver that a request path reads must hold no process state of its own; `membership` already caches in Redis.
- The numbers are a product decision that was not supplied. Ship clearly marked placeholders and name them in the progress tracker.

### 4. Scope

- The `plan_limits` config block and the resolver, with the fallback and ceiling above.
- Use the resolved number in place of the constant at each enforcement point listed, including the plugin and import paths.
- A new cap on subagent runs in progress per user, checked in the same place and the same way as the Claude Code cap, and refused through the same path so the agent is told the run was not started.
- Pass the user's concurrency limit to the prompt in place of the fixed `DEFAULT_MAX_CONCURRENT_TASK_UNITS`, so the agent is not told to launch more than it may. The harness receives the number from its caller; it must not import the server.
- The three existing limit responses return the user's number, and the existing refusals say which plan limit was reached.

Placeholder numbers, to be replaced:

| Plan | Custom skills | Connectors | Custom subagents | Subagents at once |
|---|---|---|---|---|
| Free (0) | 5 | 3 | 2 | 1 |
| Retail (1) | 30 | 15 | 10 | 3 |
| Enterprise (2) | 200 | 100 | 20 | 8 |

### 5. Out of Scope

- Removing or disabling anything a user already has above a new limit.
- Limits on built-in skills, built-in connectors or built-in subagents.
- Which connectors a plan may use (SPEC-008).
- Workflow run caps (`WorkflowOrchestrationConfig`), plugin counts and organization connector counts.
- Upgrade prompts or payment links.

### 6. Dependencies

- Prerequisite SPECs: 006 (a plan exists at run time). The code can be built and unit-tested with a stubbed tier.
- Existing: the caps and enforcement points above.

### 7. Implementation Tasks

1. Confirm each enforcement point listed and find any the list missed by searching for the four constants.
2. Add the config block, its model and the resolver.
3. Replace the constant with the resolved number at each point for skills, connectors and custom subagents.
4. Add the per-user running-subagent cap and its refusal; check how the agent reads the refusal in a real turn.
5. Feed the concurrency number to the prompt variable.
6. Update the limit responses and refusal messages; adjust the web texts if they hard-code a number.
7. Verify in the running app as a free user: reach each limit, see the refusal, confirm existing items remain.
8. Write the tests below.

### 8. Testing

- Unit: the resolver per tier, unknown tier, missing config, and a configured number above the ceiling.
- Unit: each enforcement point refuses at the plan's number and allows one below it; the plugin and import paths included.
- Unit: the running-subagent cap, and that a finished run frees a slot.
- Unit: a user already above a lowered limit keeps their items and is refused only on adding.
- Integration: the running-subagent count under the advisory lock with two concurrent starts.
- Regression: `tests/unit/server/app/test_skills_limits.py`, `test_mcp_catalog.py`, `tests/unit/server/services/test_plugin_skill_fanout.py`, `test_plugin_subagent_fanout.py`, `test_subagent_run_coordinator_cli_cap.py`, `tests/unit/server/services/llm/test_user_subagents_resolve.py`, `tests/unit/harness/agent/test_subagent_access_limits.py`, `tests/unit/test_layer_boundaries.py`, `tests/unit/test_harness_alone.py`.

### 9. Acceptance Criteria

- A free, a retail and an enterprise user each meet their own limit for skills, connectors, custom subagents and running subagents.
- With no account service, every limit equals today's constant.
- A refused add leaves existing items untouched and names the limit.
- The harness still imports nothing from the server.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/007-plan-limits`
- Base branch: latest `master`
- Suggested commit message: `Plan limits: skills, connectors and subagents capped by the user's plan`
