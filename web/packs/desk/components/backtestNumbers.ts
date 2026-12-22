import { createDateFormatter, createFormatter, DASH } from '@/lib/format';

const whole = createFormatter({ maximumFractionDigits: 0 });
const wholeSigned = createFormatter({ maximumFractionDigits: 0, signDisplay: 'exceptZero' });
const one = createFormatter({ minimumFractionDigits: 1, maximumFractionDigits: 1 });
const oneSigned = createFormatter({ minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' });
const two = createFormatter({ minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fine = createFormatter({ minimumFractionDigits: 4, maximumFractionDigits: 5 });
// The engine's times are UTC, a daily bar's its date at midnight there, so a
// reader's own zone would show the day before.
const day = createDateFormatter({ dateStyle: 'medium', timeZone: 'UTC' });

/** Account money: the run's currency is its instrument's, which the record does not name. */
export const money = (n: number, locale: string) => whole(n, locale);
export const moneySigned = (n: number, locale: string) => wholeSigned(n, locale);
export const pct = (n: number | null, locale: string) => (n === null ? DASH : `${one(n, locale)}%`);
export const pctSigned = (n: number | null, locale: string) => (n === null ? DASH : `${oneSigned(n, locale)}%`);
export const cell = (n: number, locale: string) => oneSigned(n, locale);
export const ratio = (n: number | null, locale: string) => (n === null ? DASH : two(n, locale));
export const plainPrice = (n: number, locale: string) => (Math.abs(n) < 20 ? fine(n, locale) : two(n, locale));
export const formatDay = (seconds: number, locale: string) => day(new Date(seconds * 1000), locale);
