// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { tradingViewSymbol } from '../tradingViewSymbol';

describe('tradingViewSymbol', () => {
  it.each([
    ['AAPL', 'AAPL'],
    ['NASDAQ:NVDA', 'NASDAQ:NVDA'],
    ['BRK-B', 'BRK.B'],
    ['GC=F', 'TVC:GOLD'],
    ['cl=f', 'TVC:USOIL'],
    ['EURUSD=X', 'FX_IDC:EURUSD'],
    ['JPY=X', 'FX_IDC:USDJPY'],
    ['BTC-USD', 'CRYPTO:BTCUSD'],
    ['X:ETHUSD', 'CRYPTO:ETHUSD'],
    ['600519.SS', 'SSE:600519'],
    ['BBD-B.TO', 'TSX:BBD.B'],
  ])('names %s as %s', (ours, theirs) => expect(tradingViewSymbol(ours)).toBe(theirs));

  // The embed answers these with "this symbol isn't available here", or with another instrument.
  it.each(['ES=F', 'ZC=F', '^GSPC', 'GSPC', 'I:SPX', '0700.HK', '7203.T', 'VOD.L', 'VNM.VN', '600519'])(
    'has nothing for %s',
    (ours) => expect(tradingViewSymbol(ours)).toBeNull(),
  );
});
