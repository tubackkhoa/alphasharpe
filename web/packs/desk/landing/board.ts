import { CALENDARS } from './calendars.generated';
import { EXCHANGES, type Exchange } from './exchanges';
import { marketState, type CalendarTable, type MarketState, type Phase } from './marketClock';

export interface BoardRow {
  exchange: Exchange;
  state: MarketState;
  /** The exchange's time zone, for its local clock. */
  tz: string;
}

/** Trading first, then markets paused for lunch, then closed ones. */
const PHASE_ORDER: Record<Phase, number> = { open: 0, break: 1, closed: 2 };

/**
 * The board's order at `now`: markets in session above the rest, each group
 * by market cap, largest first.
 */
export function rankBoard(
  now: number,
  exchanges: readonly Exchange[] = EXCHANGES,
  calendars: CalendarTable = CALENDARS,
): BoardRow[] {
  return exchanges
    .map((exchange) => {
      const calendar = calendars[exchange.calendar];
      return { exchange, state: marketState(calendar, now), tz: calendar.tz };
    })
    .sort(
      (a, b) =>
        PHASE_ORDER[a.state.phase] - PHASE_ORDER[b.state.phase] || b.exchange.capUsdT - a.exchange.capUsdT,
    );
}

export interface BoardSummary {
  openCount: number;
  openCapUsdT: number;
  totalCapUsdT: number;
  /** The closed or paused market that trades next, and when. */
  next: { exchange: Exchange; at: number } | null;
}

export function summarize(rows: readonly BoardRow[]): BoardSummary {
  let openCount = 0;
  let openCapUsdT = 0;
  let totalCapUsdT = 0;
  let next: BoardSummary['next'] = null;
  for (const { exchange, state } of rows) {
    totalCapUsdT += exchange.capUsdT;
    if (state.phase === 'open') {
      openCount += 1;
      openCapUsdT += exchange.capUsdT;
    } else if (state.changesAt !== null && (next === null || state.changesAt < next.at)) {
      next = { exchange, at: state.changesAt };
    }
  }
  return { openCount, openCapUsdT, totalCapUsdT, next };
}

/** A span to a phase change, split for the copy that words it. */
export function spanParts(ms: number): { d: number; h: number; m: number } {
  const minutes = Math.max(0, Math.ceil(ms / 60_000));
  return { d: Math.floor(minutes / 1440), h: Math.floor((minutes % 1440) / 60), m: minutes % 60 };
}
