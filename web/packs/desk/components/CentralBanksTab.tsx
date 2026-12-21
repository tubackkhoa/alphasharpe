import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowRight, ExternalLink } from 'lucide-react';
import { Loader } from '@/components/ui/loader';
import { TextShimmer } from '@/components/ui/text-shimmer';
import { useLocale } from '@/hooks/useLocale';
import { mediumDate } from '@/lib/format';
import type { CentralBank, CentralBankOfficial, OfficialItem, OfficialRoster } from '../api';
import { useOfficialItems, useOfficials, useSetFollow } from '../hooks';
import { useAskInChat } from './askInChat';
import { MonitorsSection } from './MonitorsSection';

const MUTED = { borderColor: 'var(--color-border-muted)' } as const;

function FollowButton({
  label,
  pressed,
  disabled,
  onToggle,
}: {
  label: string;
  pressed: boolean;
  disabled?: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      aria-pressed={pressed}
      aria-label={label}
      disabled={disabled}
      onClick={onToggle}
      className="tap-target shrink-0 rounded-full border px-3 py-1 text-xs transition-colors disabled:cursor-default"
      style={{
        borderColor: pressed ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
        color: pressed ? 'var(--color-text-primary)' : 'var(--color-text-secondary)',
        opacity: disabled ? 0.6 : undefined,
      }}
    >
      {pressed ? t('desk:banks.following') : t('desk:banks.follow')}
    </button>
  );
}

function VoteBadge({ official, year }: { official: CentralBankOfficial; year: number }) {
  const { t } = useTranslation();
  if (!official.vote || official.vote === 'no') return null;
  const strong = official.vote === 'yes';
  return (
    <span
      className="shrink-0 rounded-md border px-1.5 py-0.5 text-xs"
      style={{
        borderColor: strong ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
        color: strong ? 'var(--color-accent-primary)' : 'var(--color-text-secondary)',
      }}
    >
      {t(`desk:banks.vote.${official.vote}`, { year })}
    </span>
  );
}

function BankCard({ bank, officials, year }: { bank: CentralBank; officials: CentralBankOfficial[]; year: number }) {
  const { t } = useTranslation();
  const follow = useSetFollow();
  const busy = follow.isPending;
  return (
    <section
      aria-label={bank.name}
      className="rounded-xl border px-5 sm:px-6"
      style={{ ...MUTED, backgroundColor: 'var(--color-bg-card)' }}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 pt-4">
        <div className="min-w-0">
          <h3 className="title-font text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            {bank.name}
          </h3>
          <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
            {t(`desk:banks.committee.${bank.key}`, { defaultValue: '' })}
          </p>
        </div>
        <FollowButton
          label={t('desk:banks.followBank', { bank: bank.short })}
          pressed={bank.followed}
          disabled={busy}
          onToggle={() => follow.mutate({ key: bank.key, follow: !bank.followed })}
        />
      </div>
      <ul className="divide-y" style={MUTED}>
        {officials.map((o) => (
          <li key={o.key} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
            <div className="flex min-w-0 flex-1 basis-48 flex-col">
              <span className="truncate text-sm" style={{ color: 'var(--color-text-primary)' }}>
                {o.name}
              </span>
              <span className="truncate text-xs" style={{ color: 'var(--color-text-tertiary)' }} title={o.role}>
                {o.role}
              </span>
            </div>
            <VoteBadge official={o} year={year} />
            <FollowButton
              label={t('desk:banks.followOfficial', { name: o.name })}
              pressed={o.followed || bank.followed}
              // A followed bank covers its officials; unfollow the bank to pick among them.
              disabled={busy || bank.followed}
              onToggle={() => follow.mutate({ key: o.key, follow: !o.followed })}
            />
          </li>
        ))}
      </ul>
      {follow.isError ? (
        <p role="alert" className="pb-3 text-xs" style={{ color: 'var(--color-loss)' }}>
          {t('desk:banks.errors.follow')}
        </p>
      ) : null}
    </section>
  );
}

function ItemRow({ item, who }: { item: OfficialItem; who: string }) {
  const { t } = useTranslation();
  const locale = useLocale();
  return (
    <li className="flex flex-col gap-1 py-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
        <span className="rounded-md border px-1.5 py-0.5" style={{ ...MUTED, color: 'var(--color-text-secondary)' }}>
          {t(`desk:banks.kind.${item.kind}`)}
        </span>
        <span style={{ color: 'var(--color-text-secondary)' }}>{who}</span>
        <span aria-hidden="true">·</span>
        <time dateTime={item.published_at}>{mediumDate(new Date(item.published_at), locale)}</time>
      </div>
      <a
        href={item.url}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-start gap-1.5 text-sm hover:underline"
        style={{ color: 'var(--color-text-primary)' }}
      >
        <span>{item.title}</span>
        <ExternalLink aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-text-tertiary)' }} />
      </a>
      {item.summary ? (
        <p className="text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
          {item.summary}
        </p>
      ) : null}
    </li>
  );
}

function Feed({ roster }: { roster: OfficialRoster }) {
  const { t } = useTranslation();
  const items = useOfficialItems();
  const ask = useAskInChat();
  const [bank, setBank] = useState<string | null>(null);
  const names = new Map<string, string>([
    ...roster.banks.map((b) => [b.key, b.name] as const),
    ...roster.officials.map((o) => [o.key, o.name] as const),
  ]);
  const anyFollowed = roster.banks.some((b) => b.followed) || roster.officials.some((o) => o.followed);
  const shown = (items.data ?? []).filter((i) => !bank || i.bank === bank);
  const check = (
    <button
      type="button"
      disabled={!anyFollowed}
      onClick={() => void ask(t('desk:banks.checkPrompt'))}
      className="tap-target inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm transition-colors hover:bg-(--color-bg-hover) disabled:cursor-default disabled:opacity-50"
      style={{ ...MUTED, color: 'var(--color-text-primary)' }}
    >
      {t('desk:banks.check')}
      <ArrowRight aria-hidden="true" className="h-4 w-4" style={{ color: 'var(--color-text-tertiary)' }} />
    </button>
  );

  return (
    <section aria-labelledby="desk-banks-feed" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="desk-banks-feed" className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          {t('desk:banks.feed.title')}
        </h2>
        {check}
      </div>
      <div role="group" aria-label={t('desk:banks.feed.filter')} className="flex flex-wrap gap-2">
        {[null, ...roster.banks.map((b) => b.key)].map((key) => {
          const on = bank === key;
          return (
            <button
              key={key ?? 'all'}
              type="button"
              aria-pressed={on}
              onClick={() => setBank(key)}
              className="tap-target rounded-full border px-3 py-1 text-sm transition-colors"
              style={{
                borderColor: on ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
                color: on ? 'var(--color-text-primary)' : 'var(--color-text-tertiary)',
                backgroundColor: on ? 'var(--color-bg-card)' : 'transparent',
              }}
            >
              {key ? roster.banks.find((b) => b.key === key)?.short : t('desk:banks.feed.all')}
            </button>
          );
        })}
      </div>
      {items.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm">
          <Loader size={14} label={t('desk:banks.loading')} />
          <TextShimmer as="span">{t('desk:banks.loading')}</TextShimmer>
        </div>
      ) : items.isError ? (
        <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
          {t('desk:banks.errors.load')}
        </p>
      ) : !items.data.length ? (
        <div className="dot-grid rounded-xl border px-6 py-10 text-center" style={MUTED}>
          <h3 className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            {t('desk:banks.feed.empty.title')}
          </h3>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6" style={{ color: 'var(--color-text-secondary)' }}>
            {anyFollowed ? t('desk:banks.feed.empty.followed') : t('desk:banks.feed.empty.body')}
          </p>
        </div>
      ) : !shown.length ? (
        <p className="dot-grid rounded-xl border px-6 py-10 text-center text-sm" style={{ ...MUTED, color: 'var(--color-text-tertiary)' }}>
          {t('desk:banks.feed.empty.filtered')}
        </p>
      ) : (
        <ul className="divide-y rounded-xl border px-5 sm:px-6" style={{ ...MUTED, backgroundColor: 'var(--color-bg-card)' }}>
          {shown.map((item) => (
            <ItemRow key={item.item_id} item={item} who={names.get(item.official_key ?? item.bank) ?? item.bank} />
          ))}
        </ul>
      )}
    </section>
  );
}

/**
 * Central bank officials to follow, with this year's voters marked, and what
 * the agent recorded of what they said. Recording is the agent's: the tab
 * follows and reads.
 */
export function CentralBanksTab() {
  const { t } = useTranslation();
  const locale = useLocale();
  const roster = useOfficials();

  if (roster.isPending) {
    return (
      <div role="status" className="flex items-center gap-2 text-sm">
        <Loader size={14} label={t('desk:banks.loading')} />
        <TextShimmer as="span">{t('desk:banks.loading')}</TextShimmer>
      </div>
    );
  }
  if (roster.isError) {
    return (
      <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
        {t('desk:banks.errors.load')}
      </p>
    );
  }
  const { banks, officials, year, compiled } = roster.data;
  const [y, m, d] = compiled.split('-').map(Number);

  return (
    <div className="flex flex-col gap-8">
      <Feed roster={roster.data} />
      <MonitorsSection roster={roster.data} />
      <section aria-labelledby="desk-banks-officials" className="flex flex-col gap-3">
        <h2 id="desk-banks-officials" className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          {t('desk:banks.officials')}
        </h2>
        <div className="grid gap-4 lg:grid-cols-2">
          {banks.map((bank) => (
            <BankCard key={bank.key} bank={bank} officials={officials.filter((o) => o.bank === bank.key)} year={year} />
          ))}
        </div>
        <p className="text-xs leading-5" style={{ color: 'var(--color-text-tertiary)' }}>
          {t('desk:banks.roster', { date: mediumDate(new Date(y, m - 1, d), locale) })}{' '}
          {banks.map((bank, i) => (
            <span key={bank.key}>
              {i ? ' · ' : ''}
              <a href={bank.roster} target="_blank" rel="noopener noreferrer" className="hover:underline">
                {bank.short}
              </a>
            </span>
          ))}
        </p>
      </section>
    </div>
  );
}
