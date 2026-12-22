import { displaySpelling, usClassShare } from '@/lib/bars/exchanges';
import { isBareIndex } from '@/lib/indices';

/**
 * Our venue suffixes as TradingView names the venue. Only venues whose listings
 * its embed draws: it refuses London, Hong Kong, Tokyo, Seoul, Taipei,
 * Singapore and NSE ones outside its own site (checked 2026-12-22).
 */
const VENUES: Record<string, string> = {
  TO: 'TSX', PA: 'EURONEXT', AS: 'EURONEXT', DE: 'XETR', MI: 'MIL', MC: 'BME', SW: 'SIX',
  SH: 'SSE', SZ: 'SZSE', BO: 'BSE', AX: 'ASX',
};

/**
 * The embed draws no exchange's futures, so a metal or crude future is shown as
 * its spot market. Only ones quoted in the same unit; grains are in cents
 * here and dollars there.
 */
const SPOT_OF_FUTURE: Record<string, string> = {
  GC: 'TVC:GOLD', MGC: 'TVC:GOLD', SI: 'TVC:SILVER', SIL: 'TVC:SILVER', PL: 'TVC:PLATINUM', PA: 'TVC:PALLADIUM',
  HG: 'OANDA:XCUUSD', CL: 'TVC:USOIL', MCL: 'TVC:USOIL', BZ: 'TVC:UKOIL',
};

export function isFuture(symbol: string): boolean {
  return displaySpelling(symbol).endsWith('=F');
}

/**
 * What TradingView's embed calls `symbol`, or null when it cannot draw it.
 * Never our own spelling for want of a better one: the embed reads `BRK-B` as a
 * sum and draws some other price under it.
 */
export function tradingViewSymbol(symbol: string): string | null {
  const s = displaySpelling(symbol);
  // Already in TradingView's form (`NASDAQ:NVDA`); a provider's prefix is one letter.
  if (/^[A-Z_]{2,}:[A-Z0-9.!]+$/.test(s)) return s;
  const future = /^([A-Z0-9]+)=F$/.exec(s);
  if (future) return SPOT_OF_FUTURE[future[1]] ?? null;
  // Yahoo leaves the dollar out of a dollar pair (`JPY=X` is USD/JPY).
  const pair = /^([A-Z]{3})?([A-Z]{3})=X$/.exec(s);
  if (pair) return `FX_IDC:${pair[1] ?? 'USD'}${pair[2]}`;
  const coin = /^(?:X:([A-Z0-9]{2,10})USD|([A-Z0-9]{2,10})-USD)$/.exec(s);
  if (coin) return `CRYPTO:${coin[1] ?? coin[2]}USD`;
  const share = usClassShare(s);
  if (share) return share.join('.');
  const listed = /^([A-Z0-9-]+)\.([A-Z]+)$/.exec(s);
  if (listed) return VENUES[listed[2]] ? `${VENUES[listed[2]]}:${listed[1].replace('-', '.')}` : null;
  return /^[A-Z]{1,5}$/.test(s) && !isBareIndex(s) ? s : null;
}
