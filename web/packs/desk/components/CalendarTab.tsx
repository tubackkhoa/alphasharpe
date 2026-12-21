import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Loader } from '@/components/ui/loader';
import { TextShimmer } from '@/components/ui/text-shimmer';
import { useLocale } from '@/hooks/useLocale';
import { clockTime, DASH, grouped, weekdayMonthDay } from '@/lib/format';
import { EVENT_CATEGORIES, type EconomicEvent, type EventCategory } from '../api';
import { useEconomicEvents } from '../hooks';
import { calendarWindow, groupByDay, shiftDay } from './calendar';

const MONO = { fontFamily: "'JetBrains Mono', 'Menlo', monospace", fontVariantNumeric: 'tabular-nums' } as const;

/** Rate decisions read apart from data releases at a glance. */
const BANKS: ReadonlySet<EventCategory> = new Set(['fomc', 'boe', 'ecb', 'boj']);

function Value({ label, value, strong }: { label: string; value: number | null; strong?: boolean }) {
  const locale = useLocale();
  return (
    <div className="min-w-[4.5rem]">
      <dt className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        {label}
      </dt>
      <dd
        className="text-sm"
        style={{ ...MONO, color: strong && value != null ? 'var(--color-text-primary)' : 'var(--color-text-secondary)' }}
      >
        {value == null ? DASH : grouped(value, locale)}
      </dd>
    </div>
  );
}

function EventRow({ event, at }: { event: EconomicEvent; at: number }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const category = event.category as EventCategory;
  return (
    <li className="flex flex-wrap items-center gap-x-5 gap-y-2 py-3">
      <span className="w-16 shrink-0 text-sm" style={{ ...MONO, color: 'var(--color-text-secondary)' }}>
        {event.time_tba ? t('desk:calendar.timeTbc') : clockTime(at, locale)}
      </span>
      <div className="flex min-w-0 flex-1 basis-56 items-center gap-2">
        <span
          className="shrink-0 rounded-md border px-1.5 py-0.5 text-xs"
          style={{
            borderColor: 'var(--color-border-muted)',
            color: BANKS.has(category) ? 'var(--color-accent-primary)' : 'var(--color-text-secondary)',
          }}
        >
          {t(`desk:calendar.category.${category}`)}
        </span>
        <span className="min-w-0 truncate text-sm" style={{ color: 'var(--color-text-primary)' }} title={event.event}>
          {event.event}
        </span>
        <span className="shrink-0 text-xs" style={{ ...MONO, color: 'var(--color-text-tertiary)' }}>
          {event.country}
        </span>
      </div>
      {event.source === 'schedule' ? (
        <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
          {t('desk:calendar.scheduled')}
        </span>
      ) : (
        <dl className="flex gap-4">
          <Value label={t('desk:calendar.previous')} value={event.previous} />
          <Value label={t('desk:calendar.estimate')} value={event.estimate} />
          <Value label={t('desk:calendar.actual')} value={event.actual} strong />
        </dl>
      )}
    </li>
  );
}

/**
 * The week behind and two weeks ahead of the central bank decisions and data
 * releases traders plan around, by the reader's own days, with a chip per
 * event type to narrow it.
 */
export function CalendarTab({ today }: { today: string }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const { from, to } = calendarWindow(today);
  const events = useEconomicEvents(from, to);
  const [shown, setShown] = useState<ReadonlySet<EventCategory>>(() => new Set(EVENT_CATEGORIES));

  const toggle = (category: EventCategory) =>
    setShown((prev) => {
      const next = new Set(prev);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });

  const days = events.data ? groupByDay(events.data, shown) : [];
  // Every row from the publishers' calendars means no data source answered.
  const scheduleOnly = !!events.data?.length && events.data.every((e) => e.source === 'schedule');
  const dayLabel = (day: string) => {
    if (day === today) return t('desk:calendar.today');
    if (day === shiftDay(today, 1)) return t('desk:calendar.tomorrow');
    const [y, m, d] = day.split('-').map(Number);
    return weekdayMonthDay(new Date(y, m - 1, d), locale);
  };

  return (
    <div className="flex flex-col gap-5">
      <div role="group" aria-label={t('desk:calendar.filter')} className="flex flex-wrap gap-2">
        {EVENT_CATEGORIES.map((category) => {
          const on = shown.has(category);
          return (
            <button
              key={category}
              type="button"
              aria-pressed={on}
              onClick={() => toggle(category)}
              className="tap-target rounded-full border px-3 py-1 text-sm transition-colors"
              style={{
                borderColor: on ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
                color: on ? 'var(--color-text-primary)' : 'var(--color-text-tertiary)',
                backgroundColor: on ? 'var(--color-bg-card)' : 'transparent',
              }}
            >
              {t(`desk:calendar.category.${category}`)}
            </button>
          );
        })}
      </div>

      {scheduleOnly ? (
        <p className="text-sm leading-6" style={{ color: 'var(--color-text-tertiary)' }}>
          {t('desk:calendar.scheduleOnly')}
        </p>
      ) : null}

      {events.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm">
          <Loader size={14} label={t('desk:calendar.loading')} />
          <TextShimmer as="span">{t('desk:calendar.loading')}</TextShimmer>
        </div>
      ) : events.isError ? (
        <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
          {t('desk:calendar.errors.load')}
        </p>
      ) : !events.data.length ? (
        <section
          className="dot-grid rounded-xl border px-6 py-12 text-center"
          style={{ borderColor: 'var(--color-border-muted)' }}
        >
          <h2 className="title-font text-lg font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            {t('desk:calendar.empty.title')}
          </h2>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
            {t('desk:calendar.empty.body')}
          </p>
        </section>
      ) : !days.length ? (
        <p className="dot-grid rounded-xl border px-6 py-12 text-center text-sm" style={{ borderColor: 'var(--color-border-muted)', color: 'var(--color-text-tertiary)' }}>
          {t('desk:calendar.empty.filtered')}
        </p>
      ) : (
        days.map(({ day, events: rows }) => (
          <section
            key={day}
            aria-label={dayLabel(day)}
            className="rounded-xl border px-5 sm:px-6"
            style={{
              borderColor: day === today ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
              backgroundColor: 'var(--color-bg-card)',
              opacity: day < today ? 0.8 : undefined,
            }}
          >
            <h3 className="title-font pt-4 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              {dayLabel(day)}
            </h3>
            <ul className="divide-y" style={{ borderColor: 'var(--color-border-muted)' }}>
              {rows.map(({ event, at }) => (
                <EventRow key={`${event.date}|${event.country}|${event.event}`} event={event} at={at} />
              ))}
            </ul>
          </section>
        ))
      )}
    </div>
  );
}
