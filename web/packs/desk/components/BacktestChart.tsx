import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  BaselineSeries,
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { useTheme } from '@/contexts/ThemeContext';
import { useLocale } from '@/hooks/useLocale';
import { createThemeResolver, useThemeTokens } from '@/lib/themeTokens';
import type { BacktestReport } from '../api';
import { benchmarkName, drawdowns } from './backtests';
import { formatDay, money, pct, plainPrice } from './backtestNumbers';
import { formatLevel } from './numbers';

const SOURCES = {
  strategy: '--color-chart-1',
  benchmark: '--color-text-tertiary',
  loss: '--color-loss',
  lossSoft: '--color-loss-soft',
  profit: '--color-profit',
  grid: '--color-border-muted',
  text: '--color-text-tertiary',
};
type Slot = keyof typeof SOURCES;
const DARK: Record<Slot, string> = {
  strategy: '#3987E5',
  benchmark: '#94A3A0',
  loss: '#F85149',
  lossSoft: 'rgba(248, 81, 73, 0.12)',
  profit: '#3FB950',
  grid: 'rgba(170, 220, 205, 0.09)',
  text: '#94A3A0',
};
const resolveColors = createThemeResolver<Slot>({ dark: SOURCES, light: SOURCES }, { dark: DARK, light: DARK });

const HEIGHT = 520;
/** Past this many trades their arrows cover the price; the table still lists every one. */
const MAX_MARKED = 150;

function Key({ color, label, value, dashed }: { color: string; label: string; value: string; dashed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span aria-hidden="true" className="w-4 border-t-2" style={{ borderColor: color, borderStyle: dashed ? 'dashed' : 'solid' }} />
      {label}
      <span className="tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
        {value}
      </span>
    </span>
  );
}

/**
 * The run over time in three panes on one time axis: equity against buy and
 * hold, the drawdown, and the price with each trade on it (for a portfolio,
 * the share of it invested). The legend reads
 * the bar under the pointer, and the last one otherwise.
 */
export function BacktestChart({ report }: { report: BacktestReport }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const { theme } = useTheme();
  const colors = useThemeTokens(resolveColors, theme);
  const box = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<number | null>(null);
  const portfolio = report.holdings.length > 0;
  const long = t('desk:backtests.chart.long');
  const short = t('desk:backtests.chart.short');
  const exit = t('desk:backtests.chart.exit');

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const { points, trades } = report;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: colors.text,
        panes: { separatorColor: colors.grid, enableResize: false },
      },
      grid: { vertLines: { visible: false }, horzLines: { color: colors.grid } },
      crosshair: { mode: CrosshairMode.Magnet },
      rightPriceScale: { borderVisible: false },
      // Fifteen years fit a phone only at a fraction of a pixel per bar.
      timeScale: { minBarSpacing: 0.01, borderColor: colors.grid, timeVisible: !/day|week|month/.test(report.timeframe) },
      localization: { locale },
      // The page scrolls past the chart; pinch and drag still zoom and pan it.
      handleScroll: { mouseWheel: false, vertTouchDrag: false },
      handleScale: { mouseWheel: false },
    });
    const quiet = { priceLineVisible: false, lastValueVisible: false, lineWidth: 2 as const };
    const amount = { type: 'custom' as const, minMove: 0.01, formatter: (v: number) => money(v, locale) };
    const decimals = Math.abs(points[points.length - 1][3]) < 20 ? 4 : 2;
    const line = (i: 1 | 2 | 3) => points.map((p) => ({ time: p[0] as UTCTimestamp, value: p[i] }));

    chart
      .addSeries(LineSeries, { ...quiet, color: colors.benchmark, lineWidth: 1, lineStyle: LineStyle.Dashed, priceFormat: amount }, 0)
      .setData(line(2));
    chart.addSeries(LineSeries, { ...quiet, color: colors.strategy, priceFormat: amount }, 0).setData(line(1));

    const under = drawdowns(report);
    chart
      .addSeries(
        BaselineSeries,
        {
          ...quiet,
          lineWidth: 1,
          baseValue: { type: 'price', price: 0 },
          topLineColor: 'transparent',
          topFillColor1: 'transparent',
          topFillColor2: 'transparent',
          bottomLineColor: colors.loss,
          bottomFillColor1: colors.lossSoft,
          bottomFillColor2: colors.lossSoft,
          priceFormat: { type: 'custom', minMove: 0.01, formatter: (v: number) => pct(v, locale) },
        },
        1,
      )
      .setData(points.map((p, i) => ({ time: p[0] as UTCTimestamp, value: under[i] })));

    const price = chart.addSeries(
      LineSeries,
      {
        ...quiet,
        color: colors.text,
        lineWidth: 1,
        priceFormat: { type: 'custom', minMove: 0.00001, formatter: (v: number) => (portfolio ? pct(v, locale) : formatLevel(v, decimals, locale)) },
      },
      2,
    );
    price.setData(line(3));
    // A portfolio's trades are in many instruments, and its pane shows none of their prices.
    if (!portfolio && trades.length <= MAX_MARKED) {
      // With room for them the arrows carry words; past a few dozen the shape and side of the line say it.
      const worded = trades.length <= 12;
      const markers: SeriesMarker<Time>[] = trades.flatMap((trade) => {
        const isLong = trade.side === 'long';
        return [
          {
            time: trade.entry_time as UTCTimestamp,
            position: isLong ? ('belowBar' as const) : ('aboveBar' as const),
            shape: isLong ? ('arrowUp' as const) : ('arrowDown' as const),
            color: colors.strategy,
            text: worded ? (isLong ? long : short) : undefined,
          },
          {
            time: trade.exit_time as UTCTimestamp,
            position: isLong ? ('aboveBar' as const) : ('belowBar' as const),
            shape: 'circle' as const,
            color: trade.pnl > 0 ? colors.profit : colors.loss,
            text: worded ? exit : undefined,
          },
        ];
      });
      createSeriesMarkers(price, markers.sort((a, b) => Number(a.time) - Number(b.time)));
    }

    const [equityPane, drawdownPane, pricePane] = chart.panes();
    equityPane.setStretchFactor(5);
    drawdownPane.setStretchFactor(2);
    pricePane.setStretchFactor(3);
    chart.timeScale().fitContent();

    const index = new Map(points.map((p, i) => [p[0], i]));
    chart.subscribeCrosshairMove((move) => setAt(move.time === undefined ? null : (index.get(Number(move.time)) ?? null)));
    return () => chart.remove();
  }, [report, portfolio, colors, locale, long, short, exit]);

  const i = at !== null && at < report.points.length ? at : report.points.length - 1;
  const [time, equity, benchmark, price] = report.points[i];
  const under = drawdowns(report)[i];
  return (
    <figure>
      <figcaption
        className="flex flex-wrap items-center gap-x-5 gap-y-1 pb-3 text-xs"
        style={{ color: 'var(--color-text-secondary)' }}
      >
        <span className="tabular-nums">{formatDay(time, locale)}</span>
        <Key color={colors.strategy} label={t('desk:backtests.chart.strategy')} value={money(equity, locale)} />
        <Key color={colors.benchmark} dashed label={benchmarkName(report, t)} value={money(benchmark, locale)} />
        <Key color={colors.loss} label={t('desk:backtests.chart.drawdown')} value={pct(under, locale)} />
        <Key color={colors.text} label={t(portfolio ? 'desk:backtests.chart.invested' : 'desk:backtests.chart.price')} value={portfolio ? pct(price, locale) : plainPrice(price, locale)} />
      </figcaption>
      <div ref={box} role="img" aria-label={t('desk:backtests.chart.label')} style={{ height: HEIGHT }} />
    </figure>
  );
}
