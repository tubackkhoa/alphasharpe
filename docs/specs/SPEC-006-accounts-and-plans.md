# SPEC-006: Accounts pack with free, retail and enterprise plans

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Give every user one of three plans, free, paid retail or enterprise, and make the server's existing plan gates act on it. An operator assigns the plan.

### 2. Requirements

- Three plans: free, paid retail, enterprise.
- Every user has exactly one plan; new users start on free.
- An operator can see and change a user's plan.
- A user can see their own plan.
- The plan is available to the rest of the server so that features can be limited by it (SPEC-007, SPEC-008).

### 3. Existing Codebase Integration

The server already asks an external account service for each user's plan and acts on the answer. That service is not in this repo and this deployment sets no `PLATFORM_SERVICE_URL`, so `platform_gating_active()` (`src/server/services/platform_client.py`) is false and every gate is skipped. There is no plan table in the database and no named plan anywhere. This SPEC supplies the missing side.

**Reuse, unchanged**

- `call_validate` (`platform_client.py`): `POST {PLATFORM_SERVICE_URL}/api/auth/validate`, answering with `access_tier`, `plan_display_name`, scopes and quotas.
- `src/server/services/membership.py`: caches the answer in Redis for five minutes; `access_tier(user_id)`; `forget_membership`, reached by `POST /users/me/membership-changed` with the service token.
- The gates in `src/server/dependencies/usage_limits.py` (chat admission, credit, computer count, computer size and always-on scopes) and the tier checks for models, web search and feature flags (`FeatureGate.PLAN` with `min_tier` in `src/config/features.py`).
- `GET /users/me` returns `access_tier` and `plan_display_name`; `web/src/pages/Settings/panels/PlanPanel.tsx` shows them.
- The admin pack (`packs/admin/`) for how an operator is recognised and how users are listed.

**New**

- A pack `accounts` in `packs/accounts/` (web in `web/packs/accounts/`) that is the account service: the routes the server calls under `PLATFORM_SERVICE_URL`, a migration chain with a plan assignment per user, and an operator page. The deployment points `PLATFORM_SERVICE_URL` at the backend's own address plus the pack's route prefix.
- Plan definitions in the pack's configuration: for each plan its `access_tier` (free 0, retail 1, enterprise 2), display name, scopes and quotas.

**Considerations**

- Setting `PLATFORM_SERVICE_URL` switches on every caller of that address at once, and some fail closed. The callers found at planning time are: `/api/auth/validate` (`platform_client.py`, `src/server/auth/pats.py`), `/api/auth/billing/leases/*` (`src/server/services/credit_gate_port.py`), `/api/auth/teams/` (`src/server/services/shared_workspaces/teams.py`), `/api/auth/connectors/credential` (`src/server/services/org_connectors.py`), `/api/auth/data-tokens/computer*` (`src/server/services/data_tokens.py`), `/api/auth/connect/verify` (`src/server/auth/oauth_resource.py`) and the calls in `src/server/services/reports.py`. The pack must answer each one, even if only with "allowed" or "none".
- No billing is in the requirements. Credit and lease requests are granted; nothing is charged or metered by plan.
- With gating on, a user with no own model key needs a tier of 0 or more to chat, and models carrying a `tier` in the manifest are filtered by plan. Free must keep working end to end.
- The pack owns plan data. The rest of the server keeps reading it through `membership`, not from the pack's tables.

### 4. Scope

- The `accounts` pack with every route listed above. `validate` answers from the user's plan; the others answer in the most permissive form that is correct for a deployment with no billing, no organization and no teams (SPEC-009 fills in organizations and teams).
- A plan assignment table and store; new users default to free.
- Plan definitions for the three plans, with scopes and quotas chosen so that today's behaviour for existing users does not get narrower without a decision: list what each plan grants in the pack README.
- An operator page listing users with their plan and a control to change it, behind the admin pack's operator check. A change clears the cached membership through the existing `membership-changed` route.
- The user's plan visible in `PlanPanel`, with no upgrade or payment link.
- The pack README: enabling it and setting `PLATFORM_SERVICE_URL`.

### 5. Out of Scope

- Payment, checkout, invoices, credits and usage metering by plan.
- Limits on skills, connectors and subagents (SPEC-007).
- Connector access by plan (SPEC-008).
- Organizations, teams and invitations (SPEC-009, SPEC-010); `validate` returns no organization in this SPEC.
- Changing any gate in `src/`. If a gate must change for a plan to work, record it and stop.

### 6. Dependencies

- Prerequisite SPECs: none.
- Existing: `HOST_MODE=platform`, `INTERNAL_SERVICE_TOKEN`, the admin pack.
- Depended on by: SPEC-007, SPEC-008, SPEC-009.

### 7. Implementation Tasks

1. **Check the design first.** List every use of `PLATFORM_SERVICE_URL` in `src/` and `web/src/`, with the request it sends and the response it expects, and compare with the list above. Confirm that a pack route can serve the backend's own account calls: reachable on the backend's address, guarded by the service token, with no request waiting on itself. If this fails, record it and stop; the fallback is a small standalone service beside the backend, like `brokers/exness_mcp/`, with the same routes.
2. Create the pack, its migration chain, the assignment table and the plan definitions.
3. Implement `validate`, then each of the other routes.
4. Turn it on locally and run the app as a free, a retail and an enterprise user: sign in, chat, create a computer, run an automation, open Settings. Fix what a plan wrongly blocks by adjusting the plan's scopes and quotas.
5. Build the operator page and confirm a plan change takes effect without waiting for the cache.
6. Write the tests below.

### 8. Testing

- Unit: `validate` per plan, the default for a new user, an unknown user, and each `check_quota` kind the server sends.
- Unit: each of the other routes answers in the shape its caller parses.
- Unit: only an operator can change a plan; a change calls `membership-changed`.
- Integration: the pack's migrations.
- Web: the operator page; `PlanPanel` shows the plan name.
- Regression: `tests/unit/server/dependencies/test_usage_limits.py`, `test_plan_spec_tier.py`, `tests/unit/server/app/test_threads_plan_gate.py`, `test_threads_credit_gate.py`, `tests/unit/server/services/test_credit_gate_port.py`, `tests/unit/server/services/test_account*.py`, `tests/unit/packs/admin/`, and the unit suite with no packs.

### 9. Acceptance Criteria

- With the pack enabled and `PLATFORM_SERVICE_URL` set, `GET /users/me` returns tier 0, 1 or 2 and the plan's name for a free, retail or enterprise user.
- A new user is on free and can sign in and complete a chat turn.
- An operator changes a user's plan and the user sees the new plan on their next request.
- No call to `PLATFORM_SERVICE_URL` made by the server goes unanswered or fails in normal use.
- With the pack disabled and `PLATFORM_SERVICE_URL` unset, the app behaves exactly as before.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/006-accounts-and-plans`
- Base branch: latest `master`
- Suggested commit message: `Accounts pack: free, retail and enterprise plans served to the existing plan gates`
