// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { parseTurnAnchor, turnAnchorId } from '../turnAnchor';

describe('turn anchors', () => {
  it('numbers questions from one and reads them back', () => {
    expect(turnAnchorId(0)).toBe('turn-1');
    expect(parseTurnAnchor('#turn-1')).toBe(0);
    expect(parseTurnAnchor('turn-12')).toBe(11);
    expect(parseTurnAnchor(`#${turnAnchorId(41)}`)).toBe(41);
  });

  it('refuses anything else', () => {
    for (const hash of ['', '#', '#turn-0', '#turn-01', '#turn-x', '#turn-1a', '#file=a', '#turn-1234567']) {
      expect(parseTurnAnchor(hash)).toBeNull();
    }
  });
});
