/**
 * The desk pack's query keys, so one prefix refreshes every read. Apart from
 * the page because the shell's feed handler reads them, and what the shell
 * imports loads with the app.
 */
export const deskKeys = {
  all: ['desk'] as const,
  plans: (status: string) => [...deskKeys.all, 'plans', status] as const,
  forecasts: () => [...deskKeys.all, 'forecasts'] as const,
  calendar: (from: string, to: string) => [...deskKeys.all, 'calendar', from, to] as const,
  /** The roster with follows; its items sit under it, so one key refreshes both. */
  officials: () => [...deskKeys.all, 'officials'] as const,
  officialItems: () => [...deskKeys.officials(), 'items'] as const,
  /** The list; one run sits under it, so one key refreshes both. */
  backtests: () => [...deskKeys.all, 'backtests'] as const,
  backtest: (id: string) => [...deskKeys.backtests(), id] as const,
  prices: (symbols: readonly string[]) => [...deskKeys.all, 'prices', ...symbols] as const,
};
