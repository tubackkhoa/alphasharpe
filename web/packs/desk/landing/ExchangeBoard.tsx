import { Fragment, useId, useLayoutEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useLocale } from '@/hooks/useLocale';
import { createFormatter, zonedClockTime } from '@/lib/format';
import { DURATION, EASE_OUT, cssEase } from '@/lib/motion';
import { cn } from '@/lib/utils';
import { rankBoard, spanParts, summarize, type BoardRow } from './board';
import type { Phase } from './marketClock';

const capFigure = createFormatter({ minimumFractionDigits: 1, maximumFractionDigits: 2 });
const sumFigure = createFormatter({ minimumFractionDigits: 1, maximumFractionDigits: 1 });
const utcClock = (now: number, locale: string) => zonedClockTime(now, locale, 'UTC');

function span(t: TFunction, ms: number): string {
  const { d, h, m } = spanParts(ms);
  if (d > 0) return t('landing.span.days', { d, h });
  if (h > 0) return t('landing.span.hours', { h, m: String(m).padStart(2, '0') });
  return t('landing.span.minutes', { m });
}

const PHASE_LABEL: Record<Phase, string> = {
  open: 'landing.board.open',
  break: 'landing.board.break',
  closed: 'landing.board.closed',
};

const PHASE_UNTIL: Record<Phase, string> = {
  open: 'landing.board.closesIn',
  break: 'landing.board.resumesIn',
  closed: 'landing.board.opensIn',
};

/**
 * Slides each row from where it stood to where it stands now (FLIP), so a
 * market opening or closing visibly climbs or drops through the table.
 */
function useRowFlip(order: string) {
  const body = useRef<HTMLTableSectionElement>(null);
  const tops = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const next = new Map<string, number>();
    for (const row of el.querySelectorAll<HTMLTableRowElement>('tr[data-key]')) {
      const key = row.dataset.key ?? '';
      const top = row.offsetTop;
      next.set(key, top);
      const before = tops.current.get(key);
      if (still || before === undefined || before === top || typeof row.animate !== 'function') continue;
      row.animate(
        [{ transform: `translateY(${before - top}px)` }, { transform: 'translateY(0)' }],
        { duration: DURATION.reveal * 1000, easing: cssEase(EASE_OUT) },
      );
    }
    tops.current = next;
  }, [order]);
  return body;
}

function groups(rows: readonly BoardRow[]): { phase: Phase; rows: BoardRow[]; start: number }[] {
  const out: { phase: Phase; rows: BoardRow[]; start: number }[] = [];
  rows.forEach((row, i) => {
    const last = out[out.length - 1];
    if (last && last.phase === row.state.phase) last.rows.push(row);
    else out.push({ phase: row.state.phase, rows: [row], start: i });
  });
  return out;
}

/** Rows shown before the reader asks for the rest. */
const COLLAPSED_ROWS = 10;

const GROUP_LABEL: Record<Phase, string> = {
  open: 'landing.board.groupOpen',
  break: 'landing.board.groupBreak',
  closed: 'landing.board.groupClosed',
};

export default function ExchangeBoard({ now }: { now: number }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const rows = rankBoard(now);
  const summary = summarize(rows);
  const maxCap = Math.max(...rows.map((r) => r.exchange.capUsdT));
  const [expanded, setExpanded] = useState(false);
  const shown = expanded ? rows : rows.slice(0, COLLAPSED_ROWS);
  const tableId = useId();
  const order = shown.map((r) => r.exchange.mic).join(',');
  const body = useRowFlip(order);

  return (
    <section className="as-board" aria-labelledby="as-board-title">
      <header className="as-board__head">
        <div>
          <h3 id="as-board-title" className="as-board__title">
            {t('landing.board.title')}
          </h3>
          <p className="as-board__caption">{t('landing.board.caption')}</p>
        </div>
        <p className="as-board__utc" aria-label={t('landing.board.utcLabel')}>
          <span className="as-board__utc-label">UTC</span>
          <time dateTime={new Date(now).toISOString()}>{utcClock(now, locale)}</time>
        </p>
      </header>

      <dl className="as-board__stats">
        <div className="as-board__stat">
          <dt>{t('landing.stats.open')}</dt>
          <dd>
            <span className="as-board__stat-big">{summary.openCount}</span>
            <span className="as-board__stat-of">/ {rows.length}</span>
          </dd>
        </div>
        <div className="as-board__stat">
          <dt>{t('landing.stats.inSession')}</dt>
          <dd>
            <span className="as-board__stat-big">
              {t('landing.board.capValue', { value: sumFigure(summary.openCapUsdT, locale) })}
            </span>
            <span className="as-board__stat-of">
              {t('landing.stats.ofTotal', { value: sumFigure(summary.totalCapUsdT, locale) })}
            </span>
          </dd>
        </div>
        <div className="as-board__stat">
          <dt>{t('landing.stats.next')}</dt>
          <dd>
            {summary.next ? (
              <>
                <span className="as-board__stat-big">{summary.next.exchange.city}</span>
                <span className="as-board__stat-of">{span(t, summary.next.at - now)}</span>
              </>
            ) : (
              <span className="as-board__stat-big">—</span>
            )}
          </dd>
        </div>
      </dl>

      <div className="as-board__scroll">
        <table id={tableId} className="as-board__table">
          <thead>
            <tr>
              <th scope="col" className="as-board__rank">#</th>
              <th scope="col">{t('landing.board.exchange')}</th>
              <th scope="col" className="as-board__local">{t('landing.board.localTime')}</th>
              <th scope="col">{t('landing.board.status')}</th>
              <th scope="col" className="as-board__cap-col">{t('landing.board.cap')}</th>
            </tr>
          </thead>
          <tbody ref={body}>
            {groups(shown).map((group) => (
              <Fragment key={group.phase}>
                <tr className="as-board__group" data-key={`group-${group.phase}`} data-phase={group.phase}>
                  <th scope="rowgroup" colSpan={5}>
                    {t(GROUP_LABEL[group.phase], { n: rows.filter((r) => r.state.phase === group.phase).length })}
                  </th>
                </tr>
                {group.rows.map(({ exchange, state, tz }, i) => (
                  <tr key={exchange.mic} data-key={exchange.mic} data-phase={state.phase} className="as-board__row">
                    <td className="as-board__rank">{group.start + i + 1}</td>
                    <th scope="row" className="as-board__name">
                      <span className="as-board__name-line">
                        <span className="as-board__country">{exchange.country}</span>
                        <span className="as-board__exchange">{exchange.name}</span>
                      </span>
                      <span className="as-board__meta">
                        {exchange.mic} · {exchange.city}
                      </span>
                    </th>
                    <td className="as-board__local as-board__mono">
                      {zonedClockTime(now, locale, tz)}
                    </td>
                    <td>
                      <span className={cn('as-board__pill', `as-board__pill--${state.phase}`)}>
                        <span className="as-board__dot" aria-hidden="true" />
                        {t(PHASE_LABEL[state.phase])}
                      </span>
                      <span className="as-board__until">
                        {state.changesAt === null
                          ? t('landing.board.noSession')
                          : t(PHASE_UNTIL[state.phase], { span: span(t, state.changesAt - now) })}
                      </span>
                    </td>
                    <td className="as-board__cap-col">
                      <span className="as-board__cap as-board__mono">
                        {t('landing.board.capValue', { value: capFigure(exchange.capUsdT, locale) })}
                      </span>
                      <span className="as-board__bar" aria-hidden="true">
                        <span style={{ width: `${Math.max(1.5, (exchange.capUsdT / maxCap) * 100)}%` }} />
                      </span>
                    </td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      {rows.length > COLLAPSED_ROWS && (
        <button
          type="button"
          className="as-board__more"
          aria-expanded={expanded}
          aria-controls={tableId}
          onClick={() => setExpanded((open) => !open)}
        >
          {expanded
            ? t('landing.board.showTop', { n: COLLAPSED_ROWS })
            : t('landing.board.showAll', { n: rows.length })}
          <ChevronDown className="as-board__more-icon" aria-hidden="true" />
        </button>
      )}

      <p className="as-board__footnote">{t('landing.board.footnote')}</p>
    </section>
  );
}
