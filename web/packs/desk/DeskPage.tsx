import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowRight } from 'lucide-react';
import { SidebarReveal } from '@/components/Sidebar/SidebarReveal';
import { Loader } from '@/components/ui/loader';
import { TextShimmer } from '@/components/ui/text-shimmer';
import { useNow } from '@/hooks/useNow';
import type { PlanStatus } from './api';
import { useAskInChat } from './components/askInChat';
import { BacktestsTab } from './components/BacktestsTab';
import { CalendarTab } from './components/CalendarTab';
import { CentralBanksTab } from './components/CentralBanksTab';
import { ForecastsTab } from './components/ForecastsTab';
import { PlanCard } from './components/PlanCard';
import { useDeskPlans } from './hooks';

const STARTERS = ['gold', 'stock', 'fx'] as const;
const TABS = ['open', 'closed', 'forecasts', 'backtests', 'calendar', 'banks'] as const;
type Tab = Extract<PlanStatus, 'open' | 'closed'> | 'forecasts' | 'backtests' | 'calendar' | 'banks';
const LEAD: Partial<Record<Tab, string>> = {
  forecasts: 'desk:forecasts.lead',
  backtests: 'desk:backtests.lead',
  calendar: 'desk:calendar.lead',
  banks: 'desk:banks.lead',
};

/** The reader's calendar day, `YYYY-MM-DD`, for "has this plan run out". */
function localDay(now: number): string {
  const d = new Date(now);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/**
 * The Desk: every trade plan the agent recorded, against the live price,
 * newest first. A newer plan on an instrument replaces the older one, so the
 * open tab is the book as it stands.
 */
export default function DeskPage() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<Tab>('open');
  // The forecasts, backtests, calendar and banks tabs read their own rows; the plans stay on the open list.
  const plans = useDeskPlans(tab === 'closed' ? 'closed' : 'open');
  const today = localDay(useNow(60_000));
  const ask = useAskInChat();

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div
        className="flex min-h-14 shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b px-4 py-2 sm:px-6"
        style={{ borderColor: 'var(--color-border-muted)' }}
      >
        <div className="flex items-center gap-3">
          <SidebarReveal />
          <h1 className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            {t('desk:title')}
          </h1>
        </div>
        <span aria-hidden="true" className="hidden h-5 w-px sm:block" style={{ background: 'var(--color-border-muted)' }} />
        <div role="tablist" aria-label={t('desk:tabs.label')} className="scrollbar-none -mb-2 flex max-w-full items-stretch gap-4 self-stretch overflow-x-auto pb-2">
          {TABS.map((value) => {
            const selected = tab === value;
            return (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => setTab(value)}
                className="tap-target relative whitespace-nowrap text-sm transition-colors"
                style={{ color: selected ? 'var(--color-text-primary)' : 'var(--color-text-tertiary)' }}
              >
                {t(`desk:tabs.${value}`)}
                {selected ? (
                  <span
                    aria-hidden="true"
                    className="absolute inset-x-0 -bottom-2 h-0.5 rounded-full"
                    style={{ background: 'var(--color-accent-primary)' }}
                  />
                ) : null}
              </button>
            );
          })}
        </div>
      </div>

      {/* Starts under the bar's title, as a terminal's panes do, rather than centring. */}
      <main className="flex w-full max-w-[1200px] flex-col gap-5 px-4 py-6 sm:px-6">
        <p className="max-w-[72ch] text-sm leading-6" style={{ color: 'var(--color-text-tertiary)' }}>
          {t(LEAD[tab] ?? 'desk:lead')}
        </p>

        {tab === 'forecasts' ? (
          <ForecastsTab today={today} />
        ) : tab === 'backtests' ? (
          <BacktestsTab />
        ) : tab === 'calendar' ? (
          <CalendarTab today={today} />
        ) : tab === 'banks' ? (
          <CentralBanksTab />
        ) : plans.isPending ? (
          <div role="status" className="flex items-center gap-2 text-sm">
            <Loader size={14} label={t('desk:loading')} />
            <TextShimmer as="span">{t('desk:loading')}</TextShimmer>
          </div>
        ) : plans.isError ? (
          <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
            {t('desk:errors.load')}
          </p>
        ) : plans.data.length ? (
          plans.data.map((plan) => <PlanCard key={plan.plan_id} plan={plan} today={today} />)
        ) : tab === 'open' ? (
          <section
            className="dot-grid rounded-xl border px-6 py-12 text-center"
            style={{ borderColor: 'var(--color-border-muted)' }}
          >
            <h2 className="title-font text-lg font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              {t('desk:empty.title')}
            </h2>
            <p className="mx-auto mt-2 max-w-md text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
              {t('desk:empty.body')}
            </p>
            <div className="mx-auto mt-6 flex max-w-xl flex-col gap-2">
              {STARTERS.map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => void ask(t(`desk:starters.${key}`))}
                  className="flex items-center justify-between gap-3 rounded-lg border px-4 py-3 text-left text-sm transition-colors hover:bg-(--color-bg-hover)"
                  style={{ borderColor: 'var(--color-border-muted)', color: 'var(--color-text-primary)' }}
                >
                  {t(`desk:starters.${key}`)}
                  <ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0" style={{ color: 'var(--color-text-tertiary)' }} />
                </button>
              ))}
            </div>
          </section>
        ) : (
          <p className="dot-grid rounded-xl border px-6 py-12 text-center text-sm" style={{ borderColor: 'var(--color-border-muted)', color: 'var(--color-text-tertiary)' }}>
            {t('desk:empty.closed')}
          </p>
        )}
      </main>
    </div>
  );
}
