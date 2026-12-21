import { describe, expect, it } from 'vitest';
import type { Automation } from '@/types/automation';
import {
  CADENCES,
  MIN_INTERVAL_MINUTES,
  MONITOR_TAG,
  cronOf,
  draftOf,
  instructionOf,
  isMonitor,
  newDraft,
  payloadOf,
  scheduleOf,
  scheduleProblem,
  shortestGap,
  type Cadence,
  type MonitorDraft,
} from '../monitors';

/**
 * A monitor is an ordinary cron automation: its choices become a cron and an
 * instruction, and the automation reads back as the same choices, whatever
 * of it was changed on the Automations page.
 */

const schedule = (cadence: Cadence, extra: Partial<MonitorDraft> = {}) => ({
  ...newDraft('officials', 'Europe/London'),
  cadence,
  time: '08:05',
  weekday: 3,
  ...extra,
});

function automationOf(draft: MonitorDraft, over: Partial<Automation> = {}): Automation {
  const payload = payloadOf(draft, { name: 'Monitor', workspaceId: draft.workspaceId || 'home-1' });
  return {
    automation_id: 'a1',
    user_id: 'u1',
    description: null,
    trigger_config: null,
    next_run_at: null,
    last_run_at: null,
    llm_model: null,
    conversation_thread_id: null,
    status: 'active',
    failure_count: 0,
    created_at: '2026-12-21T00:00:00Z',
    updated_at: '2026-12-21T00:00:00Z',
    last_execution: null,
    ...payload,
    cron_expression: payload.cron_expression ?? null,
    ...over,
  } as Automation;
}

describe('cadence to cron', () => {
  it.each([
    ['hourly_weekdays', '0 * * * 1-5'],
    ['every_4h', '0 */4 * * *'],
    ['daily', '5 8 * * *'],
    ['weekdays', '5 8 * * 1-5'],
    ['weekly', '5 8 * * 3'],
  ] as const)('%s is %s', (cadence, cron) => {
    expect(cronOf(schedule(cadence))).toBe(cron);
  });

  it('keeps a custom expression as written, spacing folded', () => {
    expect(cronOf(schedule('custom', { cron: ' 30  9 * * 1,3 ' }))).toBe('30 9 * * 1,3');
  });

  it('reads every preset back from its own cron', () => {
    for (const cadence of CADENCES.filter((c) => c !== 'custom')) {
      const s = schedule(cadence);
      const back = scheduleOf(cronOf(s), { time: '00:00', weekday: 0 });
      expect(back.cadence).toBe(cadence);
      expect(cronOf(back)).toBe(cronOf(s));
    }
  });

  it('reads a cron no preset makes as custom, and Sunday as 7 as weekly', () => {
    expect(scheduleOf('15 9 1 * *', { time: '07:30', weekday: 1 })).toMatchObject({ cadence: 'custom', cron: '15 9 1 * *', time: '07:30' });
    expect(scheduleOf('0 18 * * 7', { time: '07:30', weekday: 1 })).toMatchObject({ cadence: 'weekly', weekday: 0, time: '18:00' });
  });
});

describe('the 15-minute floor', () => {
  it.each([
    ['*/15 * * * *', 15],
    ['*/5 * * * *', 5],
    ['0,10 9 * * *', 10],
    ['0 */4 * * *', 240],
    ['0 9 * * 1-5', 1440],
    ['55 23 * * *', 1440],
    ['5,55 0,23 * * *', 10],
    ['7/20 * * * *', 20],
    ['@hourly', 60],
  ])('%s runs at most every %i minutes', (cron, gap) => {
    expect(shortestGap(cron)).toBe(gap);
  });

  it('refuses a schedule under the floor and passes one on it', () => {
    expect(MIN_INTERVAL_MINUTES).toBe(15);
    expect(scheduleProblem(schedule('custom', { cron: '*/10 * * * *' }))).toBe('tooOften');
    expect(scheduleProblem(schedule('custom', { cron: '* * * * *' }))).toBe('tooOften');
    expect(scheduleProblem(schedule('custom', { cron: '*/15 * * * *' }))).toBeNull();
    for (const cadence of CADENCES.filter((c) => c !== 'custom')) expect(scheduleProblem(schedule(cadence))).toBeNull();
  });

  it('says so when it cannot read the expression', () => {
    expect(scheduleProblem(schedule('custom', { cron: '' }))).toBe('empty');
    expect(scheduleProblem(schedule('custom', { cron: '0 0 9 * * 5' }))).toBe('unreadable');
    expect(scheduleProblem(schedule('custom', { cron: 'H 9 * * *' }))).toBe('unreadable');
  });
});

describe('automation to form and back', () => {
  it('reads back the choices it was made from', () => {
    const draft: MonitorDraft = {
      ...newDraft('calendar', 'America/New_York'),
      events: ['fomc', 'cpi'],
      cadence: 'weekly',
      time: '17:45',
      weekday: 5,
      workspaceId: 'ws-1',
      delivery: ['slack'],
    };
    expect(draftOf(automationOf(draft), 'home-1')).toEqual(draft);
  });

  it('names Home as Home, and an officials monitor keeps its banks and officials', () => {
    const draft: MonitorDraft = { ...newDraft('officials', 'Asia/Tokyo'), banks: ['ecb'], officials: ['fed-waller'] };
    const back = draftOf(automationOf(draft), 'home-1');
    expect(back).toEqual(draft);
    expect(back?.workspaceId).toBe('');
  });

  it('takes the schedule, zone and delivery from the automation, as edited elsewhere', () => {
    const draft = newDraft('officials', 'Europe/London');
    const edited = automationOf(draft, { cron_expression: '20 6 * * *', timezone: 'Asia/Singapore', delivery_config: { methods: ['discord'] } });
    expect(draftOf(edited, 'home-1')).toMatchObject({ cadence: 'daily', time: '06:20', timezone: 'Asia/Singapore', delivery: ['discord'] });
  });

  it('is a cron automation that continues one thread, tagged desk_monitor', () => {
    const payload = payloadOf(newDraft('officials', 'UTC'), { name: 'x', workspaceId: 'home-1' });
    expect(payload).toMatchObject({ trigger_type: 'cron', thread_strategy: 'continue', workspace_id: 'home-1' });
    expect(payload.metadata[MONITOR_TAG]).toMatchObject({ kind: 'officials' });
    expect(isMonitor(automationOf(newDraft('officials', 'UTC')))).toBe(true);
    expect(isMonitor({ ...automationOf(newDraft('officials', 'UTC')), metadata: { calls_briefing: {} } })).toBe(false);
  });
});

describe('instructions', () => {
  it('runs the central-bank-watch skill for the officials, reporting only what is new', () => {
    const text = instructionOf(
      { ...newDraft('officials', 'Europe/London'), banks: ['ecb'], officials: ['fed-waller'] },
      (k) => ({ ecb: 'European Central Bank', 'fed-waller': 'Christopher J. Waller' })[k] ?? k,
    );
    expect(text).toContain('central-bank-watch skill');
    expect(text).toContain('European Central Bank (ecb)');
    expect(text).toContain('Christopher J. Waller (fed-waller)');
    expect(text).toContain('only what you recorded in this run');
    expect(text).toContain('If nothing is new, reply with one line');
    expect(instructionOf(newDraft('officials', 'UTC'))).toContain('everyone the user follows');
  });

  it('reads the calendar with get_economic_calendar for the chosen events, in the zone', () => {
    const text = instructionOf({ ...newDraft('calendar', 'Asia/Tokyo'), events: ['nfp'] });
    expect(text).toContain('get_economic_calendar');
    expect(text).toContain('US non-farm payrolls');
    expect(text).not.toContain('rate decision');
    expect(text).toContain("publisher's own release calendar");
    expect(text).toContain('Asia/Tokyo');
    expect(text).toContain('new since your last digest');
    expect(instructionOf(newDraft('calendar', 'UTC'))).toContain('Fed (FOMC) rate decisions');
  });
});
