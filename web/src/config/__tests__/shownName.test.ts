// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';

async function withBrand(name: string) {
  vi.resetModules();
  vi.stubEnv('VITE_BRAND_NAME', name);
  return (await import('../brand')).shownName;
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('shownName', () => {
  it('shows a product of its own in place of the names we ship', async () => {
    const shownName = await withBrand('AlphaSharpe');
    expect(shownName('langalpha-research')).toBe('alphasharpe-research');
    expect(shownName('langalpha-doc')).toBe('alphasharpe-doc');
    expect(shownName('langalpha_service')).toBe('alphasharpe_service');
  });

  it('leaves every other name as it is', async () => {
    const shownName = await withBrand('AlphaSharpe');
    expect(shownName('yfinance')).toBe('yfinance');
    expect(shownName('langalphabet')).toBe('langalphabet');
    expect(shownName('my-langalpha-notes')).toBe('my-langalpha-notes');
  });

  it('changes nothing for LangAlpha itself', async () => {
    const shownName = await withBrand('LangAlpha');
    expect(shownName('langalpha-research')).toBe('langalpha-research');
  });
});
