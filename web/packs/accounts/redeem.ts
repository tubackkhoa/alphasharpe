import { redeemInvitation, refusalOrgName, refusalReason, type RefusalReason, type Redeemed } from './api';

export type Outcome =
  | { kind: 'joined'; redeemed: Redeemed }
  | { kind: 'refused'; reason: RefusalReason; orgName: string | null };

/** A fresh sign-up can arrive before its user row is written; asked again this many times. */
const NOT_READY_TRIES = 5;
const NOT_READY_WAIT_MS = 1500;

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Redeem `code`, asking again while the server says the account is still being set up. */
export function redeemWithRetry(code: string, tries = NOT_READY_TRIES, waitMs = NOT_READY_WAIT_MS): Promise<Outcome> {
  return redeemInvitation(code).then(
    (redeemed): Outcome => ({ kind: 'joined', redeemed }),
    (err: unknown): Outcome | Promise<Outcome> => {
      const reason = refusalReason(err);
      if (reason === 'not_ready' && tries > 1) return wait(waitMs).then(() => redeemWithRetry(code, tries - 1, waitMs));
      return { kind: 'refused', reason, orgName: refusalOrgName(err) };
    },
  );
}
