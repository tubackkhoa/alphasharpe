import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import i18n from '@/i18n';
import { api } from '@/api/client';
import { renderWithProviders } from '@/test/utils';
import copy from '../locales/desk/en-US.json';
import { CalendarTab } from '../components/CalendarTab';

/**
 * The Desk's calendar against the economic-calendar route: it asks for the
 * classified events of its window, shows them under their days, narrows them
 * with the chips, and says so when the server has none.
 */

const TODAY = '2026-12-18';

const event = (date: string, name: string, category: string, actual: number | null = null) => ({
  date,
  country: 'US',
  event: name,
  currency: 'USD',
  previous: 2.7,
  estimate: 2.8,
  actual,
  impact: 'High',
  category,
  source: 'fmp',
  time_tba: false,
});

// Midday UTC, so the days are the same in every test machine's zone.
const ROWS = [
  event('2026-12-17 12:00:00', 'Fed Interest Rate Decision', 'fomc', 3.75),
  event('2026-12-18 12:30:00', 'Inflation Rate YoY', 'cpi'),
  event('2026-12-19 12:30:00', 'Non Farm Payrolls', 'nfp'),
];

function answer(rows: unknown[]) {
  return vi.spyOn(api, 'get').mockResolvedValue({ data: { data: rows, count: rows.length }, status: 200, statusText: '', headers: {} });
}

beforeAll(() => {
  // The suite loads finance's copy; the desk namespace is added here.
  i18n.addResourceBundle('en-US', 'desk', copy, true, true);
});

afterEach(() => vi.restoreAllMocks());

describe('the Desk calendar', () => {
  it('asks for the eight event types over a week back and two weeks ahead', async () => {
    const get = answer(ROWS);
    renderWithProviders(<CalendarTab today={TODAY} />);
    await screen.findByText('Inflation Rate YoY');
    expect(get).toHaveBeenCalledWith('/api/v1/calendar/economic', {
      params: { from: '2026-12-11', to: '2027-01-01', events: 'fomc,boe,ecb,boj,cpi,pce,nfp,adp' },
    });
  });

  it('shows each event under its day, today and tomorrow by name', async () => {
    answer(ROWS);
    renderWithProviders(<CalendarTab today={TODAY} />);
    const today = await screen.findByRole('region', { name: copy.calendar.today });
    expect(today).toHaveTextContent('Inflation Rate YoY');
    expect(screen.getByRole('region', { name: copy.calendar.tomorrow })).toHaveTextContent('Non Farm Payrolls');
    expect(screen.getByText('Fed Interest Rate Decision')).toBeInTheDocument();
    expect(screen.getByText('3.75')).toBeInTheDocument();
  });

  it('narrows the list with the chips and says when nothing is left', async () => {
    answer(ROWS);
    renderWithProviders(<CalendarTab today={TODAY} />);
    await screen.findByText('Inflation Rate YoY');

    const cpi = screen.getByRole('button', { name: copy.calendar.category.cpi });
    expect(cpi).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(cpi);
    expect(cpi).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByText('Inflation Rate YoY')).not.toBeInTheDocument();
    expect(screen.getByText('Non Farm Payrolls')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: copy.calendar.category.fomc }));
    await userEvent.click(screen.getByRole('button', { name: copy.calendar.category.nfp }));
    expect(screen.getByText(copy.calendar.empty.filtered)).toBeInTheDocument();
  });

  it('labels rows from the official schedule and says values need a data source', async () => {
    answer([
      { ...event('2026-12-18 12:00:00', 'BoE Interest Rate Decision', 'boe'), previous: null, estimate: null, source: 'schedule', time_tba: true },
    ]);
    renderWithProviders(<CalendarTab today={TODAY} />);
    expect(await screen.findByText('BoE Interest Rate Decision')).toBeInTheDocument();
    expect(screen.getByText(copy.calendar.scheduleOnly)).toBeInTheDocument();
    expect(screen.getByText(copy.calendar.scheduled)).toBeInTheDocument();
    expect(screen.getByText(copy.calendar.timeTbc)).toBeInTheDocument();
    expect(screen.queryByText(copy.calendar.actual)).not.toBeInTheDocument();
  });

  it('says so when the server has no events', async () => {
    answer([]);
    renderWithProviders(<CalendarTab today={TODAY} />);
    expect(await screen.findByText(copy.calendar.empty.title)).toBeInTheDocument();
  });

  it('says so when the read fails', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('Network Error'));
    renderWithProviders(<CalendarTab today={TODAY} />);
    expect(await screen.findByRole('alert')).toHaveTextContent(copy.calendar.errors.load);
  });
});
