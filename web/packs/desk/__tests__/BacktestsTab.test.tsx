import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import i18n from '@/i18n';
import { api } from '@/api/client';
import { renderWithProviders } from '@/test/utils';
import type { BacktestReport } from '../api';
import { BacktestsTab } from '../components/BacktestsTab';
import { drawdowns, monthlyRows } from '../components/backtests';
import copy from '../locales/desk/en-US.json';

/** The Desk's backtests against their routes: the runs side by side, the newest opened, and its report's sections. */

// A canvas chart draws nothing under jsdom.
vi.mock('../components/BacktestChart', () => ({ BacktestChart: () => <div>the chart</div> }));

const METRICS = {
  net_profit: 5000, return_pct: 5, cagr_pct: 2.5, max_drawdown_pct: 8, volatility_pct: 11, sharpe: 0.62,
  sharpe_low: -0.2, sharpe_high: 1.4, sortino: 0.9, max_drawdown: 8200, longest_drawdown_days: 90, recovery_factor: 0.6,
  trades: 2, win_rate_pct: 50, profit_factor: 1.5, expectancy: 2500, gross_profit: 15000, gross_loss: -10000,
  average_win: 15000, average_loss: -10000, largest_win: 15000, largest_loss: -10000, max_wins_in_a_row: 1,
  max_losses_in_a_row: 1, average_bars_held: 40, costs: 120, long_trades: 2, long_win_rate_pct: 50, long_profit: 5000,
  short_trades: 0, short_win_rate_pct: null, short_profit: 0, time_in_market_pct: 60, benchmark_return_pct: 12,
  benchmark_cagr_pct: 6, benchmark_sharpe: 0.7, benchmark_max_drawdown_pct: 20,
};

const REPORT: BacktestReport = {
  name: 'Trend with a macro filter', rules: 'Long while the trend is up and jobs improve.', notes: null, file_path: null,
  symbol: 'SPY', source: 'yfinance', timeframe: '1day', start: '2024-01-02', end: '2025-12-30', bars: 500,
  params: { fast: 50 },
  inputs: [{ kind: 'technical', name: 'SMA 50' }, { kind: 'macro', name: 'US unemployment' }],
  settings: { capital: 100000, exposure: 1, risk: null, fee_bps: 1, slippage_bps: 2, financing_pct: 0, risk_free_pct: 0 },
  metrics: METRICS, split: '2025-01-01', periods: [], regimes: [], benchmark: null, holdings: [], correlation: [], rebalance: null,
  tried: [20, 50].map((fast) => ({
    params: { fast }, trades: 2, in_sharpe: 1, in_return_pct: 4, in_max_drawdown_pct: 5, out_sharpe: 0.2, out_return_pct: 1,
  })),
  warnings: ['Only 2 trades: too few to tell skill from luck.'],
  points: [[1704153600, 90000, 100000, 470], [1735603200, 105000, 112000, 590]],
  monthly: [[2024, 1, -10], [2024, 2, 10]],
  trades: [
    { side: 'long', entry_time: 1704153600, entry_price: 470, exit_time: 1709510400, exit_price: 500, units: 200, pnl: 15000, return_pct: 15, reason: 'signal' },
    { side: 'long', entry_time: 1709596800, entry_price: 505, exit_time: 1717372800, exit_price: 480, units: 200, pnl: -10000, return_pct: -9, reason: 'stop' },
  ],
};

const summary = (id: string, name: string) => ({
  backtest_id: id, workspace_id: 'w1', name, symbol: 'SPY', timeframe: '1day', start_date: '2024-01-02',
  end_date: '2025-12-30', inputs: REPORT.inputs, metrics: METRICS, created_at: '2026-12-22T00:00:00Z',
});

function answer(runs = [summary('b1', 'Trend with a macro filter'), summary('b2', 'Older run')], more: Partial<BacktestReport> = {}) {
  return vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
    const id = url.split('/').pop()!;
    const run = runs.find((r) => r.backtest_id === id);
    return { data: run ? { ...run, report: { ...REPORT, ...more, name: run.name } } : { backtests: runs }, status: 200, statusText: '', headers: {} };
  });
}

beforeAll(() => {
  i18n.addResourceBundle('en-US', 'desk', copy, true, true);
});

afterEach(() => vi.restoreAllMocks());

describe('the Desk backtests', () => {
  it('opens the newest run with its figures, warnings and both kinds of input', async () => {
    answer();
    renderWithProviders(<BacktestsTab />);
    expect(await screen.findByText('the chart')).toBeInTheDocument();
    const kpis = screen.getByLabelText('Key results');
    expect(within(kpis).getByText('+5,000')).toBeInTheDocument();
    expect(within(kpis).getByText('likely -0.20 to 1.40')).toBeInTheDocument();
    expect(screen.getByText(/Only 2 trades/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Settings' }));
    expect(screen.getByText('SMA 50')).toBeInTheDocument();
    expect(screen.getByText('US unemployment')).toBeInTheDocument();
  });

  it('lists the trades newest first and marks the parameters used', async () => {
    answer();
    renderWithProviders(<BacktestsTab />);
    await userEvent.click(await screen.findByRole('tab', { name: 'Trades' }));
    const [, first] = within(screen.getByRole('table', { name: 'Trades' })).getAllByRole('row');
    expect(within(first).getByText('Stop')).toBeInTheDocument();
    expect(within(first).getByText('-10,000')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Optimisation' }));
    expect(screen.getByText('Used').closest('tr')).toHaveTextContent('50');
  });

  it('shows what each holding of a portfolio added and how they moved together', async () => {
    const holding = (symbol: string, profit: number) => ({ symbol, weight_pct: 50, profit, return_pct: 8, volatility_pct: 12, trades: 1 });
    answer(undefined, {
      benchmark: 'SPY',
      holdings: [holding('AAPL', 7000), holding('TLT', -2000)],
      correlation: [[1, -0.31], [-0.31, 1]],
      rebalance: 'month',
      trades: REPORT.trades.map((trade) => ({ ...trade, symbol: 'AAPL' })),
    });
    renderWithProviders(<BacktestsTab />);
    expect(await screen.findByRole('heading', { name: 'Holdings' })).toBeInTheDocument();
    expect(screen.getByText('-2,000')).toBeInTheDocument();
    expect(screen.getAllByText('-0.31')).toHaveLength(2);
    expect(within(screen.getByLabelText('Key results')).getByText('SPY 20.0%')).toBeInTheDocument();
    expect(within(screen.getByLabelText('Key results')).queryByText('Win rate')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Settings' }));
    expect(screen.getByText('Monthly')).toBeInTheDocument();
  });

  it('switches to a picked run and deletes through the route', async () => {
    answer();
    const del = vi.spyOn(api, 'delete').mockResolvedValue({ data: null, status: 204, statusText: '', headers: {} });
    renderWithProviders(<BacktestsTab />);
    await userEvent.click(await screen.findByRole('button', { name: 'Older run' }));
    expect(await screen.findByRole('heading', { name: 'Older run' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(del).toHaveBeenCalledWith('/api/v1/desk/backtests/b2');
  });

  it('offers a technical, a macro, a combined and a portfolio test when there are none', async () => {
    answer([]);
    renderWithProviders(<BacktestsTab />);
    expect(await screen.findByText('No backtests yet')).toBeInTheDocument();
    expect(screen.getAllByRole('button')).toHaveLength(4);
  });
});

describe('the report’s arithmetic', () => {
  it('counts the starting capital as the first peak', () => {
    expect(drawdowns(REPORT).map(Math.round)).toEqual([-10, 0]);
  });

  it('compounds a year from its months', () => {
    const [year] = monthlyRows(REPORT.monthly);
    expect(year.total).toBeCloseTo(-1);
    expect(year.months.slice(0, 3)).toEqual([-10, 10, null]);
  });
});
