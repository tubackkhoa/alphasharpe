# SPEC-009: Organizations, teams and shared work

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Let people who belong to the same organization work together: share a workspace, and share a task (a thread) with the other members so they can read it and continue it.

### 2. Requirements

- Users collaborate with other users.
- A user can share a task with collaborators.
- An operator groups users into an organization, with teams inside it.

### 3. Existing Codebase Integration

Collaboration is already built in the server and the web app, and is switched off. Shared workspaces need an organization and teams, which come from the account service that this deployment did not have before SPEC-006. This SPEC makes the accounts pack supply them and proves the existing feature end to end. It adds no new collaboration model.

**Reuse, unchanged**

- Shared workspaces: `src/server/services/shared_workspaces/`, routes in `src/server/app/shared_workspaces.py`, tables from migrations 141 to 149. Roles are `manager` and `member`. A member is added by email and must already belong to the organization; a workspace can also be opened to everyone in the organization or to one team.
- Sharing a task: a thread in a shared workspace is private to the person who started it until they share it (`PUT /api/v1/threads/{id}/visibility`, `thread_visibility.py`). Once shared, every member can open it and send turns, each running as its sender.
- Read-only share links for threads and files (`src/server/app/share_links.py`, `src/server/app/threads/sharing.py`) with a `public` or `organization` audience.
- The account contract the server parses: `src/server/services/account_contract.py` (`Org`, `Group`, `Team`, `ACCOUNT_CONTRACT`), read through `membership` and `src/server/services/account.py`.
- Team rosters: `src/server/services/shared_workspaces/teams.py` calls `/api/auth/teams/` on the account service.
- Feature flags `teams`, `shared_workspaces` and `shared_workspaces_member_context` (`src/config/features.py`), granted to a user through their organization's `features` block. The policy rule `shared_workspaces.create` (`src/server/services/policy.py`).
- The web side: `web/src/components/sharedWorkspaces/`, `ThreadSharePanel`, the shared section of the workspace gallery.

**Extend**

- `packs/accounts/`: organizations, their members and teams; the organization, groups, features, policy and teams blocks in `validate`; the team roster route.
- The accounts operator page: create an organization, add and remove members, create teams, set a member's role.

**Considerations**

- The blocks must match what `account_contract.py` parses for the contract version it declares. Build the answers from that file and `tests/unit/server/services/test_account_contract.py`, not from this SPEC.
- A shared workspace lives on a cloud computer of its own, owned by a holder account. Confirm which sandbox providers on this deployment can host one.
- Two limits of the existing feature stay as they are and should be stated to users, not worked around: an automation cannot target a shared workspace, and the agent's messaging tools are refused there.

### 4. Scope

- Tables in the accounts chain for organizations, memberships (with role) and teams. A user belongs to at most one organization.
- `validate` returns the user's organization, groups, teams and the features `teams` and `shared_workspaces` for members of an organization, and no organization for everyone else.
- The team roster route, in the shape `teams.py` reads.
- The operator page additions above. A membership change clears the affected users' cached membership.
- End-to-end proof with two users in one organization: create a shared workspace, add a member by email, start a thread, share it, have the other member continue it, remove the member.
- Fixes to the accounts pack for whatever that proof uncovers. A defect found in the existing shared-workspace code is recorded, and fixed here only if it blocks the acceptance criteria.

### 5. Out of Scope

- A new way to share or assign work: assigning a task to a named person, due dates, comments or a task board. The requirement is met by sharing a thread with the workspace's members.
- Invitations and QR codes (SPEC-010); here an operator adds members.
- Organization connectors and the organization library, beyond answering their calls as SPEC-006 already does.
- Automations in shared workspaces, and chat-app messaging from them.
- Restricting collaboration to a plan. Any member of an organization may collaborate.

### 6. Dependencies

- Prerequisite SPECs: 006.
- Existing: shared workspaces and thread visibility; a sandbox provider that can host a shared workspace.
- Depended on by: SPEC-010.

### 7. Implementation Tasks

1. Read `account_contract.py`, `account.py`, `teams.py` and `src/server/services/shared_workspaces/service.py` (`_resolve_person`, `active_in`), and write down the exact blocks and routes they expect.
2. Add the tables, store and the new parts of `validate`.
3. Add the team roster route.
4. Extend the operator page.
5. Run the two-user proof in the running app and fix what it finds in the accounts pack.
6. Write the tests below.

### 8. Testing

- Unit: `validate` for a member (organization, teams, features), for a team admin, and for a user with no organization.
- Unit: the answers parse with `account_contract.py` at its declared contract version.
- Unit: the roster route; operator-only changes; cache cleared on change.
- Integration: the accounts migrations; adding a member by email to a shared workspace succeeds for an organization member and fails for an outsider.
- Regression: `tests/unit/server/services/shared_workspaces/`, `tests/integration/test_shared_workspace_*_db.py`, `tests/unit/server/services/test_account*.py`, `tests/unit/server/test_shared_workspace_access_ratchet.py`, the web shared-workspace tests, and the unit suite with no packs.

### 9. Acceptance Criteria

- An operator creates an organization with two members and a team.
- A member creates a shared workspace and adds the other by email; a user outside the organization cannot be added.
- The first member starts a thread and shares it; the second opens it and sends a turn that runs as themselves.
- A removed member loses access to the workspace and its threads.
- Users with no organization see no collaboration features and are otherwise unaffected.
- All listed tests and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/009-organizations-collaboration`
- Base branch: latest `master`
- Suggested commit message: `Accounts pack: organizations and teams, turning on shared workspaces`
