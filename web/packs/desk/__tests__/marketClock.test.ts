// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { CALENDARS } from '../landing/calendars.generated';
import { rankBoard, spanParts, summarize } from '../landing/board';
import type { Exchange } from '../landing/exchanges';
import { marketState, sessionOn, zonedInstant, type Calendar } from '../landing/marketClock';

const at = (iso: string) => Date.parse(iso);

describe('marketState', () => {
  it('is open during the regular session and changes at the close', () => {
    // Thursday 10:00 in New York.
    expect(marketState(CALENDARS.XNYS, at('2026-12-17T15:00:00Z'))).toEqual({
      phase: 'open',
      changesAt: at('2026-12-17T21:00:00Z'),
    });
  });

  it('is closed on a holiday and finds the next session past the weekend', () => {
    expect(marketState(CALENDARS.XNYS, at('2026-12-25T15:00:00Z'))).toEqual({
      phase: 'closed',
      changesAt: at('2026-12-28T14:30:00Z'),
    });
  });

  it('is on a break over lunch and resumes at its end', () => {
    // 12:30 in Hong Kong.
    expect(marketState(CALENDARS.XHKG, at('2026-12-17T04:30:00Z'))).toEqual({
      phase: 'break',
      changesAt: at('2026-12-17T05:00:00Z'),
    });
  });

  it('closes early on a short day', () => {
    // Christmas Eve in Hong Kong trades the morning only.
    expect(marketState(CALENDARS.XHKG, at('2026-12-24T04:30:00Z'))).toEqual({
      phase: 'closed',
      changesAt: at('2026-12-28T01:30:00Z'),
    });
  });

  it('opens before the session starts today', () => {
    expect(marketState(CALENDARS.XNYS, at('2026-12-17T12:00:00Z'))).toEqual({
      phase: 'closed',
      changesAt: at('2026-12-17T14:30:00Z'),
    });
  });

  it('trades Sunday to Thursday in Riyadh', () => {
    // Sunday 11:00 in Riyadh, and Friday at the same hour.
    expect(marketState(CALENDARS.XSAU, at('2026-12-20T08:00:00Z')).phase).toBe('open');
    expect(marketState(CALENDARS.XSAU, at('2026-12-18T08:00:00Z')).phase).toBe('closed');
  });

  it('follows daylight saving time', () => {
    // New York is UTC-4 from 14 March 2027, so 09:30 local is 13:30 UTC.
    expect(marketState(CALENDARS.XNYS, at('2027-03-15T13:35:00Z')).phase).toBe('open');
    expect(marketState(CALENDARS.XNYS, at('2026-12-17T13:35:00Z')).phase).toBe('closed');
    expect(zonedInstant('America/New_York', '2027-03-15', 570)).toBe(at('2027-03-15T13:30:00Z'));
  });

  it('assumes the regular week past the end of the table', () => {
    const cal: Calendar = {
      tz: 'UTC', weekdays: [0, 1, 2, 3, 4], open: 480, close: 960,
      holidays: ['2026-01-05'], special: {}, until: '2026-01-31',
    };
    expect(sessionOn(cal, '2026-01-05')).toBeNull();
    expect(sessionOn(cal, '2027-01-04')).toBe(cal);
    expect(sessionOn(cal, '2027-01-03')).toBeNull();
  });
});

describe('rankBoard', () => {
  const exchanges: Exchange[] = [
    { mic: 'SMALL_OPEN', name: 'a', city: 'a', country: 'US', calendar: 'XNYS', capUsdT: 1 },
    { mic: 'BIG_CLOSED', name: 'b', city: 'b', country: 'JP', calendar: 'XTKS', capUsdT: 9 },
    { mic: 'BIG_OPEN', name: 'c', city: 'c', country: 'US', calendar: 'XNYS', capUsdT: 5 },
    { mic: 'LUNCH', name: 'd', city: 'd', country: 'HK', calendar: 'XHKG', capUsdT: 0.5 },
  ];

  it('puts markets in session first, then lunch, then closed, each by market cap', () => {
    // 15:00 UTC: New York trades, Tokyo and Hong Kong are shut.
    expect(rankBoard(at('2026-12-17T15:00:00Z'), exchanges).map((r) => r.exchange.mic)).toEqual([
      'BIG_OPEN', 'SMALL_OPEN', 'BIG_CLOSED', 'LUNCH',
    ]);
    // 04:30 UTC: Tokyo is in its afternoon session (lunch ends 12:30 JST), Hong Kong at lunch.
    expect(rankBoard(at('2026-12-17T04:30:00Z'), exchanges).map((r) => r.exchange.mic)).toEqual([
      'BIG_CLOSED', 'LUNCH', 'BIG_OPEN', 'SMALL_OPEN',
    ]);
  });

  it('counts what trades and names the next to open', () => {
    const now = at('2026-12-17T15:00:00Z');
    const summary = summarize(rankBoard(now, exchanges));
    expect(summary.openCount).toBe(2);
    expect(summary.openCapUsdT).toBe(6);
    expect(summary.next?.exchange.mic).toBe('BIG_CLOSED');
  });

  it('ranks all thirty', () => {
    expect(rankBoard(at('2026-12-17T15:00:00Z'))).toHaveLength(30);
  });
});

describe('spanParts', () => {
  it('rounds up to the minute', () => {
    expect(spanParts(61_000)).toEqual({ d: 0, h: 0, m: 2 });
    expect(spanParts((26 * 60 + 5) * 60_000)).toEqual({ d: 1, h: 2, m: 5 });
  });
});
