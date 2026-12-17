import parts from 'virtual:packs/landing';
import { KeyOwners } from '@/packs/merge';
import type { LandingPart } from '@/packs/slots/landing';

function packLanding(): LandingPart | null {
  const owners = new KeyOwners('landing');
  let found: LandingPart | null = null;
  for (const { pack, part } of parts) {
    owners.claim('landing', pack);
    found = part;
  }
  return found;
}

/** The selected pack's sign-in page, or null for base's market tape. Fixed for the build. */
export const LANDING = packLanding();
