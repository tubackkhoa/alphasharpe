// A script file, not a module, like shell.virtual.d.ts beside it.
declare module 'virtual:packs/landing' {
  import type { PackEntry } from '@/packs/types';
  import type { LandingPart } from '@/packs/slots/landing';

  const parts: readonly PackEntry<LandingPart>[];
  export default parts;
}
