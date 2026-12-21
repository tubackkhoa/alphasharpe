// @vitest-environment node
import { describe, expect, it } from 'vitest';
import type { EconomicEvent, EventCategory } from '../api';
import { calendarWindow, eventTime, groupByDay, shiftDay } from '../components/calendar';

const row = (date: string, event: string, category: EventCategory | null): EconomicEvent => ({
  date,
  country: 'US',
  event,
  currency: 'USD',
  previous: null,
  estimate: null,
  actual: null,
  impact: 'High',
  category,
  source: 'fmp',
  time_tba: false,
});

const ALL = new Set<EventCategory>(['fomc', 'boe', 'ecb', 'boj', 'cpi', 'pce', 'nfp', 'adp']);

describe('the calendar window', () => {
  it('runs from a week back to two weeks ahead, across a month and a year', () => {
    expect(calendarWindow('2026-12-21')).toEqual({ from: '2026-12-14', to: '2027-01-04' });
    expect(shiftDay('2027-03-01', -1)).toBe('2027-02-28');
  });
});

describe('eventTime', () => {
  it('reads FMP times as UTC', () => {
    expect(eventTime('2026-12-18 13:30:00')).toBe(Date.parse('2026-12-18T13:30:00Z'));
  });

  it('keeps an offset that is written and is NaN for nonsense', () => {
    expect(eventTime('2026-12-18T13:30:00+01:00')).toBe(Date.parse('2026-12-18T12:30:00Z'));
    expect(eventTime('soon')).toBeNaN();
  });
});

describe('groupByDay', () => {
  // Midday UTC stays on the same day in every zone from -11 to +11.
  const rows = [
    row('2026-12-18 12:30:00', 'Inflation Rate YoY', 'cpi'),
    row('2026-12-17 12:00:00', 'Fed Interest Rate Decision', 'fomc'),
    row('2026-12-18 11:00:00', 'ADP Employment Change', 'adp'),
    row('2026-12-18 12:00:00', '3-Month Bill Auction', null),
    row('not a date', 'Non Farm Payrolls', 'nfp'),
  ];

  it('groups by day, oldest first, each day in time order, leaving out unclassified and unreadable rows', () => {
    const days = groupByDay(rows, ALL);
    expect(days.map((d) => d.day)).toEqual(['2026-12-17', '2026-12-18']);
    expect(days[1].events.map((e) => e.event.event)).toEqual(['ADP Employment Change', 'Inflation Rate YoY']);
  });

  it('keeps only the event types shown', () => {
    const days = groupByDay(rows, new Set<EventCategory>(['fomc']));
    expect(days.flatMap((d) => d.events.map((e) => e.event.category))).toEqual(['fomc']);
  });
});
