import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';
import { ArrowRight, ChevronRight, MessageSquare, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Disclosure } from '@/components/ui/Disclosure';
import { Loader } from '@/components/ui/loader';
import { TextShimmer } from '@/components/ui/text-shimmer';
import { useLocale } from '@/hooks/useLocale';
import { formatCalendarDay, percent } from '@/lib/format';
import type { DeskForecast, ForecastRecord, LinkStatus, ReasoningMap } from '../api';
import { useDeleteForecast, useDeleteMap, useDeskForecasts } from '../hooks';
import { useAskInChat } from './askInChat';

const MONO = { fontFamily: "'JetBrains Mono', 'Menlo', monospace", fontVariantNumeric: 'tabular-nums' } as const;
const STARTERS = ['cpi', 'earnings', 'fed'] as const;

const STATUS_COLOR: Record<LinkStatus, string> = {
  preserved: 'var(--color-profit)',
  reversed: 'var(--color-warning)',
  contradicted: 'var(--color-loss)',
  unverified: 'var(--color-text-tertiary)',
};

const score = (n: number) => n.toFixed(3);

function Fold({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div className="border-t" style={{ borderColor: 'var(--color-border-muted)' }}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((v) => !v)}
        className="tap-target flex w-full items-center gap-1.5 py-3 text-left text-sm"
        style={{ color: 'var(--color-text-secondary)' }}
      >
        <ChevronRight
          aria-hidden="true"
          className="h-4 w-4 shrink-0 transition-transform"
          style={{ transform: open ? 'rotate(90deg)' : undefined }}
        />
        {label}
      </button>
      <Disclosure open={open} id={id} className="pb-4">
        {children}
      </Disclosure>
    </div>
  );
}

function Stat({ label, value, sub, title }: { label: string; value: string; sub?: string; title?: string }) {
  return (
    <div title={title} className="rounded-xl border px-4 py-3" style={{ borderColor: 'var(--color-border-muted)', backgroundColor: 'var(--color-bg-card)' }}>
      <dt className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        {label}
      </dt>
      <dd className="mt-1 text-xl" style={{ ...MONO, color: 'var(--color-text-primary)' }}>
        {value}
      </dd>
      {sub ? (
        <dd className="mt-0.5 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
          {sub}
        </dd>
      ) : null}
    </div>
  );
}

/** How the scored forecasts did, against the bar an even guess sets. */
function RecordStrip({ record, events, series }: { record: ForecastRecord; events: number; series: number }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const none = t('desk:forecasts.record.none');
  return (
    <dl aria-label={t('desk:forecasts.record.label')} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Stat
        label={t('desk:forecasts.record.resolved')}
        value={String(record.resolved)}
        sub={record.open ? t('desk:forecasts.record.resolvedSub', { count: record.open }) : undefined}
      />
      <Stat
        label={t('desk:forecasts.record.hits')}
        value={record.resolved ? percent(record.hits / record.resolved, locale) : none}
        sub={record.resolved ? t('desk:forecasts.record.hitsSub', { hits: record.hits, n: record.resolved }) : undefined}
      />
      <Stat
        label={t('desk:forecasts.record.brier')}
        value={record.brier != null ? score(record.brier) : none}
        sub={record.even_brier != null ? t('desk:forecasts.record.brierSub', { even: score(record.even_brier) }) : undefined}
        title={t('desk:forecasts.record.brierHelp')}
      />
      <Stat
        label={t('desk:forecasts.record.memory')}
        value={String(events)}
        sub={series ? t('desk:forecasts.record.memorySub', { count: series }) : undefined}
      />
    </dl>
  );
}

function ForecastCard({ forecast, today }: { forecast: DeskForecast; today: string }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const navigate = useNavigate();
  const ask = useAskInChat();
  const remove = useDeleteForecast();
  const resolved = forecast.status === 'resolved';
  const due = !resolved && forecast.resolves_on <= today;
  const outcome = forecast.outcome?.trim().toLowerCase();
  const date = formatCalendarDay(forecast.resolves_on, locale);

  return (
    <article className="rounded-xl border" style={{ borderColor: 'var(--color-border-muted)', backgroundColor: 'var(--color-bg-card)' }}>
      <header className="px-5 pt-5 sm:px-6">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <h3 className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            {forecast.series}
            {forecast.instrument ? (
              <span className="ml-2 text-xs font-normal" style={{ ...MONO, color: 'var(--color-text-tertiary)' }}>
                {forecast.instrument}
              </span>
            ) : null}
          </h3>
          <span className="text-xs" style={{ color: due ? 'var(--color-warning)' : 'var(--color-text-tertiary)' }}>
            {resolved
              ? forecast.hit
                ? t('desk:forecasts.hit')
                : t('desk:forecasts.miss')
              : t(due ? 'desk:forecasts.due' : 'desk:forecasts.resolves', { date })}
          </span>
        </div>
        <p className="mt-1 text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
          {forecast.question}
        </p>
      </header>

      <ul className="space-y-2 px-5 py-4 sm:px-6">
        {forecast.options.map((option) => {
          const happened = resolved && option.label.trim().toLowerCase() === outcome;
          return (
            <li key={option.label} className="grid grid-cols-[minmax(0,1fr)_minmax(4rem,2fr)_3rem] sm:grid-cols-[12rem_1fr_3rem] items-center gap-3 text-sm">
              <span className="truncate" style={{ color: happened ? 'var(--color-text-primary)' : 'var(--color-text-secondary)', fontWeight: happened ? 600 : 400 }}>
                {option.label}
              </span>
              <span aria-hidden="true" className="h-1.5 overflow-hidden rounded-full" style={{ background: 'var(--color-bg-subtle)' }}>
                <span
                  className="block h-full rounded-full"
                  style={{
                    width: `${Math.round(option.probability * 100)}%`,
                    background: happened ? 'var(--color-profit)' : 'var(--color-text-tertiary)',
                  }}
                />
              </span>
              <span className="text-right" style={{ ...MONO, color: 'var(--color-text-primary)' }}>
                {percent(option.probability, locale)}
              </span>
            </li>
          );
        })}
      </ul>

      <div className="space-y-1 px-5 pb-4 text-sm leading-6 sm:px-6" style={{ color: 'var(--color-text-secondary)' }}>
        {resolved && forecast.outcome ? (
          <p>
            <span style={{ color: 'var(--color-text-primary)' }}>{t('desk:forecasts.outcome', { outcome: forecast.outcome })}</span>
            {forecast.actual ? ` ${t('desk:forecasts.actual', { actual: forecast.actual })}` : null}
            {forecast.brier != null ? (
              <span className="ml-2 text-xs" style={{ ...MONO, color: 'var(--color-text-tertiary)' }}>
                {t('desk:forecasts.score', { score: score(forecast.brier), even: score(forecast.even_brier) })}
              </span>
            ) : null}
          </p>
        ) : null}
        {forecast.rationale ? <p>{forecast.rationale}</p> : null}
        <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
          {t(`desk:forecasts.support.${forecast.size_support}`)}
        </p>
      </div>

      {forecast.link_checks.length ? (
        <div className="mx-5 sm:mx-6">
          <Fold label={t('desk:forecasts.checks', { count: forecast.link_checks.length })}>
            <ul className="space-y-2 text-sm leading-6">
              {forecast.link_checks.map((check, i) => (
                <li key={i} className="grid grid-cols-[4.5rem_8rem_1fr] gap-3">
                  <span style={{ ...MONO, color: 'var(--color-text-tertiary)' }}>{check.link}</span>
                  <span style={{ color: STATUS_COLOR[check.status] }}>{t(`desk:forecasts.status.${check.status}`)}</span>
                  <span style={{ color: 'var(--color-text-secondary)' }}>{check.evidence}</span>
                </li>
              ))}
            </ul>
          </Fold>
        </div>
      ) : null}

      <footer className="flex flex-wrap items-center justify-between gap-2 border-t px-3 py-2 sm:px-4" style={{ borderColor: 'var(--color-border-muted)' }}>
        <div className="flex flex-wrap items-center gap-1">
          {forecast.thread_id ? (
            <Button variant="ghost" size="sm" onClick={() => navigate(`/chat/t/${forecast.thread_id}`)}>
              <MessageSquare aria-hidden="true" className="h-4 w-4" />
              {t('desk:forecasts.actions.openChat')}
            </Button>
          ) : null}
          {resolved ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void ask(t('desk:forecasts.actions.againPrompt', { series: forecast.series }), forecast.workspace_id)}
            >
              <RefreshCw aria-hidden="true" className="h-4 w-4" />
              {t('desk:forecasts.actions.again')}
            </Button>
          ) : due ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void ask(t('desk:forecasts.actions.resolvePrompt', { question: forecast.question }), forecast.workspace_id)}
            >
              <RefreshCw aria-hidden="true" className="h-4 w-4" />
              {t('desk:forecasts.actions.resolve')}
            </Button>
          ) : null}
        </div>
        <Button variant="ghost" size="sm" disabled={remove.isPending} onClick={() => remove.mutate(forecast.forecast_id)}>
          {t('desk:forecasts.actions.delete')}
        </Button>
      </footer>
    </article>
  );
}

/** One remembered event: what mattered and how it connected, with no result in it. */
function MapBody({ map }: { map: ReasoningMap }) {
  const { t } = useTranslation();
  const remove = useDeleteMap();
  const names = new Map(map.factors.map((f) => [f.id, f.name]));
  const name = (id: string) => (id === 'target' ? t('desk:forecasts.map.target') : (names.get(id) ?? id));
  const heading = 'mb-2 text-xs font-medium';
  return (
    <div className="space-y-4 text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
      <section>
        <h5 className={heading} style={{ color: 'var(--color-text-tertiary)' }}>
          {t('desk:forecasts.map.links')}
        </h5>
        <ul className="space-y-3">
          {map.links.map((link) => (
            <li key={link.id}>
              <p style={{ color: 'var(--color-text-primary)' }}>
                {name(link.cause)} <span style={{ color: 'var(--color-text-tertiary)' }}>{t(`desk:forecasts.map.${link.relation}`)}</span> {name(link.effect)}
              </p>
              <p>{link.mechanism}</p>
              <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
                {t('desk:forecasts.map.holds')}: {link.holds_when} · {t('desk:forecasts.map.fails')}: {link.fails_when} · {link.source}
              </p>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h5 className={heading} style={{ color: 'var(--color-text-tertiary)' }}>
          {t('desk:forecasts.map.factors')}
        </h5>
        <ul className="list-disc space-y-1 pl-4">
          {map.factors.map((factor) => (
            <li key={factor.id}>
              <span style={{ color: 'var(--color-text-primary)' }}>{factor.name}</span>: {factor.watch}
            </li>
          ))}
        </ul>
      </section>
      {map.lesson ? (
        <p>
          <span style={{ color: 'var(--color-text-tertiary)' }}>{t('desk:forecasts.map.lesson')}: </span>
          {map.lesson}
        </p>
      ) : null}
      <p>
        <span style={{ color: 'var(--color-text-tertiary)' }}>{t('desk:forecasts.map.reopen')}: </span>
        {map.reopen}
      </p>
      <Button variant="ghost" size="sm" disabled={remove.isPending} onClick={() => remove.mutate(map.map_id)}>
        {t('desk:forecasts.map.forget')}
      </Button>
    </div>
  );
}

function MemorySeries({ series, maps }: { series: string; maps: ReasoningMap[] }) {
  const { t } = useTranslation();
  const locale = useLocale();
  return (
    <article className="rounded-xl border px-5 pt-4 sm:px-6" style={{ borderColor: 'var(--color-border-muted)', backgroundColor: 'var(--color-bg-card)' }}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 pb-3">
        <h4 className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          {series}
        </h4>
        <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
          {t('desk:forecasts.map.count', { count: maps.length })}
        </span>
      </div>
      {maps.map((map) => (
        <Fold key={map.map_id} label={t('desk:forecasts.map.meta', { event: map.event, date: formatCalendarDay(map.event_date, locale) })}>
          <MapBody map={map} />
        </Fold>
      ))}
    </article>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-xs font-medium uppercase tracking-wide" style={{ color: 'var(--color-text-tertiary)' }}>
        {title}
      </h2>
      {children}
    </section>
  );
}

/**
 * The Desk's forecasts: the record so far, the calls waiting for a result,
 * the scored ones, and what each series' past events left to check next time.
 */
export function ForecastsTab({ today }: { today: string }) {
  const { t } = useTranslation();
  const ask = useAskInChat();
  const query = useDeskForecasts(true);

  if (query.isPending) {
    return (
      <div role="status" className="flex items-center gap-2 text-sm">
        <Loader size={14} label={t('desk:forecasts.loading')} />
        <TextShimmer as="span">{t('desk:forecasts.loading')}</TextShimmer>
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
        {t('desk:forecasts.errors.load')}
      </p>
    );
  }

  const { record, forecasts, maps } = query.data;
  const open = forecasts.filter((f) => f.status === 'open');
  const scored = forecasts.filter((f) => f.status === 'resolved');
  const bySeries = new Map<string, ReasoningMap[]>();
  for (const map of maps) bySeries.set(map.series, [...(bySeries.get(map.series) ?? []), map]);

  if (!forecasts.length && !maps.length) {
    return (
      <section className="dot-grid rounded-xl border px-6 py-12 text-center" style={{ borderColor: 'var(--color-border-muted)' }}>
        <h2 className="title-font text-lg font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          {t('desk:forecasts.empty.title')}
        </h2>
        <p className="mx-auto mt-2 max-w-md text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
          {t('desk:forecasts.empty.body')}
        </p>
        <div className="mx-auto mt-6 flex max-w-xl flex-col gap-2">
          {STARTERS.map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => void ask(t(`desk:forecasts.starters.${key}`))}
              className="flex items-center justify-between gap-3 rounded-lg border px-4 py-3 text-left text-sm transition-colors hover:bg-(--color-bg-hover)"
              style={{ borderColor: 'var(--color-border-muted)', color: 'var(--color-text-primary)' }}
            >
              {t(`desk:forecasts.starters.${key}`)}
              <ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0" style={{ color: 'var(--color-text-tertiary)' }} />
            </button>
          ))}
        </div>
      </section>
    );
  }

  return (
    <>
      <RecordStrip record={record} events={maps.length} series={bySeries.size} />
      {open.length ? (
        <Section title={t('desk:forecasts.open')}>
          {open.map((f) => (
            <ForecastCard key={f.forecast_id} forecast={f} today={today} />
          ))}
        </Section>
      ) : null}
      {scored.length ? (
        <Section title={t('desk:forecasts.resolved')}>
          {scored.map((f) => (
            <ForecastCard key={f.forecast_id} forecast={f} today={today} />
          ))}
        </Section>
      ) : null}
      {bySeries.size ? (
        <Section title={t('desk:forecasts.memory')}>
          {[...bySeries].map(([series, list]) => (
            <MemorySeries key={series} series={series} maps={list} />
          ))}
        </Section>
      ) : null}
    </>
  );
}
