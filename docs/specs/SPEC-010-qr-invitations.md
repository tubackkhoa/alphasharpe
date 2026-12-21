# SPEC-010: QR-code invitations

Work rules for every SPEC are in [the roadmap](../roadmap/implementation-roadmap.md#rules-for-every-implementation-session).

### 1. Objective

Let a member who manages an organization invite someone by showing them a QR code. Scanning it opens the app, and after signing in or signing up the person joins the organization.

### 2. Requirements

- An invitation is presented as a QR code, and also as a link that can be copied.
- Scanning the code and completing sign-in adds the person to the inviter's organization, and optionally to one team.
- An invitation can expire, be limited in uses and be revoked.

### 3. Existing Codebase Integration

**Reuse**

- The accounts pack: organizations, members and teams from SPEC-009, and its `membership-changed` call.
- `web/src/api/invitations.ts`, which already calls `POST /api/auth/invitations/redeem` on the account service, and the Setup step that uses it for an access code (`web/src/pages/Setup/steps/MethodStep.tsx`). Check what request and response it expects before reusing the path.
- `mint_share_code` in `src/server/database/share_codes.py`, as the pattern for a short unguessable code, and `PUBLIC_APP_URL` for building the link.
- Supabase sign-in and `POST /auth/sync`, which create the user row.
- The shared-workspace members dialog (`web/src/components/sharedWorkspaces/MembersDialog.tsx`) as the place a manager already goes to add people.

**Extend**

- `packs/accounts/`: an invitations table, routes to create, list, revoke and redeem.
- `web/packs/accounts/`: an Invite dialog with the QR code.

**New**

- One small QR rendering dependency in the web app. Nothing in the repo draws a QR code today; choose a maintained library that renders to SVG, and add no server-side QR code.

**Considerations**

- A person who scans the code is usually not signed in, and may have no account. The code must survive the sign-in or sign-up redirect and be redeemed afterwards, once.
- Redeeming grants membership, so treat the code as a credential: unguessable, short-lived by default, counted under a lock, and never logged.
- A user belongs to at most one organization (SPEC-009). Redeeming while already in another organization is refused with a clear message.
- The existing access-code redemption in Setup must keep working, or be shown to be unused on this deployment before its path is taken over.

### 4. Scope

- Table: code, organization, optional team, role granted, created by, expiry, maximum uses, use count, revoked.
- Routes: create (organization managers and operators only), list the organization's invitations, revoke, and redeem for the signed-in user. Defaults: expires in seven days, one use.
- The link `{PUBLIC_APP_URL}/?invite=<code>` and a landing step that keeps the code through sign-in and redeems it, then shows which organization the person joined.
- The Invite dialog: the QR code, the link with a copy button, expiry and use count, and a list of open invitations with revoke.
- An entry point to the dialog from where a manager adds members.

### 5. Out of Scope

- Sending invitations by email, Telegram or WhatsApp.
- Inviting a person directly into one shared workspace; workspaces are reached through the organization or a team, as today.
- Invitations that grant a plan.
- QR codes for anything other than invitations.
- Scanning a QR code inside the app; the phone's camera opens the link.

### 6. Dependencies

- Prerequisite SPECs: 009 (and through it 006).
- Existing: Supabase sign-in; `PUBLIC_APP_URL` set to the public address.

### 7. Implementation Tasks

1. Read `web/src/api/invitations.ts` and `MethodStep.tsx` and decide whether the redeem path is shared with access codes or separate; record the choice.
2. Add the table, store and routes, with the use count updated under a lock.
3. Add the landing step that carries the code through sign-in and redeems it.
4. Add the QR dependency and the Invite dialog.
5. Verify in the running app from a phone: a new person signs up through the code and lands in the organization; an existing signed-in user joins; an expired, revoked and used-up code are each refused.
6. Write the tests below.

### 8. Testing

- Unit: create is refused for a non-manager; defaults applied; revoke.
- Unit: redeem success, expired, revoked, used up, unknown code, and a user already in another organization.
- Integration: two simultaneous redemptions of a single-use code grant one membership.
- Web: the dialog renders a QR code for the link, copies the link and revokes; the landing step keeps the code through sign-in and redeems once.
- Regression: `web/src/pages/Setup/steps/__tests__/MethodStep.test.tsx`, `web/e2e/auth-callback.spec.js`, the SPEC-009 tests, and the unit suite with no packs.

### 9. Acceptance Criteria

- A manager opens the Invite dialog and sees a QR code and a link.
- A person who scans it, signs up and returns is a member of the organization and, if set, the team.
- An expired, revoked or used-up invitation adds no one and says why.
- A single-use code cannot be redeemed twice, even at the same moment.
- The existing access-code step in Setup still works.
- All listed tests, `pnpm typecheck` and `make lint` pass, with and without packs.

### 10. Git Information

- Branch: `feature/010-qr-invitations`
- Base branch: latest `master`
- Suggested commit message: `Accounts pack: invite people to an organization with a QR code`
