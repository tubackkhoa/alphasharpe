/**
 * Monitors as automations: a few choices on the Desk turned into the cron and
 * the instruction an ordinary automation runs, and read back from one. A
 * monitor is an automation tagged with `MONITOR_TAG`, so the scheduler, the
 * executor and delivery are the base's, and it shows on the Automations page
 * too. The instruction is the agent's protocol and stays English.
 */
import type { Automation, AutomationPayload } from '@/types/automation';
import { EVENT_CATEGORIES, type EventCategory } from './api';

/** The key under an automation's `metadata` that marks it as a Desk monitor. */
export const MONITOR_TAG = 'desk_monitor';

export type MonitorKind = 'officials' | 'calendar';
export const MONITOR_KINDS: readonly MonitorKind[] = ['officials', 'calendar'];

export const CADENCES = ['hourly_weekdays', 'every_4h', 'daily', 'weekdays', 'weekly', 'custom'] as const;
export type Cadence = (typeof CADENCES)[number];

/** Nothing runs more often than this, a custom cron included. */
export const MIN_INTERVAL_MINUTES = 15;

/** The cadences that run at a time the person picks. */
export const TIMED: ReadonlySet<Cadence> = new Set(['daily', 'weekdays', 'weekly']);

export interface MonitorSchedule {
  cadence: Cadence;
  /** `HH:MM` in the monitor's zone; read by daily, weekdays and weekly. */
  time: string;
  /** 0 = Sunday … 6 = Saturday; read only when weekly. */
  weekday: number;
  /** The expression itself; read only when custom. */
  cron: string;
}

/** What the metadata tag keeps: the choices the cron and zone cannot say. */
export interface MonitorSpec extends MonitorSchedule {
  kind: MonitorKind;
  /** Officials: the banks to keep to; with `officials` empty too, everyone followed. */
  banks: string[];
  /** Officials: the followed officials to keep to, by roster key. */
  officials: string[];
  /** Calendar: the event types to cover; empty means all of them. */
  events: EventCategory[];
}

/** Everything the form edits. `workspaceId` is '' for Home. */
export interface MonitorDraft extends MonitorSpec {
  timezone: string;
  workspaceId: string;
  delivery: string[];
}

export const HOME = '';

export function newDraft(kind: MonitorKind, timezone: string): MonitorDraft {
  return {
    kind,
    banks: [],
    officials: [],
    events: [],
    ...(kind === 'officials'
      ? { cadence: 'weekdays' as const, time: '18:00' }
      : { cadence: 'weekdays' as const, time: '07:30' }),
    weekday: 1,
    cron: '',
    timezone,
    workspaceId: HOME,
    delivery: [],
  };
}

// ── Schedule ─────────────────────────────────────────────────────────────

function clock(time: string): { hour: number; minute: number } {
  const [h, m] = time.split(':').map((part) => Number.parseInt(part, 10));
  return {
    hour: Number.isFinite(h) ? Math.min(Math.max(h, 0), 23) : 7,
    minute: Number.isFinite(m) ? Math.min(Math.max(m, 0), 59) : 0,
  };
}

export function cronOf(s: MonitorSchedule): string {
  const { hour, minute } = clock(s.time);
  switch (s.cadence) {
    case 'hourly_weekdays':
      return '0 * * * 1-5';
    case 'every_4h':
      return '0 */4 * * *';
    case 'daily':
      return `${minute} ${hour} * * *`;
    case 'weekdays':
      return `${minute} ${hour} * * 1-5`;
    case 'weekly':
      return `${minute} ${hour} * * ${Math.min(Math.max(Math.trunc(s.weekday), 0), 6)}`;
    case 'custom':
      return s.cron.trim().replace(/\s+/g, ' ');
  }
}

const pad = (n: number) => String(n).padStart(2, '0');

/**
 * The schedule a cron expression is, as the presets say it; anything else is
 * custom. `fallback` fills what the expression does not set, so a monitor
 * changed to custom and back keeps its time, day and expression.
 */
export function scheduleOf(
  expression: string,
  fallback: Pick<MonitorSchedule, 'time' | 'weekday'> & { cron?: string },
): MonitorSchedule {
  const cron = expression.trim().replace(/\s+/g, ' ');
  const base = { time: fallback.time, weekday: fallback.weekday, cron: fallback.cron ?? '' };
  if (cron === '0 * * * 1-5') return { ...base, cadence: 'hourly_weekdays' };
  if (cron === '0 */4 * * *') return { ...base, cadence: 'every_4h' };
  const m = /^(\d{1,2}) (\d{1,2}) \* \* (\*|1-5|[0-7])$/.exec(cron);
  if (m) {
    const minute = Number(m[1]);
    const hour = Number(m[2]);
    if (minute <= 59 && hour <= 23) {
      const time = `${pad(hour)}:${pad(minute)}`;
      if (m[3] === '*') return { ...base, time, cadence: 'daily' };
      if (m[3] === '1-5') return { ...base, time, cadence: 'weekdays' };
      return { ...base, time, weekday: Number(m[3]) % 7, cadence: 'weekly' };
    }
  }
  return { ...base, cron, cadence: 'custom' };
}

/** A cron field of numbers, ranges, lists and steps as the values it matches, or null. */
function fieldValues(field: string, lo: number, hi: number): number[] | null {
  const out = new Set<number>();
  for (const part of field.split(',')) {
    const m = /^(\*|\d+(?:-\d+)?)(?:\/(\d+))?$/.exec(part);
    if (!m) return null;
    let from = lo;
    let to = hi;
    if (m[1] !== '*') {
      const [a, b] = m[1].split('-').map(Number);
      from = a;
      // `5/15` steps from 5 to the field's end, as cron reads it.
      to = b ?? (m[2] ? hi : a);
    }
    const step = m[2] ? Number(m[2]) : 1;
    if (step < 1 || from < lo || to > hi || from > to) return null;
    for (let v = from; v <= to; v += step) out.add(v);
  }
  return [...out].sort((a, b) => a - b);
}

const MACRO_GAPS: Record<string, number> = {
  '@hourly': 60,
  '@daily': 1440,
  '@midnight': 1440,
  '@weekly': 1440 * 7,
  '@monthly': 1440 * 28,
  '@yearly': 1440 * 365,
  '@annually': 1440 * 365,
};

/**
 * The fewest minutes between two runs of an expression, read from its minute
 * and hour fields over a day, the turn of the day included; null where those
 * fields say something this cannot read (names, `L`, `#`, a sixth field).
 */
export function shortestGap(expression: string): number | null {
  const cron = expression.trim();
  if (cron.startsWith('@')) return MACRO_GAPS[cron.toLowerCase()] ?? null;
  const fields = cron.split(/\s+/);
  if (fields.length !== 5) return null;
  const minutes = fieldValues(fields[0], 0, 59);
  const hours = fieldValues(fields[1], 0, 23);
  if (!minutes || !hours) return null;
  const times = hours.flatMap((h) => minutes.map((m) => h * 60 + m));
  if (times.length === 1) return 1440;
  let gap = times[0] + 1440 - times[times.length - 1];
  for (let i = 1; i < times.length; i += 1) gap = Math.min(gap, times[i] - times[i - 1]);
  return gap;
}

export type ScheduleProblem = 'empty' | 'unreadable' | 'tooOften';

/** Why a schedule cannot be saved, or null. The server checks the rest of the expression. */
export function scheduleProblem(s: MonitorSchedule): ScheduleProblem | null {
  const cron = cronOf(s);
  if (!cron) return 'empty';
  const gap = shortestGap(cron);
  if (gap === null) return 'unreadable';
  return gap < MIN_INTERVAL_MINUTES ? 'tooOften' : null;
}

// ── Instructions ─────────────────────────────────────────────────────────

/** The calendar's event types as the agent finds them in the calendar's rows. */
const EVENT_NAMES: Record<EventCategory, string> = {
  fomc: 'Fed (FOMC) rate decisions',
  boe: 'Bank of England rate decisions',
  ecb: 'ECB rate decisions',
  boj: 'Bank of Japan rate decisions',
  cpi: 'headline CPI of the US, UK, euro area and Japan',
  pce: 'US PCE price index',
  nfp: 'US non-farm payrolls',
  adp: 'US ADP employment change',
};

const QUIET = 'If nothing is new, reply with one line saying so and nothing else.';

/** `nameOf` turns a bank's or an official's key into its name, for the agent and the reader of the thread. */
export function instructionOf(spec: MonitorSpec & { timezone: string }, nameOf: (key: string) => string = (k) => k): string {
  const label = (key: string) => {
    const name = nameOf(key);
    return name && name !== key ? `${name} (${key})` : key;
  };
  if (spec.kind === 'officials') {
    const scope =
      spec.banks.length === 0 && spec.officials.length === 0
        ? 'Watch everyone the user follows.'
        : [
            'Keep to these, among those the user follows:',
            spec.banks.length ? `all followed officials of ${spec.banks.map(label).join(', ')}` : '',
            spec.officials.length ? `${spec.banks.length ? 'and ' : ''}${spec.officials.map(label).join(', ')}` : '',
          ]
            .filter(Boolean)
            .join(' ') + '.';
    return [
      'This is a scheduled check of the central bank officials the user follows. Load the central-bank-watch skill and run it.',
      scope,
      `Report only what you recorded in this run, newest first, with dates in ${spec.timezone}. ${QUIET}`,
    ].join('\n\n');
  }
  const events = spec.events.length ? spec.events : [...EVENT_CATEGORIES];
  return [
    'This is a scheduled digest of the economic calendar. Read it with get_economic_calendar, from the day of your last digest in this thread (7 days back on the first run) through 7 days ahead.',
    `Cover only: ${events.map((e) => EVENT_NAMES[e]).join('; ')}. Where the calendar is unavailable or lacks one of these, take its date from its publisher's own release calendar.`,
    'Report what is new since your last digest in this thread: releases since then, with the actual against the estimate and the previous; events added or moved, or whose estimate changed; and what is due in the next 24 hours. On the first run, list every event ahead in the window.',
    `Give times in ${spec.timezone}. Keep it to one screen, in short bullets. ${QUIET}`,
  ].join('\n\n');
}

// ── Automations ──────────────────────────────────────────────────────────

export function isMonitor(automation: Automation): boolean {
  const meta = automation.metadata;
  return !!meta && typeof meta === 'object' && !!meta[MONITOR_TAG] && typeof meta[MONITOR_TAG] === 'object';
}

const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []);

/**
 * A monitor's choices from its automation. The schedule, zone, workspace and
 * delivery are read from the automation itself, so an edit made on the
 * Automations page shows here as it is; the tag keeps only what they cannot say.
 */
export function draftOf(automation: Automation, homeId: string | undefined): MonitorDraft | null {
  if (!isMonitor(automation)) return null;
  const tag = automation.metadata![MONITOR_TAG] as Record<string, unknown>;
  const kind: MonitorKind = tag.kind === 'calendar' ? 'calendar' : 'officials';
  const time = typeof tag.time === 'string' ? tag.time : '07:30';
  const weekday = typeof tag.weekday === 'number' ? tag.weekday : 1;
  const cron = typeof tag.cron === 'string' ? tag.cron : '';
  const categories: readonly string[] = EVENT_CATEGORIES;
  return {
    kind,
    banks: strings(tag.banks),
    officials: strings(tag.officials),
    events: strings(tag.events).filter((e): e is EventCategory => categories.includes(e)),
    ...scheduleOf(automation.cron_expression ?? '', { time, weekday, cron }),
    timezone: automation.timezone,
    workspaceId: !automation.workspace_id || automation.workspace_id === homeId ? HOME : automation.workspace_id,
    delivery: automation.delivery_config?.methods ?? [],
  };
}

export function specOf(draft: MonitorDraft): MonitorSpec {
  const { kind, banks, officials, events, cadence, time, weekday, cron } = draft;
  return kind === 'officials'
    ? { kind, banks, officials, events: [], cadence, time, weekday, cron }
    : { kind, banks: [], officials: [], events, cadence, time, weekday, cron };
}

export type MonitorPayload = AutomationPayload & { metadata: Record<string, unknown> };

/**
 * The automation a monitor is. It continues one thread, so a run can see what
 * the last one reported, and the thread reads as the monitor's history.
 */
export function payloadOf(
  draft: MonitorDraft,
  { name, workspaceId, nameOf }: { name: string; workspaceId: string; nameOf?: (key: string) => string },
): MonitorPayload {
  const spec = specOf(draft);
  return {
    name: name.slice(0, 255),
    trigger_type: 'cron',
    cron_expression: cronOf(spec),
    timezone: draft.timezone,
    instruction: instructionOf({ ...spec, timezone: draft.timezone }, nameOf),
    workspace_id: workspaceId,
    thread_strategy: 'continue',
    max_failures: 3,
    delivery_config: { methods: draft.delivery },
    metadata: { [MONITOR_TAG]: spec },
  };
}
