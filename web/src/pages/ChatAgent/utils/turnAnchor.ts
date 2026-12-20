/**
 * The URL fragment that names one turn of a thread, `#turn-3` for the third
 * question, so a link can open a conversation at that question. Numbered from
 * one, as a reader counts; the turn index underneath is the server's, from zero.
 */
const PREFIX = 'turn-';

/** The element id, and fragment, of the question that opens `turnIndex`. */
export function turnAnchorId(turnIndex: number): string {
  return `${PREFIX}${turnIndex + 1}`;
}

/** The turn index a fragment names (`#turn-3` → 2), or null for any other fragment. */
export function parseTurnAnchor(hash: string): number | null {
  const match = /^#?turn-([1-9]\d{0,5})$/.exec(hash.trim());
  return match ? Number(match[1]) - 1 : null;
}
