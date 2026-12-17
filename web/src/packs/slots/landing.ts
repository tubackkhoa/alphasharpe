import type { ComponentType } from 'react';

/**
 * A pack's sign-in page, from `src/packs/<name>/slots/landing.tsx`: what the
 * page shows beside the sign-in form in place of base's market tape. One pack
 * at most. The page runs before sign-in, outside the app shell, so it follows
 * the build's packs, never the server's.
 */
export interface LandingPart {
  /** Drawn in the visual pane; it is page content, so it stays in the reading order. */
  Visual: ComponentType;
  /** Added to the page's root, so the pack's stylesheet can restyle the page around it. */
  className?: string;
}
