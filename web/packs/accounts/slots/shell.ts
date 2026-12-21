import type { ShellPart } from '@/packs/slots/shell';

/**
 * An invitation link (`/?invite=<code>`) is kept through sign-in and opens
 * the Organization section, which redeems it.
 */
const shell: ShellPart = {
  entryParams: { invite: '/settings?tab=organization' },
};

export default shell;
