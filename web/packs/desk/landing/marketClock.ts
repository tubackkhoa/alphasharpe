/**
 * Whether an exchange is trading at an instant, from the calendar table
 * `scripts/gen_landing_calendars.py` writes. Pure and clock-free: callers pass
 * `now`, so the board re-ranks on `useNow` ticks and the tests pin any moment.
 */

/** One day's session, in minutes after local midnight. */
export interface SessionShape {
  open: number;
  close: number;
  breakStart?: number;
  breakEnd?: number;
}

export interface Calendar extends SessionShape {
  tz: string;
  /** Trading weekdays, Monday as 0. */
  weekdays: number[];
  /** Local dates (`YYYY-MM-DD`) closed on a trading weekday. */
  holidays: string[];
  /** Local dates whose session differs from the regular one. */
  special: Record<string, SessionShape>;
  /** Last date the holidays cover; after it the regular week is assumed. */
  until: string | null;
}

export type CalendarTable = Record<string, Calendar>;

export type Phase = 'open' | 'break' | 'closed';

export interface MarketState {
  phase: Phase;
  /** When the phase next changes (epoch ms), or null when no session is in sight. */
  changesAt: number | null;
}

/** How far ahead a closed market's next open is looked for (covers Lunar New Year). */
const SEARCH_DAYS = 14;

interface LocalParts {
  date: string;
  minute: number;
}

// Time-zone arithmetic, not display: the parts are read back as numbers, so
// the locale is fixed.
const partsFormatters = new Map<string, Intl.DateTimeFormat>();

function partsFormatter(tz: string): Intl.DateTimeFormat {
  let fmt = partsFormatters.get(tz);
  if (!fmt) {
    fmt = new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
    partsFormatters.set(tz, fmt);
  }
  return fmt;
}

function wallClock(tz: string, ms: number): { y: number; mo: number; d: number; h: number; mi: number } {
  const out = { y: 0, mo: 0, d: 0, h: 0, mi: 0 };
  for (const p of partsFormatter(tz).formatToParts(ms)) {
    if (p.type === 'year') out.y = Number(p.value);
    else if (p.type === 'month') out.mo = Number(p.value);
    else if (p.type === 'day') out.d = Number(p.value);
    else if (p.type === 'hour') out.h = Number(p.value) % 24;
    else if (p.type === 'minute') out.mi = Number(p.value);
  }
  return out;
}

function isoDate(y: number, mo: number, d: number): string {
  return `${String(y).padStart(4, '0')}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}

export function localParts(tz: string, ms: number): LocalParts {
  const w = wallClock(tz, ms);
  return { date: isoDate(w.y, w.mo, w.d), minute: w.h * 60 + w.mi };
}

/** The zone's offset from UTC at `ms`, in ms. */
function offsetAt(tz: string, ms: number): number {
  const w = wallClock(tz, ms);
  return Date.UTC(w.y, w.mo - 1, w.d, w.h, w.mi) - Math.floor(ms / 60_000) * 60_000;
}

/** The instant a local wall-clock time names in `tz` (two passes settle a DST edge). */
export function zonedInstant(tz: string, date: string, minute: number): number {
  const [y, mo, d] = date.split('-').map(Number);
  const naive = Date.UTC(y, mo - 1, d, 0, minute);
  const first = naive - offsetAt(tz, naive);
  return naive - offsetAt(tz, first);
}

function addDays(date: string, days: number): string {
  const [y, mo, d] = date.split('-').map(Number);
  const t = new Date(Date.UTC(y, mo - 1, d + days));
  return isoDate(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
}

function weekday(date: string): number {
  const [y, mo, d] = date.split('-').map(Number);
  return (new Date(Date.UTC(y, mo - 1, d)).getUTCDay() + 6) % 7;
}

const holidaySets = new WeakMap<Calendar, Set<string>>();

/** The session on a local date, or null when the market does not open that day. */
export function sessionOn(cal: Calendar, date: string): SessionShape | null {
  const special = cal.special[date];
  if (special) return special;
  let holidays = holidaySets.get(cal);
  if (!holidays) {
    holidays = new Set(cal.holidays);
    holidaySets.set(cal, holidays);
  }
  if (holidays.has(date)) return null;
  if (!cal.weekdays.includes(weekday(date))) return null;
  return cal;
}

export function marketState(cal: Calendar, now: number): MarketState {
  const { date, minute } = localParts(cal.tz, now);
  const today = sessionOn(cal, date);

  if (today && minute >= today.open && minute < today.close) {
    const { breakStart, breakEnd } = today;
    if (breakStart !== undefined && breakEnd !== undefined) {
      if (minute >= breakStart && minute < breakEnd) {
        return { phase: 'break', changesAt: zonedInstant(cal.tz, date, breakEnd) };
      }
      if (minute < breakStart) {
        return { phase: 'open', changesAt: zonedInstant(cal.tz, date, breakStart) };
      }
    }
    return { phase: 'open', changesAt: zonedInstant(cal.tz, date, today.close) };
  }

  if (today && minute < today.open) {
    return { phase: 'closed', changesAt: zonedInstant(cal.tz, date, today.open) };
  }
  for (let i = 1; i <= SEARCH_DAYS; i++) {
    const day = addDays(date, i);
    const session = sessionOn(cal, day);
    if (session) return { phase: 'closed', changesAt: zonedInstant(cal.tz, day, session.open) };
  }
  return { phase: 'closed', changesAt: null };
}
