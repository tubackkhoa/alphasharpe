// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { SUPPORTED_LOCALES } from '../locale';
import { DEFAULT_LOCALE, resolveLocale } from '../resolveLocale';

const resolve = (cookie: string, language: string) => resolveLocale(cookie, language, SUPPORTED_LOCALES, DEFAULT_LOCALE);

describe('the browser picks the language until the person does', () => {
  it.each([
    ['vi', 'vi-VN'],
    ['vi-VN', 'vi-VN'],
    ['zh', 'zh-CN'],
    ['zh-CN', 'zh-CN'],
    ['en-GB', 'en-US'],
    ['fr-FR', 'en-US'],
    ['', 'en-US'],
  ])('a browser in %j opens in %s', (language, expected) => {
    expect(resolve('', language)).toBe(expected);
  });

  it('a language picked in the app wins over the browser', () => {
    expect(resolve('locale=en-US', 'vi-VN')).toBe('en-US');
    expect(resolve('locale=vi-VN', 'en-US')).toBe('vi-VN');
  });
});
