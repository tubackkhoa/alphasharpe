import type { BacktestReport } from '../api';

/** Percent below the highest equity so far at each point, the starting capital included. */
export function drawdowns(report: Pick<BacktestReport, 'points' | 'settings'>): number[] {
  let peak = report.settings.capital;
  return report.points.map(([, equity]) => {
    peak = Math.max(peak, equity);
    return (equity / peak - 1) * 100;
  });
}

export interface YearRow {
  year: number;
  /** January first; null for a month outside the test. */
  months: (number | null)[];
  total: number;
}

/** Monthly percents as one row per year, each year's total compounded. */
export function monthlyRows(monthly: BacktestReport['monthly']): YearRow[] {
  const rows = new Map<number, (number | null)[]>();
  for (const [year, month, value] of monthly) {
    const months = rows.get(year) ?? Array<number | null>(12).fill(null);
    months[month - 1] = value;
    rows.set(year, months);
  }
  return [...rows]
    .sort(([a], [b]) => b - a)
    .map(([year, months]) => ({
      year,
      months,
      total: (months.reduce<number>((all, m) => all * (1 + (m ?? 0) / 100), 1) - 1) * 100,
    }));
}
