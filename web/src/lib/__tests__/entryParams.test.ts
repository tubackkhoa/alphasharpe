import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ShellPart } from '@/packs/slots/shell';
import { forgetEntryParam, keepEntryParams, keptEntryPage, type EntryParam } from '@/lib/entryParams';

/**
 * A parameter the app was opened with that a pack takes once the person is
 * signed in (an invitation link): kept through sign-in in this browser for a
 * day, then the pack's page opens with it, once.
 */

const INVITE: EntryParam = { pack: 'accounts', name: 'invite', page: '/settings?tab=organization' };
const ALL = { has: () => true };
const NONE = { has: () => false };
const NOW = 1_800_000_000_000;

beforeEach(() => localStorage.clear());

describe('entry params kept through sign-in', () => {
  it('keeps the parameter and opens the pack’s page with it once signed in', () => {
    keepEntryParams([INVITE], '?invite=Ab3dEf6hIj9k', NOW);
    // Read, as the entry does on the first signed-in render, after any number of reloads.
    expect(keptEntryPage([INVITE], ALL, NOW + 60_000)).toBe('/settings?tab=organization&invite=Ab3dEf6hIj9k');
    expect(keptEntryPage([INVITE], ALL, NOW + 60_000)).toBe('/settings?tab=organization&invite=Ab3dEf6hIj9k');
    forgetEntryParam();
    expect(keptEntryPage([INVITE], ALL, NOW + 60_000)).toBeNull();
  });

  it('keeps nothing from an address without a declared parameter', () => {
    keepEntryParams([INVITE], '?code=oauth-code', NOW);
    keepEntryParams([INVITE], '', NOW);
    keepEntryParams([INVITE], `?invite=${'x'.repeat(300)}`, NOW);
    expect(keptEntryPage([INVITE], ALL, NOW)).toBeNull();
  });

  it('lets a later link replace an earlier one', () => {
    keepEntryParams([INVITE], '?invite=first', NOW);
    keepEntryParams([INVITE], '?invite=second', NOW + 1);
    expect(keptEntryPage([INVITE], ALL, NOW + 2)).toBe('/settings?tab=organization&invite=second');
  });

  it('forgets one older than a day', () => {
    keepEntryParams([INVITE], '?invite=abc', NOW);
    expect(keptEntryPage([INVITE], ALL, NOW + 24 * 60 * 60 * 1000 + 1)).toBeNull();
  });

  it('opens nothing where the server does not run the pack or no pack declares it', () => {
    keepEntryParams([INVITE], '?invite=abc', NOW);
    expect(keptEntryPage([INVITE], NONE, NOW)).toBeNull();
    expect(keptEntryPage([], ALL, NOW)).toBeNull();
  });

  it('adds the parameter to a page with no query, encoded', () => {
    const page: EntryParam = { pack: 'p', name: 'ref', page: '/reading' };
    keepEntryParams([page], '?ref=a%20b%26c', NOW);
    expect(keptEntryPage([page], ALL, NOW)).toBe('/reading?ref=a%20b%26c');
  });

  it('never opens a page outside the app', () => {
    const away: EntryParam = { pack: 'p', name: 'go', page: '//evil.test/x' };
    keepEntryParams([away], '?go=1', NOW);
    expect(keptEntryPage([away], ALL, NOW)).toBeNull();
  });
});

describe('the packs’ entry params', () => {
  async function load(...parts: [string, ShellPart][]) {
    vi.resetModules();
    vi.doMock('virtual:packs/shell', () => ({
      default: parts.map(([name, part]) => ({ pack: name, part })),
      usePackGates: () => ({}),
    }));
    return import('@/lib/appRoutes');
  }

  afterEach(() => {
    vi.doUnmock('virtual:packs/shell');
    vi.resetModules();
  });

  it('lists each with its pack', async () => {
    const { ENTRY_PARAMS } = await load(['accounts', { entryParams: { invite: '/settings?tab=organization' } }]);
    expect(ENTRY_PARAMS).toEqual([INVITE]);
  });

  it('refuses a name two packs declare, or one base reads', async () => {
    await expect(load(['a', { entryParams: { x: '/settings' } }], ['b', { entryParams: { x: '/chat' } }])).rejects.toThrow(
      /entry params: "x" is claimed by a and by b/,
    );
    await expect(load(['a', { entryParams: { redirect: '/settings' } }])).rejects.toThrow(/claimed by base and by a/);
  });

  it('refuses a page no route takes', async () => {
    await expect(load(['a', { entryParams: { x: '/nowhere' } }])).rejects.toThrow(/no route takes/);
  });
});
