import type { EconomicEvent, EventCategory } from '../api';

/** Days before and after today the calendar shows. */
export const PAST_DAYS = 7;
export const AHEAD_DAYS = 14;

const pad = (n: number) => String(n).padStart(2, '0');

/** A local calendar day, `YYYY-MM-DD`. */
export function localDayOf(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** `day` moved by `n` days, both local `YYYY-MM-DD`. */
export function shiftDay(day: string, n: number): string {
  const [y, m, d] = day.split('-').map(Number);
  return localDayOf(new Date(y, m - 1, d + n).getTime());
}

/** The window to ask for around `today`. */
export function calendarWindow(today: string): { from: string; to: string } {
  return { from: shiftDay(today, -PAST_DAYS), to: shiftDay(today, AHEAD_DAYS) };
}

/** FMP's `YYYY-MM-DD HH:MM:SS`, which is UTC, as epoch milliseconds; NaN when unreadable. */
export function eventTime(date: string): number {
  const iso = date.trim().replace(' ', 'T');
  return Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
}

export interface CalendarDay {
  /** Local `YYYY-MM-DD`. */
  day: string;
  events: { event: EconomicEvent; at: number }[];
}

/**
 * The events in `shown`, grouped by the reader's local day, oldest first, each
 * day in time order. Rows whose time cannot be read are left out.
 */
export function groupByDay(events: readonly EconomicEvent[], shown: ReadonlySet<EventCategory>): CalendarDay[] {
  const days = new Map<string, CalendarDay>();
  for (const event of events) {
    if (!event.category || !shown.has(event.category)) continue;
    const at = eventTime(event.date);
    if (Number.isNaN(at)) continue;
    const day = localDayOf(at);
    const entry = days.get(day) ?? { day, events: [] };
    entry.events.push({ event, at });
    days.set(day, entry);
  }
  return [...days.values()]
    .sort((a, b) => a.day.localeCompare(b.day))
    .map((d) => ({ ...d, events: d.events.sort((a, b) => a.at - b.at) }));
}
