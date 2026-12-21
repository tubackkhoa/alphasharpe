# Progress tracker

Update this file when a branch is created, when it is ready for review, and after it is merged. Also update the Status column in the [implementation roadmap](implementation-roadmap.md) after a merge.

Status is one of: Not started, In progress, In review, Merged, Blocked.

| SPEC | Feature | Branch | Status | Started | Merged | Merge commit |
|---|---|---|---|---|---|---|
| 001 | Economic calendar | `feature/001-economic-calendar` | Merged | 2026-12-21 | 2026-12-21 | `3ec2f90` |
| 002 | Central bank officials | `feature/002-central-bank-officials` | Not started | | | |
| 003 | Scheduled monitoring | `feature/003-scheduled-monitoring` | Not started | | | |
| 004 | Channel gateway and Telegram | `feature/004-channel-gateway-telegram` | Not started | | | |
| 005 | WhatsApp | `feature/005-whatsapp` | Not started | | | |
| 006 | Accounts and plans | `feature/006-accounts-and-plans` | Not started | | | |
| 007 | Plan limits | `feature/007-plan-limits` | Not started | | | |
| 008 | Enterprise-only connectors | `feature/008-enterprise-connectors` | Not started | | | |
| 009 | Organizations and collaboration | `feature/009-organizations-collaboration` | Not started | | | |
| 010 | QR invitations | `feature/010-qr-invitations` | Not started | | | |

## Notes

Record here, per SPEC, anything the next session needs: a claim in the SPEC that turned out wrong, a fallback that was taken, a decision that is waiting, or work that was deferred.

| Date | SPEC | Note |
|---|---|---|
| 2026-12-21 | 001 | Deployed to alphasharpe.ai (web built locally, server pulled `master`). |
| 2026-12-21 | 001 | Follow-up `feature/001b-calendar-official-schedule` (merge `a10833c`), chosen by the user: the calendar falls back to the publishers' own schedules (`src/packs/finance/economic_schedule.json`, read 2026-12-21, through 2027 where published) wherever FMP has no row, so it is never empty. Schedule rows carry no values; times not stated by the publisher show as to be confirmed. Gaps: no ADP dates (its calendar is script-only), UK CPI only to 2027-01-20, Japan CPI only to 2027-03-19. **Refresh the file yearly** and when those publishers add dates. |
| 2026-12-21 | 001 | **Open:** task 1, the live FMP check, could not run: `FMP_API_KEY` is empty both locally and on the server, so production shows the official schedule only, with no forecast or actual values. Once a key is set, save a live read as the classifier's fixture (`tests/unit/packs/finance/test_economic_events.py` uses FMP's published naming for now) and confirm all eight event types appear. |
| 2026-12-21 | 001 | Pre-existing on `master`, not touched: `test_docstrings_match_tuned_lock` and `test_the_committed_catalog_is_what_the_code_says` fail. |
| 2026-12-21 | all | Test rule 8 in the roadmap changed to a fast gate (about 1 minute) plus one full run per branch, at the user's request. |
