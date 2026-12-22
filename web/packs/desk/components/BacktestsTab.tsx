import { lazy, Suspense, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowRight, MessageSquare, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Loader } from '@/components/ui/loader';
import { TextShimmer } from '@/components/ui/text-shimmer';
import { useLocale } from '@/hooks/useLocale';
import { formatCalendarDay } from '@/lib/format';
import type { BacktestInput, BacktestReport, BacktestSummary, DeskBacktest } from '../api';
import { useBacktest, useBacktests, useDeleteBacktest } from '../hooks';
import { useAskInChat } from './askInChat';
import { benchmarkName, monthlyRows } from './backtests';
import { cell, formatDay, money, moneySigned, pct, pctSigned, plainPrice, ratio } from './backtestNumbers';

// The chart library is large and the other tabs draw nothing with it.
const BacktestChart = lazy(() => import('./BacktestChart').then((m) => ({ default: m.BacktestChart })));

const STARTERS = ['technical', 'macro', 'both', 'portfolio'] as const;
const VIEWS = ['overview', 'trades', 'tried', 'settings'] as const;
type View = (typeof VIEWS)[number];
const TRADES_SHOWN = 50;

const muted = { color: 'var(--color-text-tertiary)' } as const;
const strong = { color: 'var(--color-text-primary)' } as const;
const edge = { borderColor: 'var(--color-border-muted)' } as const;
const card = { ...edge, backgroundColor: 'var(--color-bg-card)' } as const;

const signColor = (n: number | null) =>
  n === null || n === 0 ? 'var(--color-text-primary)' : n > 0 ? 'var(--color-profit)' : 'var(--color-loss)';

function Waiting({ label }: { label: string }) {
  return (
    <div role="status" className="flex items-center gap-2 text-sm">
      <Loader size={14} label={label} />
      <TextShimmer as="span">{label}</TextShimmer>
    </div>
  );
}

function Inputs({ inputs }: { inputs: BacktestInput[] }) {
  const { t } = useTranslation();
  const kinds = (['technical', 'macro'] as const).filter((kind) => inputs.some((i) => i.kind === kind));
  return (
    <span className="flex flex-wrap gap-1.5">
      {kinds.map((kind) => (
        <span key={kind} className="rounded-md border px-1.5 py-0.5 text-xs" style={{ ...edge, color: 'var(--color-text-secondary)' }}>
          {t(`desk:backtests.kind.${kind}`)}
        </span>
      ))}
    </span>
  );
}

/** Head cells of a figures table: the first column reads left, the rest line up right with their numbers. */
function Head({ columns, left = 1 }: { columns: string[]; left?: number }) {
  return (
    <thead>
      <tr className="border-b text-xs" style={{ ...edge, ...muted }}>
        {columns.map((column, i) => (
          <th key={i} scope="col" className={`whitespace-nowrap px-3 py-2 font-medium first:pl-5 last:pr-5 ${i < left ? 'text-left' : 'text-right'}`}>
            {column}
          </th>
        ))}
      </tr>
    </thead>
  );
}

const TD = 'whitespace-nowrap px-3 py-2 text-right tabular-nums first:pl-5 last:pr-5';

function RunsTable({ runs, selected, onSelect }: { runs: BacktestSummary[]; selected: string; onSelect: (id: string) => void }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const columns = ['name', 'market', 'period', 'return', 'sharpe', 'drawdown', 'profitFactor', 'trades'];
  return (
    <section aria-label={t('desk:backtests.table.label')} className="max-h-80 overflow-auto rounded-xl border" style={card}>
      <table className="w-full text-sm">
        <Head columns={columns.map((c) => t(`desk:backtests.table.${c}`))} left={3} />
        <tbody>
          {runs.map((run) => {
            const current = run.backtest_id === selected;
            return (
              <tr
                key={run.backtest_id}
                onClick={() => onSelect(run.backtest_id)}
                className="cursor-pointer border-b transition-colors last:border-b-0 hover:bg-(--color-bg-hover)"
                style={{ ...edge, ...strong, backgroundColor: current ? 'var(--color-bg-hover)' : undefined }}
              >
                <td className="min-w-56 px-3 py-2 pl-5">
                  <button type="button" aria-pressed={current} className="text-left font-medium" onClick={() => onSelect(run.backtest_id)}>
                    {run.name}
                  </button>
                </td>
                <td className="px-3 py-2">
                  <span className="flex items-center gap-2 whitespace-nowrap">
                    {run.symbol}
                    <Inputs inputs={run.inputs} />
                  </span>
                </td>
                <td className="whitespace-nowrap px-3 py-2" style={{ color: 'var(--color-text-secondary)' }}>
                  {run.start_date.slice(0, 7)} – {run.end_date.slice(0, 7)}
                </td>
                <td className={TD} style={{ color: signColor(run.metrics.return_pct) }}>
                  {pctSigned(run.metrics.return_pct, locale)}
                </td>
                <td className={TD}>{ratio(run.metrics.sharpe, locale)}</td>
                <td className={TD}>{pct(run.metrics.max_drawdown_pct, locale)}</td>
                <td className={TD}>{ratio(run.metrics.profit_factor, locale)}</td>
                <td className={TD}>{run.metrics.trades}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

function Kpi({ label, value, sub, color, title }: { label: string; value: string; sub: string; color?: string; title?: string }) {
  return (
    <div title={title} className="px-5 py-4">
      <dt className="text-xs" style={muted}>
        {label}
      </dt>
      <dd className="mt-1 text-xl font-medium tabular-nums" style={{ color: color ?? 'var(--color-text-primary)' }}>
        {value}
      </dd>
      <dd className="mt-0.5 text-xs tabular-nums" style={muted}>
        {sub}
      </dd>
    </div>
  );
}

function Kpis({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const m = report.metrics;
  const against = benchmarkName(report, t);
  return (
    <dl aria-label={t('desk:backtests.kpi.label')} className="grid grid-cols-2 border-y md:grid-cols-3 xl:grid-cols-6" style={edge}>
      <Kpi
        label={t('desk:backtests.kpi.net')}
        value={moneySigned(m.net_profit, locale)}
        color={signColor(m.net_profit)}
        sub={t('desk:backtests.kpi.netSub', { ret: pctSigned(m.return_pct, locale), capital: money(report.settings.capital, locale) })}
      />
      <Kpi
        label={t('desk:backtests.kpi.cagr')}
        value={pct(m.cagr_pct, locale)}
        sub={t('desk:backtests.kpi.cagrSub', { name: against, value: pct(m.benchmark_cagr_pct, locale) })}
      />
      <Kpi
        label={t('desk:backtests.kpi.sharpe')}
        value={ratio(m.sharpe, locale)}
        title={t('desk:backtests.kpi.sharpeHelp')}
        sub={t('desk:backtests.kpi.sharpeSub', { low: ratio(m.sharpe_low, locale), high: ratio(m.sharpe_high, locale) })}
      />
      <Kpi
        label={t('desk:backtests.kpi.drawdown')}
        value={pct(m.max_drawdown_pct, locale)}
        sub={t('desk:backtests.kpi.drawdownSub', { name: against, value: pct(m.benchmark_max_drawdown_pct, locale) })}
      />
      {/* A portfolio held and rebalanced hardly closes a trade: a win rate would say nothing. */}
      {report.holdings.length ? (
        <>
          <Kpi label={t('desk:backtests.results.volatility_pct')} value={pct(m.volatility_pct, locale)} sub={`${t('desk:backtests.results.sortino')} ${ratio(m.sortino, locale)}`} />
          <Kpi label={t('desk:backtests.results.turnover_pct')} value={pct(m.turnover_pct ?? null, locale)} sub={`${t('desk:backtests.results.rebalances')} ${m.rebalances ?? 0}`} />
        </>
      ) : (
        <>
          <Kpi
            label={t('desk:backtests.kpi.win')}
            value={pct(m.win_rate_pct, locale)}
            sub={t('desk:backtests.kpi.winSub', { count: m.trades })}
          />
          <Kpi label={t('desk:backtests.kpi.profitFactor')} value={ratio(m.profit_factor, locale)} sub={t('desk:backtests.kpi.profitFactorSub')} />
        </>
      )}
    </dl>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h4 className="text-sm font-semibold" style={strong}>
        {title}
      </h4>
      {children}
    </section>
  );
}

/** Every figure the run has, as a tester's results page lists them. */
function Results({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const m = report.metrics;
  const amount = (n: number | null) => (n === null ? ratio(null, locale) : moneySigned(n, locale));
  const side = (count: number, won: number | null) => (count ? `${count} (${pct(won, locale)})` : '0');
  const rows: [string, string][] = [
    ['net_profit', amount(m.net_profit)],
    ['gross_profit', amount(m.gross_profit)],
    ['gross_loss', amount(m.gross_loss)],
    ['costs', money(m.costs, locale)],
    ['expectancy', amount(m.expectancy)],
    ['recovery_factor', ratio(m.recovery_factor, locale)],
    ['max_drawdown', money(m.max_drawdown, locale)],
    ['sharpe', ratio(m.sharpe, locale)],
    ['sortino', ratio(m.sortino, locale)],
    ['volatility_pct', pct(m.volatility_pct, locale)],
    ['longest_drawdown_days', String(m.longest_drawdown_days)],
    ['time_in_market_pct', pct(m.time_in_market_pct, locale)],
    ...(m.rebalances != null ? [['rebalances', String(m.rebalances)] as [string, string]] : []),
    ...(m.turnover_pct != null ? [['turnover_pct', pct(m.turnover_pct, locale)] as [string, string]] : []),
    ['long', side(m.long_trades, m.long_win_rate_pct)],
    ['short', side(m.short_trades, m.short_win_rate_pct)],
    ['average_win', amount(m.average_win)],
    ['average_loss', amount(m.average_loss)],
    ['largest_win', amount(m.largest_win)],
    ['largest_loss', amount(m.largest_loss)],
    ['max_wins_in_a_row', String(m.max_wins_in_a_row)],
    ['max_losses_in_a_row', String(m.max_losses_in_a_row)],
    ['average_bars_held', m.average_bars_held === null ? ratio(null, locale) : String(m.average_bars_held)],
  ];
  return (
    <Block title={t('desk:backtests.results.title')}>
      <dl className="gap-x-10 text-sm sm:columns-2 lg:columns-3">
        {rows.map(([key, value]) => (
          <div key={key} className="flex break-inside-avoid items-baseline justify-between gap-4 border-b py-2" style={edge}>
            <dt style={{ color: 'var(--color-text-secondary)' }}>{t(`desk:backtests.results.${key}`)}</dt>
            <dd className="tabular-nums" style={strong}>
              {value}
            </dd>
          </div>
        ))}
      </dl>
    </Block>
  );
}

/** Each month's return, its cell tinted by sign and size against the run's own largest month. */
function Monthly({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const rows = monthlyRows(report.monthly);
  const largest = Math.max(1, ...report.monthly.map(([, , v]) => Math.abs(v ?? 0)));
  const months = new Intl.DateTimeFormat(locale, { month: 'short', timeZone: 'UTC' });
  return (
    <Block title={t('desk:backtests.monthly.title')}>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0.5 text-xs tabular-nums">
          <thead>
            <tr style={muted}>
              <th scope="col" className="py-1 pr-2 text-left font-medium">
                {t('desk:backtests.monthly.year')}
              </th>
              {Array.from({ length: 12 }, (_, i) => (
                <th key={i} scope="col" className="px-1 py-1 text-right font-medium">
                  {months.format(new Date(Date.UTC(2026, i, 1)))}
                </th>
              ))}
              <th scope="col" className="py-1 pl-2 text-right font-medium">
                {t('desk:backtests.monthly.total')}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.year}>
                <th scope="row" className="py-1 pr-2 text-left font-medium" style={{ color: 'var(--color-text-secondary)' }}>
                  {row.year}
                </th>
                {row.months.map((v, i) => (
                  <td
                    key={i}
                    className="min-w-11 rounded-sm px-1 py-1 text-right"
                    style={{
                      ...strong,
                      background: v
                        ? `color-mix(in srgb, ${signColor(v)} ${Math.round(8 + (42 * Math.abs(v)) / largest)}%, transparent)`
                        : undefined,
                    }}
                  >
                    {v === null ? '' : cell(v, locale)}
                  </td>
                ))}
                <td className="min-w-12 py-1 pl-2 text-right font-medium" style={{ color: signColor(row.total) }}>
                  {cell(row.total, locale)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Block>
  );
}

/** What each instrument of a portfolio added, and how closely they moved together. */
function Holdings({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const word = (key: string) => t(`desk:backtests.holdings.${key}`);
  const names = report.holdings.map((h) => h.symbol);
  return (
    <>
      <Block title={word('title')}>
        <div className="-mx-5 overflow-x-auto">
          <table className="w-full text-sm">
            <Head columns={['symbol', 'weight', 'profit', 'return', 'volatility'].map(word)} />
            <tbody style={strong}>
              {report.holdings.map((h) => (
                <tr key={h.symbol} className="border-b last:border-b-0" style={edge}>
                  <td className="px-3 py-2 pl-5 font-medium">{h.symbol}</td>
                  <td className={TD}>{pct(h.weight_pct, locale)}</td>
                  <td className={TD} style={{ color: signColor(h.profit) }}>
                    {moneySigned(h.profit, locale)}
                  </td>
                  <td className={TD}>{pctSigned(h.return_pct, locale)}</td>
                  <td className={TD}>{pct(h.volatility_pct, locale)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>
      {report.correlation.length ? (
        <Block title={word('correlation')}>
          <p className="max-w-[72ch] text-xs leading-5" style={muted}>
            {word('correlationHelp')}
          </p>
          <div className="overflow-x-auto">
            <table className="border-separate border-spacing-0.5 text-xs tabular-nums">
              <thead>
                <tr style={muted}>
                  <td />
                  {names.map((name) => (
                    <th key={name} scope="col" className="px-2 py-1 text-right font-medium">
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {report.correlation.map((row, i) => (
                  <tr key={names[i]}>
                    <th scope="row" className="py-1 pr-3 text-left font-medium" style={{ color: 'var(--color-text-secondary)' }}>
                      {names[i]}
                    </th>
                    {row.map((v, j) => (
                      <td
                        key={names[j]}
                        className="min-w-14 rounded-sm px-2 py-1 text-right"
                        style={{
                          ...strong,
                          // Blue for moving together, orange for moving apart: neither is good or bad.
                          background:
                            v && i !== j
                              ? `color-mix(in srgb, var(${v > 0 ? '--color-chart-1' : '--color-chart-2'}) ${Math.round(Math.abs(v) * 50)}%, transparent)`
                              : undefined,
                        }}
                      >
                        {ratio(v, locale)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Block>
      ) : null}
    </>
  );
}

function Overview({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  return (
    <>
      <Suspense fallback={<div style={{ height: 548 }} />}>
        <BacktestChart report={report} />
      </Suspense>
      {report.holdings.length ? <Holdings report={report} /> : null}
      <Results report={report} />
      {report.periods.length ? (
        <Block title={t('desk:backtests.periods.title')}>
          <div className="-mx-5 overflow-x-auto">
            <table className="w-full text-sm">
              <Head
                columns={[
                  t('desk:backtests.periods.part'),
                  ...['return', 'sharpe', 'drawdown', 'profitFactor', 'trades'].map((c) => t(`desk:backtests.table.${c}`)),
                ]}
              />
              <tbody style={strong}>
                {report.periods.map((p) => (
                  <tr key={p.label} className="border-b last:border-b-0" style={edge}>
                    <td className="px-3 py-2 pl-5">{t(`desk:backtests.periods.${p.label}`)}</td>
                    <td className={TD} style={{ color: signColor(p.return_pct) }}>
                      {pctSigned(p.return_pct, locale)}
                    </td>
                    <td className={TD}>{ratio(p.sharpe, locale)}</td>
                    <td className={TD}>{pct(p.max_drawdown_pct, locale)}</td>
                    <td className={TD}>{ratio(p.profit_factor, locale)}</td>
                    <td className={TD}>{p.trades}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Block>
      ) : null}
      {report.regimes.length ? (
        <Block title={t('desk:backtests.regimes.title')}>
          <div className="-mx-5 overflow-x-auto">
            <table className="w-full text-sm">
              <Head
                columns={[
                  t('desk:backtests.regimes.regime'),
                  t('desk:backtests.regimes.time'),
                  t('desk:backtests.table.return'),
                  benchmarkName(report, t),
                  t('desk:backtests.table.sharpe'),
                ]}
              />
              <tbody style={strong}>
                {report.regimes.map((r) => (
                  <tr key={r.label} className="border-b last:border-b-0" style={edge}>
                    <td className="px-3 py-2 pl-5">{r.label}</td>
                    <td className={TD}>{pct(r.time_pct, locale)}</td>
                    <td className={TD} style={{ color: signColor(r.return_pct) }}>
                      {pctSigned(r.return_pct, locale)}
                    </td>
                    <td className={TD}>{pctSigned(r.benchmark_return_pct, locale)}</td>
                    <td className={TD}>{ratio(r.sharpe, locale)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Block>
      ) : null}
      <Monthly report={report} />
    </>
  );
}

function Trades({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const [shown, setShown] = useState(TRADES_SHOWN);
  const kept = report.trades.length;
  const portfolio = report.holdings.length > 0;
  if (!kept) {
    return (
      <p className="text-sm" style={muted}>
        {t('desk:backtests.trades.none')}
      </p>
    );
  }
  const word = (key: string) => t(`desk:backtests.trades.${key}`);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs" style={muted}>
        {word('newest')}
        {kept < report.metrics.trades ? ` ${t('desk:backtests.trades.cut', { shown: kept, total: report.metrics.trades })}` : null}
      </p>
      <div className="-mx-5 overflow-x-auto">
        <table className="w-full text-sm" aria-label={word('label')}>
          <Head
            left={portfolio ? 4 : 3}
            columns={[
              ...(portfolio ? [t('desk:backtests.holdings.symbol')] : []),
              word('side'),
              word('entry'),
              word('exit'),
              word('entryPrice'),
              word('exitPrice'),
              word('pnl'),
              word('return'),
              word('reason'),
            ]}
          />
          <tbody style={strong}>
            {[...report.trades]
              .reverse()
              .slice(0, shown)
              .map((trade, i) => (
                <tr key={i} className="border-b last:border-b-0" style={edge}>
                  {portfolio ? <td className="px-3 py-2 pl-5 font-medium">{trade.symbol}</td> : null}
                  <td className="px-3 py-2 first:pl-5">{word(trade.side)}</td>
                  <td className="whitespace-nowrap px-3 py-2">{formatDay(trade.entry_time, locale)}</td>
                  <td className="whitespace-nowrap px-3 py-2">{formatDay(trade.exit_time, locale)}</td>
                  <td className={TD}>{plainPrice(trade.entry_price, locale)}</td>
                  <td className={TD}>{plainPrice(trade.exit_price, locale)}</td>
                  <td className={TD} style={{ color: signColor(trade.pnl) }}>
                    {moneySigned(trade.pnl, locale)}
                  </td>
                  <td className={TD} style={{ color: signColor(trade.return_pct) }}>
                    {pctSigned(trade.return_pct, locale)}
                  </td>
                  <td className={TD} style={{ color: 'var(--color-text-secondary)' }}>
                    {word(`reasons.${trade.reason}`)}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      {shown < kept ? (
        <Button variant="ghost" size="sm" className="self-start" onClick={() => setShown((n) => n + TRADES_SHOWN * 2)}>
          {word('more')}
        </Button>
      ) : null}
    </div>
  );
}

function Tried({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const names = Object.keys(report.tried[0]?.params ?? {});
  const word = (key: string) => t(`desk:backtests.tried.${key}`);
  return (
    <div className="flex flex-col gap-3">
      <p className="max-w-[72ch] text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
        {t('desk:backtests.tried.note', { count: report.tried.length })}
      </p>
      <div className="-mx-5 max-h-[32rem] overflow-auto">
        <table className="w-full text-sm">
          <Head
            left={names.length}
            columns={[
              ...names,
              word('inSharpe'),
              word('outSharpe'),
              word('inReturn'),
              word('outReturn'),
              word('inDrawdown'),
              t('desk:backtests.table.trades'),
            ]}
          />
          <tbody style={strong}>
            {report.tried.map((row, i) => {
              const used = names.every((n) => row.params[n] === report.params[n]);
              return (
                <tr key={i} className="border-b last:border-b-0" style={{ ...edge, backgroundColor: used ? 'var(--color-bg-hover)' : undefined }}>
                  {names.map((n, k) => (
                    <td key={n} className="whitespace-nowrap px-3 py-2 tabular-nums first:pl-5">
                      {String(row.params[n])}
                      {used && k === names.length - 1 ? (
                        <span className="ml-2 text-xs" style={{ color: 'var(--color-accent-primary)' }}>
                          {word('chosen')}
                        </span>
                      ) : null}
                    </td>
                  ))}
                  <td className={TD}>{ratio(row.in_sharpe, locale)}</td>
                  <td className={TD}>{ratio(row.out_sharpe, locale)}</td>
                  <td className={TD}>{pctSigned(row.in_return_pct, locale)}</td>
                  <td className={TD}>{pctSigned(row.out_return_pct, locale)}</td>
                  <td className={TD}>{pct(row.in_max_drawdown_pct, locale)}</td>
                  <td className={TD}>{row.trades}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SettingsView({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const s = report.settings;
  const word = (key: string, values?: Record<string, string>) => t(`desk:backtests.settings.${key}`, values);
  const params = Object.entries(report.params);
  const facts: [string, string][] = [
    [word('data'), report.source],
    [word('bars'), money(report.bars, locale)],
    [word('capital'), money(s.capital, locale)],
    ...(report.rebalance ? [[word('rebalance'), word(`rebalances.${report.rebalance}`)] as [string, string]] : []),
    [word(report.holdings.length ? 'exposureMost' : 'exposure'), word('exposureValue', { value: pct(s.exposure * 100, locale) })],
    ...(s.risk === null ? [] : [[word('risk'), word('riskValue', { value: pct(s.risk * 100, locale) })] as [string, string]]),
    [word('fee'), word('bps', { value: String(s.fee_bps) })],
    [word('slippage'), word('bps', { value: String(s.slippage_bps) })],
    [word('financing'), pct(s.financing_pct, locale)],
    [word('riskFree'), pct(s.risk_free_pct, locale)],
    ...(report.file_path ? [[word('file'), report.file_path] as [string, string]] : []),
  ];
  return (
    <div className="grid gap-8 text-sm leading-6 lg:grid-cols-2">
      <div className="flex flex-col gap-6">
        {report.inputs.length ? (
          <Block title={word('inputs')}>
            <ul className="space-y-1">
              {report.inputs.map((input) => (
                <li key={`${input.kind}:${input.name}`} className="flex gap-3">
                  <span className="w-20 shrink-0" style={muted}>
                    {t(`desk:backtests.kind.${input.kind}`)}
                  </span>
                  <span style={strong}>{input.name}</span>
                </li>
              ))}
            </ul>
          </Block>
        ) : null}
        <Block title={word('params')}>
          {params.length ? (
            <ul className="space-y-1">
              {params.map(([name, value]) => (
                <li key={name} className="flex gap-3">
                  <span className="w-20 shrink-0 truncate" title={name} style={muted}>
                    {name}
                  </span>
                  <span className="tabular-nums" style={strong}>
                    {String(value)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p style={muted}>{word('none')}</p>
          )}
        </Block>
        {report.notes ? (
          <Block title={word('notes')}>
            <p style={{ color: 'var(--color-text-secondary)' }}>{report.notes}</p>
          </Block>
        ) : null}
      </div>
      <div>
        <dl>
          {facts.map(([name, value]) => (
            <div key={name} className="flex items-baseline justify-between gap-6 border-b py-2" style={edge}>
              <dt className="shrink-0" style={{ color: 'var(--color-text-secondary)' }}>
                {name}
              </dt>
              <dd className="min-w-0 break-words text-right tabular-nums" style={strong}>
                {value}
              </dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-xs" style={muted}>
          {word('fills')}
        </p>
      </div>
    </div>
  );
}

function Report({ run }: { run: DeskBacktest }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const ask = useAskInChat();
  const remove = useDeleteBacktest();
  const [view, setView] = useState<View>('overview');
  const { report } = run;
  const views = VIEWS.filter((v) => v !== 'tried' || report.tried.length > 1);
  return (
    <article className="rounded-xl border" style={card}>
      <header className="px-5 py-5">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <h3 className="title-font text-base font-semibold" style={strong}>
              {report.name}
            </h3>
            <p className="mt-1 text-xs" style={muted}>
              {t('desk:backtests.meta', {
                symbol: report.symbol,
                timeframe: report.timeframe,
                start: formatCalendarDay(report.start, locale),
                end: formatCalendarDay(report.end, locale),
                source: report.source,
              })}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              className="gap-2"
              onClick={() => void ask(t('desk:backtests.actions.improvePrompt', { name: report.name, symbol: report.symbol }), run.workspace_id)}
            >
              <MessageSquare aria-hidden="true" className="h-4 w-4" />
              {t('desk:backtests.actions.improve')}
            </Button>
            <Button variant="ghost" size="sm" disabled={remove.isPending} onClick={() => remove.mutate(run.backtest_id)}>
              {t('desk:backtests.actions.delete')}
            </Button>
          </div>
        </div>
        <p className="mt-3 max-w-[80ch] text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
          {report.rules}
        </p>
      </header>

      <Kpis report={report} />

      {report.warnings.length ? (
        <aside aria-label={t('desk:backtests.warnings')} className="flex gap-3 border-b px-5 py-3 text-sm leading-6" style={edge}>
          <TriangleAlert aria-hidden="true" className="mt-1 h-4 w-4 shrink-0" style={{ color: 'var(--color-warning)' }} />
          <ul style={{ color: 'var(--color-text-secondary)' }}>
            {report.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </aside>
      ) : null}

      <div role="tablist" aria-label={t('desk:backtests.views.label')} className="flex gap-5 overflow-x-auto border-b px-5" style={edge}>
        {views.map((value) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={view === value}
            onClick={() => setView(value)}
            className="tap-target -mb-px whitespace-nowrap border-b-2 py-3 text-sm transition-colors"
            style={{
              borderColor: view === value ? 'var(--color-accent-primary)' : 'transparent',
              color: view === value ? 'var(--color-text-primary)' : 'var(--color-text-tertiary)',
            }}
          >
            {t(`desk:backtests.views.${value}`)}
          </button>
        ))}
      </div>
      <div className="flex flex-col gap-8 px-5 py-5">
        {view === 'overview' ? <Overview report={report} /> : null}
        {view === 'trades' ? <Trades report={report} /> : null}
        {view === 'tried' ? <Tried report={report} /> : null}
        {view === 'settings' ? <SettingsView report={report} /> : null}
      </div>
    </article>
  );
}

/** The Desk's backtests: every saved run side by side, and the picked one's report under them. */
export function BacktestsTab() {
  const { t } = useTranslation();
  const ask = useAskInChat();
  const runs = useBacktests();
  const [picked, setPicked] = useState<string | null>(null);
  // The newest opens on its own; a picked run that was deleted gives way to it.
  const selected = runs.data?.find((r) => r.backtest_id === picked)?.backtest_id ?? runs.data?.[0]?.backtest_id ?? null;
  const run = useBacktest(selected);

  if (runs.isPending) return <Waiting label={t('desk:backtests.loading')} />;
  if (runs.isError) {
    return (
      <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
        {t('desk:backtests.errors.load')}
      </p>
    );
  }
  if (!selected) {
    return (
      <section className="dot-grid rounded-xl border px-6 py-12 text-center" style={edge}>
        <h2 className="title-font text-lg font-semibold" style={strong}>
          {t('desk:backtests.empty.title')}
        </h2>
        <p className="mx-auto mt-2 max-w-md text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
          {t('desk:backtests.empty.body')}
        </p>
        <div className="mx-auto mt-6 flex max-w-xl flex-col gap-2">
          {STARTERS.map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => void ask(t(`desk:backtests.starters.${key}`))}
              className="flex items-center justify-between gap-3 rounded-lg border px-4 py-3 text-left text-sm transition-colors hover:bg-(--color-bg-hover)"
              style={{ ...edge, ...strong }}
            >
              {t(`desk:backtests.starters.${key}`)}
              <ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0" style={muted} />
            </button>
          ))}
        </div>
      </section>
    );
  }
  return (
    <>
      <RunsTable runs={runs.data} selected={selected} onSelect={setPicked} />
      {run.isPending ? (
        <Waiting label={t('desk:backtests.loadingRun')} />
      ) : run.isError ? (
        <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
          {t('desk:backtests.errors.run')}
        </p>
      ) : (
        <Report key={run.data.backtest_id} run={run.data} />
      )}
    </>
  );
}
