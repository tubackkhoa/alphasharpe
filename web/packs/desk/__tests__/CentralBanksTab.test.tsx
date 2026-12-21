import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import i18n from '@/i18n';
import { api } from '@/api/client';
import { renderWithProviders } from '@/test/utils';
import copy from '../locales/desk/en-US.json';
import { CentralBanksTab } from '../components/CentralBanksTab';

/**
 * The Desk's central banks against the officials routes: the roster by bank
 * with this year's voters marked, a follow toggle that writes through, and
 * what the agent recorded, newest first and narrowed by bank.
 */

const bank = (key: string, name: string, short: string, followed = false) => ({
  key,
  name,
  short,
  x: key,
  speeches: `https://${key}.example/speeches`,
  roster: `https://${key}.example/roster`,
  followed,
});

const official = (key: string, name: string, bankKey: string, vote: string | null, followed = false) => ({
  key,
  name,
  bank: bankKey,
  role: 'Governor',
  vote,
  speeches: `https://${bankKey}.example/speeches`,
  site: null,
  profile: null,
  followed,
});

const ROSTER = {
  compiled: '2026-12-21',
  year: 2026,
  banks: [bank('fed', 'Federal Reserve', 'Fed'), bank('boe', 'Bank of England', 'BoE', true)],
  officials: [
    official('fed-waller', 'Christopher J. Waller', 'fed', 'yes', true),
    official('fed-collins', 'Susan M. Collins', 'fed', 'no'),
    official('fed-daly', 'Mary C. Daly', 'fed', 'alternate'),
    official('boe-bailey', 'Andrew Bailey', 'boe', 'yes'),
  ],
};

const item = (id: string, bankKey: string, who: string | null, title: string, at: string) => ({
  item_id: id,
  bank: bankKey,
  official_key: who,
  kind: 'speech',
  title,
  url: `https://${bankKey}.example/${id}`,
  published_at: at,
  summary: `${title} summary`,
  found_at: at,
});

const ITEMS = [
  item('a', 'fed', 'fed-waller', 'Outlook for 2027', '2026-12-18T15:00:00Z'),
  item('b', 'boe', null, 'MPC minutes', '2026-12-17T12:00:00Z'),
];

function answer(items: unknown[] = ITEMS) {
  return vi.spyOn(api, 'get').mockImplementation(async (url: string) => ({
    data: url.endsWith('/items') ? { items } : ROSTER,
    status: 200,
    statusText: '',
    headers: {},
  }));
}

beforeAll(() => {
  i18n.addResourceBundle('en-US', 'desk', copy, true, true);
});

afterEach(() => vi.restoreAllMocks());

describe('the Desk central banks', () => {
  it('lists officials by bank and marks this year’s voters and alternates', async () => {
    answer();
    renderWithProviders(<CentralBanksTab />);
    const fed = await screen.findByRole('region', { name: 'Federal Reserve' });
    const waller = within(fed).getByText('Christopher J. Waller').closest('li')!;
    expect(within(waller).getByText('Votes 2026')).toBeInTheDocument();
    expect(within(fed).getByText('Alternate 2026')).toBeInTheDocument();
    const collins = within(fed).getByText('Susan M. Collins').closest('li')!;
    expect(within(collins).queryByText(/Votes|Alternate/)).toBeNull();
    expect(within(waller).getByRole('button', { name: 'Follow Christopher J. Waller' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(/Roster compiled Dec 21, 2026/)).toBeInTheDocument();
  });

  it('covers a followed bank’s officials and leaves their toggles to the bank', async () => {
    answer();
    renderWithProviders(<CentralBanksTab />);
    const boe = await screen.findByRole('region', { name: 'Bank of England' });
    expect(within(boe).getByRole('button', { name: 'Follow all of BoE' })).toHaveAttribute('aria-pressed', 'true');
    const bailey = within(boe).getByRole('button', { name: 'Follow Andrew Bailey' });
    expect(bailey).toHaveAttribute('aria-pressed', 'true');
    expect(bailey).toBeDisabled();
  });

  it('follows and unfollows through the route', async () => {
    answer();
    const put = vi.spyOn(api, 'put').mockResolvedValue({ data: null, status: 204, statusText: '', headers: {} });
    const del = vi.spyOn(api, 'delete').mockResolvedValue({ data: null, status: 204, statusText: '', headers: {} });
    renderWithProviders(<CentralBanksTab />);
    await userEvent.click(await screen.findByRole('button', { name: 'Follow Mary C. Daly' }));
    expect(put).toHaveBeenCalledWith('/api/v1/desk/officials/follows/fed-daly');
    await userEvent.click(screen.getByRole('button', { name: 'Follow Christopher J. Waller' }));
    expect(del).toHaveBeenCalledWith('/api/v1/desk/officials/follows/fed-waller');
  });

  it('shows what was recorded, newest first, and narrows it by bank', async () => {
    answer();
    renderWithProviders(<CentralBanksTab />);
    const link = await screen.findByRole('link', { name: /Outlook for 2027/ });
    expect(link).toHaveAttribute('href', 'https://fed.example/a');
    expect(link).toHaveAttribute('target', '_blank');
    expect(screen.getByText('MPC minutes summary')).toBeInTheDocument();
    const filter = screen.getByRole('group', { name: 'Filter by bank' });
    await userEvent.click(within(filter).getByRole('button', { name: 'BoE' }));
    expect(screen.queryByText('Outlook for 2027')).toBeNull();
    expect(screen.getByText('MPC minutes')).toBeInTheDocument();
  });

  it('says how to start when nothing is recorded yet', async () => {
    answer([]);
    renderWithProviders(<CentralBanksTab />);
    expect(await screen.findByText('Nothing recorded yet')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Check my officials now/ })).toBeEnabled();
  });
});
