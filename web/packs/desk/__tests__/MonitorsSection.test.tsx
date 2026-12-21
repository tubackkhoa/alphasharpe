import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import i18n from '@/i18n';
import { api } from '@/api/client';
import { renderWithProviders } from '@/test/utils';
import type { Automation } from '@/types/automation';
import copy from '../locales/desk/en-US.json';
import { MonitorsSection } from '../components/MonitorsSection';
import { MONITOR_TAG, newDraft, payloadOf } from '../monitors';

/**
 * The Desk's monitors against the automation routes: only the automations
 * tagged `desk_monitor` are listed, and each row's run, pause, resume and
 * delete go to that automation's own route.
 */

const ROSTER = {
  compiled: '2026-12-21',
  year: 2026,
  banks: [{ key: 'fed', name: 'Federal Reserve', short: 'Fed', x: 'federalreserve', speeches: '', roster: '', followed: false }],
  officials: [
    { key: 'fed-waller', name: 'Christopher J. Waller', bank: 'fed', role: 'Governor', vote: 'yes', speeches: null, site: null, profile: null, followed: true },
  ],
} as const;

function automation(id: string, name: string, over: Partial<Automation> = {}, kind: 'officials' | 'calendar' | null = 'officials'): Automation {
  const payload = payloadOf(newDraft(kind ?? 'officials', 'Europe/London'), { name, workspaceId: 'home-1' });
  return {
    ...payload,
    automation_id: id,
    user_id: 'u1',
    description: null,
    cron_expression: payload.cron_expression ?? null,
    trigger_config: null,
    next_run_at: '2026-12-22T18:00:00Z',
    last_run_at: null,
    llm_model: null,
    conversation_thread_id: null,
    status: 'active',
    failure_count: 0,
    created_at: '2026-12-21T00:00:00Z',
    updated_at: '2026-12-21T00:00:00Z',
    last_execution: null,
    metadata: kind ? payload.metadata : { calls_briefing: { kind: 'morning' } },
    ...over,
  };
}

const LIST = [
  automation('m1', 'Central bank watch', {
    last_execution: {
      automation_execution_id: 'e1',
      automation_id: 'm1',
      status: 'completed',
      conversation_thread_id: 't1',
      scheduled_at: '2026-12-21T10:00:00Z',
      started_at: '2026-12-21T10:00:00Z',
      completed_at: '2026-12-21T10:02:00Z',
      error_message: null,
      skip_reason: null,
      failure_reason: null,
      delivery_result: null,
      created_at: '2026-12-21T10:00:00Z',
      excerpt: 'Nothing new since the last check.',
      dismissed_at: null,
    },
  }),
  automation('m2', 'Calendar digest', { status: 'paused' }, 'calendar'),
  automation('b1', 'Morning briefing', {}, null),
  { ...automation('p1', 'Plain automation'), metadata: null },
];

const ok = (data: unknown) => ({ data, status: 200, statusText: '', headers: {} });

function answer() {
  vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
    if (url === '/api/v1/automations') return ok({ automations: LIST, total: LIST.length });
    if (url.startsWith('/api/v1/workspaces')) return ok({ workspaces: [], total: 0 });
    return ok({});
  });
  const post = vi.spyOn(api, 'post').mockImplementation(async (url: string) =>
    ok(url === '/api/v1/workspaces/home' ? { workspace_id: 'home-1', is_home: true, name: 'Home' } : {}),
  );
  const del = vi.spyOn(api, 'delete').mockResolvedValue({ data: null, status: 204, statusText: '', headers: {} });
  return { post, del };
}

beforeAll(() => {
  i18n.addResourceBundle('en-US', 'desk', copy, true, true);
});

afterEach(() => vi.restoreAllMocks());

const row = async (name: string) => (await screen.findByText(name)).closest('li')!;

describe('the Desk monitors', () => {
  it('lists only the automations tagged desk_monitor, with schedule, state and last result', async () => {
    answer();
    renderWithProviders(<MonitorsSection roster={ROSTER as never} />);
    const watch = await row('Central bank watch');
    expect(within(watch).getByText(/Weekdays at/)).toBeInTheDocument();
    expect(within(watch).getByText('Active')).toBeInTheDocument();
    expect(within(watch).getByText('Nothing new since the last check.')).toBeInTheDocument();
    expect(within(await row('Calendar digest')).getByText('Paused')).toBeInTheDocument();
    expect(screen.queryByText('Morning briefing')).toBeNull();
    expect(screen.queryByText('Plain automation')).toBeNull();
    expect(MONITOR_TAG).toBe('desk_monitor');
  });

  it('runs, pauses, resumes and deletes through the automation routes', async () => {
    const { post, del } = answer();
    renderWithProviders(<MonitorsSection roster={ROSTER as never} />);
    const watch = await row('Central bank watch');
    await userEvent.click(within(watch).getByRole('button', { name: 'Run now' }));
    expect(post).toHaveBeenCalledWith('/api/v1/automations/m1/trigger');
    await userEvent.click(within(watch).getByRole('button', { name: 'Pause' }));
    expect(post).toHaveBeenCalledWith('/api/v1/automations/m1/pause');
    await userEvent.click(within(await row('Calendar digest')).getByRole('button', { name: 'Resume' }));
    expect(post).toHaveBeenCalledWith('/api/v1/automations/m2/resume');

    await userEvent.click(within(watch).getByRole('button', { name: 'Delete' }));
    expect(del).not.toHaveBeenCalled();
    const confirm = within(watch).getAllByRole('button', { name: 'Delete' }).at(-1)!;
    await userEvent.click(confirm);
    expect(del).toHaveBeenCalledWith('/api/v1/automations/m1');
  });

  it('creates a monitor in Home as a tagged cron automation', async () => {
    const { post } = answer();
    renderWithProviders(<MonitorsSection roster={ROSTER as never} />);
    await userEvent.click(await screen.findByRole('button', { name: 'New monitor' }));
    const form = screen.getByRole('form', { name: 'New monitor' });
    await userEvent.click(within(form).getByRole('radio', { name: /Calendar digest/ }));
    await userEvent.click(within(form).getByRole('button', { name: 'CPI' }));
    await userEvent.click(within(form).getByRole('button', { name: 'Create monitor' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/automations', expect.anything()));
    const body = post.mock.calls.find(([url]) => url === '/api/v1/automations')![1] as Record<string, unknown>;
    expect(body).toMatchObject({
      name: 'Calendar digest · CPI',
      trigger_type: 'cron',
      cron_expression: '30 7 * * 1-5',
      workspace_id: 'home-1',
      thread_strategy: 'continue',
      metadata: { desk_monitor: { kind: 'calendar', events: ['cpi'] } },
    });
  });

  it('refuses a custom schedule more often than every 15 minutes', async () => {
    answer();
    renderWithProviders(<MonitorsSection roster={ROSTER as never} />);
    await userEvent.click(await screen.findByRole('button', { name: 'New monitor' }));
    await userEvent.selectOptions(screen.getByLabelText('How often'), 'custom');
    const cron = screen.getByLabelText('Cron expression');
    await userEvent.clear(cron);
    await userEvent.type(cron, '*/5 * * * *');
    expect(screen.getByRole('alert')).toHaveTextContent('at most every 15 minutes');
    expect(screen.getByRole('button', { name: 'Create monitor' })).toBeDisabled();
  });

  it('opens an edit on the monitor as it is and saves it to its own route', async () => {
    answer();
    const patch = vi.spyOn(api, 'patch').mockResolvedValue(ok({}));
    renderWithProviders(<MonitorsSection roster={ROSTER as never} />);
    await userEvent.click(within(await row('Central bank watch')).getByRole('button', { name: 'Edit' }));
    const form = screen.getByRole('form', { name: 'Edit monitor' });
    expect(within(form).getByRole('radio', { name: /Central bank watch/ })).toHaveAttribute('aria-checked', 'true');
    expect(within(form).getByLabelText('Time')).toHaveValue('18:00');
    await userEvent.click(within(form).getByRole('button', { name: 'Christopher J. Waller' }));
    await userEvent.click(within(form).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(patch).toHaveBeenCalled());
    const [url, body] = patch.mock.calls[0] as [string, Record<string, unknown>];
    expect(url).toBe('/api/v1/automations/m1');
    expect(body).not.toHaveProperty('trigger_type');
    expect(body).toMatchObject({ metadata: { desk_monitor: { officials: ['fed-waller'] } } });
  });
});
