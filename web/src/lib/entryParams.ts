/**
 * Query parameters the app may be opened with (`/?<name>=<value>`) that a
 * pack takes once the person is signed in, each with the in-app page that
 * takes it (`ShellPart.entryParams`): an invitation link, say.
 *
 * A sign-in can leave the page it started on (an emailed link opens a new
 * tab, a provider's sign-in comes back to the root), so the value is kept in
 * this browser when the app loads, for a day, and the first signed-in visit
 * to the app's entry (`RootRedirect`) opens the pack's page with the
 * parameter added, then forgets it. One is kept at a time: the latest.
 */
import type { OfferedPacks } from '@/packs/offered';
import { inAppPath } from './inAppPath';

export interface EntryParam {
  /** The pack that declared it, which must be offered for its page to open. */
  pack: string;
  name: string;
  /** The in-app page that takes it, which gets `name=<value>` added. */
  page: string;
}

const KEY = 'entry-param';
const TTL_MS = 24 * 60 * 60 * 1000;
/** Longer than any code a pack hands out; anything past it is not one. */
const MAX_VALUE = 256;

interface Kept {
  name: string;
  value: string;
  at: number;
}

/** Keep the first declared parameter the address carries; called once as the app loads. */
export function keepEntryParams(
  params: readonly EntryParam[],
  search: string = window.location.search,
  now: number = Date.now(),
): void {
  if (params.length === 0 || !search) return;
  const query = new URLSearchParams(search);
  for (const { name } of params) {
    const value = query.get(name)?.trim();
    if (!value || value.length > MAX_VALUE) continue;
    try {
      localStorage.setItem(KEY, JSON.stringify({ name, value, at: now } satisfies Kept));
    } catch {
      // No storage: the parameter still works while the address keeps it.
    }
    return;
  }
}

/**
 * The page to open for the kept parameter, with it added, or null when none
 * is kept, it is older than a day, no pack of this build declares it, or the
 * server does not run that pack. Reads only; `forgetEntryParam` drops it.
 */
export function keptEntryPage(
  params: readonly EntryParam[],
  offered: OfferedPacks,
  now: number = Date.now(),
): string | null {
  let kept: Kept;
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    kept = JSON.parse(raw) as Kept;
  } catch {
    return null;
  }
  if (typeof kept?.value !== 'string' || typeof kept.at !== 'number' || now - kept.at > TTL_MS || kept.at > now) {
    return null;
  }
  const param = params.find((p) => p.name === kept.name);
  if (!param || !offered.has(param.pack)) return null;
  const page = inAppPath(param.page);
  if (!page) return null;
  const [path, hash = ''] = page.split('#', 2);
  const joiner = path.includes('?') ? '&' : '?';
  return `${path}${joiner}${encodeURIComponent(param.name)}=${encodeURIComponent(kept.value)}${hash ? `#${hash}` : ''}`;
}

export function forgetEntryParam(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // Nothing kept without storage.
  }
}
