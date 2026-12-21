import { useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useQueryClient } from '@tanstack/react-query';
import { MessageSquare, Pause, Pencil, Play, Plus, Trash2, Zap } from 'lucide-react';
import { formatApiErrorDetail } from '@/api/errors';
import TimezonePicker from '@/components/TimezonePicker';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Loader } from '@/components/ui/loader';
import { Select } from '@/components/ui/select';
import { toast } from '@/components/ui/use-toast';
import { resolveChatWorkspace } from '@/hooks/useHomeWorkspace';
import { useHomeTimezone } from '@/hooks/useHomeTimezone';
import { useLocale } from '@/hooks/useLocale';
import { useNow } from '@/hooks/useNow';
import { createDateFormatter, formatTimezoneName, relativeTime } from '@/lib/format';
import DeliveryPicker from '@/pages/Automations/components/DeliveryPicker';
import '@/pages/Automations/components/AutomationInlineForm.css';
import { useAutomationPlace } from '@/pages/Automations/hooks/useAutomationPlace';
import { useDeliveryOptions } from '@/pages/Automations/hooks/useDeliveryOptions';
import { useOpenThread } from '@/pages/Automations/hooks/useOpenThread';
import { useWorkspaceOptions, workspaceNameOf } from '@/pages/Automations/hooks/useWorkspaceOptions';
import { cronToHuman } from '@/pages/Automations/utils/cron';
import { deliveryNames } from '@/pages/Automations/utils/delivery';
import { formatTimeOfDay } from '@/pages/Automations/utils/time';
import type { Automation } from '@/types/automation';
import { EVENT_CATEGORIES, type EventCategory, type OfficialRoster } from '../api';
import { useDeleteMonitor, useMonitors, usePauseMonitor, useRunMonitor, useSaveMonitor } from '../hooks';
import {
  CADENCES,
  HOME,
  MONITOR_KINDS,
  TIMED,
  cronOf,
  draftOf,
  newDraft,
  payloadOf,
  scheduleProblem,
  type Cadence,
  type MonitorDraft,
  type MonitorKind,
} from '../monitors';

const MUTED = { borderColor: 'var(--color-border-muted)' } as const;
const WEEKDAYS = [1, 2, 3, 4, 5, 6, 0] as const;
const longWeekday = createDateFormatter({ weekday: 'long' });
/** 2026-01-04 is a Sunday, so day n of the week is the 4th plus n. */
const weekdayName = (day: number, locale: string) => longWeekday(new Date(2026, 0, 4 + day), locale);

function Chip({ label, pressed, onToggle }: { label: string; pressed: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onToggle}
      className="tap-target rounded-full border px-3 py-1 text-sm transition-colors"
      style={{
        borderColor: pressed ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
        color: pressed ? 'var(--color-text-primary)' : 'var(--color-text-tertiary)',
        backgroundColor: pressed ? 'var(--color-bg-card)' : 'transparent',
      }}
    >
      {label}
    </button>
  );
}

function Label({ htmlFor, id, children }: { htmlFor?: string; id?: string; children: React.ReactNode }) {
  return (
    <label htmlFor={htmlFor} id={id} className="mb-1.5 block text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>
      {children}
    </label>
  );
}

function Hint({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-1.5 text-xs leading-5" style={{ color: 'var(--color-text-tertiary)' }}>
      {children}
    </p>
  );
}

const toggle = <T,>(list: readonly T[], value: T): T[] =>
  list.includes(value) ? list.filter((v) => v !== value) : [...list, value];

/** A monitor's schedule in words, with its zone. */
function scheduleText(draft: MonitorDraft, t: TFunction, locale: string): string {
  const [h, m] = draft.time.split(':').map(Number);
  const time = Number.isFinite(h) && Number.isFinite(m) ? formatTimeOfDay(h, m, locale) : draft.time;
  const when =
    draft.cadence === 'custom'
      ? cronToHuman(cronOf(draft), t, locale)
      : t(`desk:monitors.schedule.${draft.cadence}`, { time, day: weekdayName(draft.weekday, locale) });
  return `${when} · ${formatTimezoneName(draft.timezone, locale)}`;
}

/** What a monitor is called: its kind, and what it keeps to. */
function monitorName(draft: MonitorDraft, t: TFunction, roster: OfficialRoster | undefined): string {
  const kind = t(`desk:monitors.kinds.${draft.kind}.name`);
  const scope =
    draft.kind === 'officials'
      ? [
          ...draft.banks.map((k) => roster?.banks.find((b) => b.key === k)?.short ?? k),
          ...draft.officials.map((k) => roster?.officials.find((o) => o.key === k)?.name ?? k),
        ]
      : draft.events.map((e) => t(`desk:calendar.category.${e}`));
  if (!scope.length) return kind;
  return `${kind} · ${scope.slice(0, 4).join(', ')}${scope.length > 4 ? '…' : ''}`;
}

function MonitorForm({
  automation,
  initial,
  roster,
  onDone,
}: {
  automation: Automation | null;
  initial: MonitorDraft;
  roster: OfficialRoster | undefined;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const locale = useLocale();
  const queryClient = useQueryClient();
  const homeZone = useHomeTimezone();
  const save = useSaveMonitor();
  const workspaces = useWorkspaceOptions();
  const { homeId } = useAutomationPlace();
  const [draft, setDraft] = useState<MonitorDraft>(initial);
  const [placing, setPlacing] = useState(false);
  const set = (patch: Partial<MonitorDraft>) => setDraft((d) => ({ ...d, ...patch }));

  const delivery = useDeliveryOptions({ workspaceId: draft.workspaceId || homeId });
  const picker = delivery.options?.enabled ? delivery.options : null;
  const attempts = automation?.last_execution?.delivery_result;
  const names = useMemo(() => deliveryNames(picker, attempts ?? []), [picker, attempts]);

  const problem = scheduleProblem(draft);
  const followedBanks = roster?.banks.filter((b) => b.followed) ?? [];
  const followedOfficials = roster?.officials.filter((o) => o.followed && !followedBanks.some((b) => b.key === o.bank)) ?? [];
  const followsNobody = !!roster && followedBanks.length === 0 && followedOfficials.length === 0;
  const nameOf = (key: string) =>
    roster?.banks.find((b) => b.key === key)?.name ?? roster?.officials.find((o) => o.key === key)?.name ?? key;

  const submit = async () => {
    if (problem) return;
    let workspaceId = draft.workspaceId;
    if (workspaceId === HOME) {
      setPlacing(true);
      try {
        workspaceId = await resolveChatWorkspace(queryClient, 'all');
      } catch {
        toast({ variant: 'destructive', title: t('desk:errors.chatUnavailable') });
        return;
      } finally {
        setPlacing(false);
      }
    }
    const payload = payloadOf(draft, { name: monitorName(draft, t, roster), workspaceId, nameOf });
    // An edit keeps whatever else the automation's metadata holds.
    if (automation) payload.metadata = { ...(automation.metadata ?? {}), ...payload.metadata };
    save.mutate(
      { id: automation?.automation_id, payload },
      {
        onSuccess: () => {
          toast({ title: automation ? t('desk:monitors.saved') : t('desk:monitors.created') });
          onDone();
        },
      },
    );
  };

  const kindLabel = `${base}-kind`;
  const watchLabel = `${base}-watch`;
  const deliveryLabel = `${base}-delivery`;

  return (
    <form
      aria-label={automation ? t('desk:monitors.edit') : t('desk:monitors.new')}
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      className="flex flex-col gap-5 rounded-xl border px-5 py-5 sm:px-6"
      style={{ ...MUTED, backgroundColor: 'var(--color-bg-card)' }}
    >
      <div>
        <Label id={kindLabel}>{t('desk:monitors.kind')}</Label>
        <div role="radiogroup" aria-labelledby={kindLabel} className="grid gap-2 sm:grid-cols-2">
          {MONITOR_KINDS.map((kind: MonitorKind) => {
            const selected = draft.kind === kind;
            return (
              <button
                key={kind}
                type="button"
                role="radio"
                aria-checked={selected}
                // A new monitor takes the kind's usual time; an edit keeps its schedule.
                onClick={() =>
                  setDraft((d) => (automation ? { ...d, kind } : { ...newDraft(kind, d.timezone), workspaceId: d.workspaceId, delivery: d.delivery }))
                }
                className="rounded-lg border px-4 py-3 text-left transition-colors hover:bg-(--color-bg-hover)"
                style={{
                  borderColor: selected ? 'var(--color-accent-primary)' : 'var(--color-border-muted)',
                  background: selected ? 'var(--color-bg-hover)' : undefined,
                }}
              >
                <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                  {t(`desk:monitors.kinds.${kind}.name`)}
                </div>
                <div className="mt-0.5 text-xs leading-5" style={{ color: 'var(--color-text-tertiary)' }}>
                  {t(`desk:monitors.kinds.${kind}.body`)}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      <div>
        <Label id={watchLabel}>{t('desk:monitors.watch')}</Label>
        {draft.kind === 'officials' ? (
          <>
            <div role="group" aria-labelledby={watchLabel} className="flex flex-wrap gap-2">
              {(roster?.banks ?? []).map((b) => (
                <Chip key={b.key} label={b.short} pressed={draft.banks.includes(b.key)} onToggle={() => set({ banks: toggle(draft.banks, b.key) })} />
              ))}
              {followedOfficials.map((o) => (
                <Chip
                  key={o.key}
                  label={o.name}
                  pressed={draft.officials.includes(o.key)}
                  onToggle={() => set({ officials: toggle(draft.officials, o.key) })}
                />
              ))}
            </div>
            <Hint>{followsNobody ? t('desk:monitors.followFirst') : t('desk:monitors.watchAllFollowed')}</Hint>
          </>
        ) : (
          <>
            <div role="group" aria-labelledby={watchLabel} className="flex flex-wrap gap-2">
              {EVENT_CATEGORIES.map((c: EventCategory) => (
                <Chip
                  key={c}
                  label={t(`desk:calendar.category.${c}`)}
                  pressed={draft.events.includes(c)}
                  onToggle={() => set({ events: toggle(draft.events, c) })}
                />
              ))}
            </div>
            <Hint>{t('desk:monitors.watchAllEvents')}</Hint>
          </>
        )}
      </div>

      <div className="grid gap-5 sm:grid-cols-3">
        <div>
          <Label htmlFor={`${base}-cadence`}>{t('desk:monitors.cadence')}</Label>
          <Select
            id={`${base}-cadence`}
            value={draft.cadence}
            onChange={(e) => {
              const cadence = e.target.value as Cadence;
              // Custom opens on the schedule it replaces, to edit from.
              set(cadence === 'custom' && !draft.cron ? { cadence, cron: cronOf(draft) } : { cadence });
            }}
            style={{ height: 40 }}
          >
            {CADENCES.map((c) => (
              <option key={c} value={c}>
                {t(`desk:monitors.cadences.${c}`)}
              </option>
            ))}
          </Select>
        </div>
        {draft.cadence === 'weekly' ? (
          <div>
            <Label htmlFor={`${base}-day`}>{t('desk:monitors.day')}</Label>
            <Select id={`${base}-day`} value={String(draft.weekday)} onChange={(e) => set({ weekday: Number(e.target.value) })} style={{ height: 40 }}>
              {WEEKDAYS.map((d) => (
                <option key={d} value={d}>
                  {weekdayName(d, locale)}
                </option>
              ))}
            </Select>
          </div>
        ) : null}
        {TIMED.has(draft.cadence) ? (
          <div>
            <Label htmlFor={`${base}-time`}>{t('desk:monitors.time')}</Label>
            <Input id={`${base}-time`} type="time" required value={draft.time} onChange={(e) => set({ time: e.target.value })} className="h-10 font-mono" />
          </div>
        ) : null}
        {draft.cadence === 'custom' ? (
          <div className="sm:col-span-2">
            <Label htmlFor={`${base}-cron`}>{t('desk:monitors.cron')}</Label>
            <Input
              id={`${base}-cron`}
              value={draft.cron}
              onChange={(e) => set({ cron: e.target.value })}
              placeholder="0 9 * * 1-5"
              aria-invalid={problem ? true : undefined}
              aria-describedby={`${base}-cron-note`}
              className="h-10 font-mono"
            />
          </div>
        ) : null}
      </div>
      <p
        id={`${base}-cron-note`}
        role={problem ? 'alert' : undefined}
        className="-mt-2 text-xs"
        style={{ color: problem ? 'var(--color-loss)' : 'var(--color-text-tertiary)' }}
      >
        {problem ? t(`desk:monitors.problems.${problem}`) : scheduleText(draft, t, locale)}
      </p>

      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <Label id={`${base}-zone`}>{t('desk:monitors.zone')}</Label>
          <TimezonePicker
            aria-label={t('desk:monitors.zone')}
            value={draft.timezone}
            onChange={(timezone) => set({ timezone })}
            home={{ zone: homeZone, label: t('timezone.yours') }}
          />
        </div>
        <div>
          <Label htmlFor={`${base}-workspace`}>{t('desk:monitors.workspace')}</Label>
          <Select
            id={`${base}-workspace`}
            value={draft.workspaceId}
            onChange={(e) => set({ workspaceId: e.target.value, delivery: [] })}
            style={{ height: 40 }}
          >
            <option value={HOME}>{t('desk:monitors.home')}</option>
            {workspaces.map((ws) => (
              <option key={ws.workspace_id} value={ws.workspace_id}>
                {ws.name}
              </option>
            ))}
            {/* A workspace the list no longer has, kept as it is until changed. */}
            {draft.workspaceId && !workspaceNameOf(workspaces, draft.workspaceId) ? (
              <option value={draft.workspaceId}>{t('desk:monitors.otherWorkspace')}</option>
            ) : null}
          </Select>
        </div>
      </div>

      <div>
        <Label id={deliveryLabel}>{t('desk:monitors.delivery')}</Label>
        {picker ? (
          <DeliveryPicker
            methods={draft.delivery}
            onChange={(methods) => set({ delivery: methods })}
            options={picker}
            stale={delivery.isPlaceholderData}
            workspaceId={delivery.workspaceId}
            names={names}
            problems={[]}
            labelledBy={deliveryLabel}
          />
        ) : null}
        <Hint>{t('desk:monitors.deliveryNote')}</Hint>
      </div>

      {save.error ? (
        <p role="alert" className="text-xs" style={{ color: 'var(--color-loss)' }}>
          {formatApiErrorDetail(save.error, t)}
        </p>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onDone}>
          {t('desk:monitors.cancel')}
        </Button>
        <Button type="submit" disabled={!!problem || save.isPending || placing}>
          {save.isPending || placing ? t('desk:monitors.saving') : automation ? t('desk:monitors.save') : t('desk:monitors.create')}
        </Button>
      </div>
    </form>
  );
}

function lastResult(automation: Automation, t: TFunction, locale: string, now: number): { text: string; failed: boolean } {
  const run = automation.last_execution;
  if (!run) return { text: t('desk:monitors.result.none'), failed: false };
  const when = relativeTime(run.completed_at ?? run.started_at ?? run.scheduled_at, locale, now);
  switch (run.status) {
    case 'completed':
      return { text: t('desk:monitors.result.completed', { when }), failed: false };
    case 'failed':
    case 'timeout':
      return { text: t('desk:monitors.result.failed', { when }), failed: true };
    case 'skipped':
      return { text: t('desk:monitors.result.skipped', { when }), failed: false };
    default:
      return { text: t('desk:monitors.result.running'), failed: false };
  }
}

function MonitorRow({ automation, onEdit }: { automation: Automation; onEdit: () => void }) {
  const { t } = useTranslation();
  const locale = useLocale();
  const now = useNow();
  const { homeId } = useAutomationPlace();
  const pause = usePauseMonitor();
  const run = useRunMonitor();
  const remove = useDeleteMonitor();
  const openThread = useOpenThread();
  const [confirming, setConfirming] = useState(false);
  const draft = draftOf(automation, homeId);
  const paused = automation.status === 'paused';
  const result = lastResult(automation, t, locale, now);
  const thread = automation.conversation_thread_id ?? automation.last_execution?.conversation_thread_id ?? null;
  const excerpt = automation.last_execution?.status === 'completed' ? automation.last_execution.excerpt : automation.last_execution?.error_message;
  const onError = (error: unknown) => toast({ variant: 'destructive', title: formatApiErrorDetail(error, t) });
  const state = t(`desk:monitors.state.${automation.status}`, { defaultValue: automation.status });
  const icon = 'h-4 w-4';

  return (
    <li className="flex flex-col gap-1.5 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-56">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
              {automation.name}
            </span>
            <span
              className="shrink-0 rounded-md border px-1.5 py-0.5 text-xs"
              style={{ ...MUTED, color: automation.status === 'active' ? 'var(--color-text-secondary)' : 'var(--color-text-tertiary)' }}
            >
              {state}
            </span>
          </div>
          <div className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
            {draft ? scheduleText(draft, t, locale) : automation.cron_expression}
            {!paused && automation.status === 'active' && automation.next_run_at
              ? ` · ${t('desk:monitors.next', { when: relativeTime(automation.next_run_at, locale, now) })}`
              : ''}
          </div>
        </div>
        <div className="flex items-center gap-1">
          {thread ? (
            <Button variant="ghost" size="sm" aria-label={t('desk:monitors.openThread')} title={t('desk:monitors.openThread')} onClick={() => openThread(thread)}>
              <MessageSquare aria-hidden="true" className={icon} />
            </Button>
          ) : null}
          <Button
            variant="ghost"
            size="sm"
            aria-label={t('desk:monitors.runNow')}
            title={t('desk:monitors.runNow')}
            disabled={run.isPending}
            onClick={() => run.mutate(automation.automation_id, { onSuccess: () => toast({ title: t('desk:monitors.started') }), onError })}
          >
            <Zap aria-hidden="true" className={icon} />
          </Button>
          <Button
            variant="ghost"
            size="sm"
            aria-label={paused ? t('desk:monitors.resume') : t('desk:monitors.pause')}
            title={paused ? t('desk:monitors.resume') : t('desk:monitors.pause')}
            disabled={pause.isPending}
            onClick={() => pause.mutate({ id: automation.automation_id, paused: !paused }, { onError })}
          >
            {paused ? <Play aria-hidden="true" className={icon} /> : <Pause aria-hidden="true" className={icon} />}
          </Button>
          <Button variant="ghost" size="sm" aria-label={t('desk:monitors.editOne')} title={t('desk:monitors.editOne')} disabled={!draft} onClick={onEdit}>
            <Pencil aria-hidden="true" className={icon} />
          </Button>
          {confirming ? (
            <>
              <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
                {t('desk:monitors.cancel')}
              </Button>
              <Button variant="destructive" size="sm" disabled={remove.isPending} onClick={() => remove.mutate(automation.automation_id, { onError })}>
                {t('desk:monitors.delete')}
              </Button>
            </>
          ) : (
            <Button variant="ghost" size="sm" aria-label={t('desk:monitors.delete')} title={t('desk:monitors.delete')} onClick={() => setConfirming(true)}>
              <Trash2 aria-hidden="true" className={icon} />
            </Button>
          )}
        </div>
      </div>
      <p className="text-xs leading-5" style={{ color: result.failed ? 'var(--color-loss)' : 'var(--color-text-tertiary)' }}>
        {result.text}
        {excerpt ? (
          <span className="line-clamp-2" style={{ color: 'var(--color-text-secondary)' }}>
            {excerpt}
          </span>
        ) : null}
      </p>
    </li>
  );
}

/**
 * Monitors: scheduled checks of the followed officials or digests of the
 * calendar, each an automation tagged `desk_monitor`. They run in Home unless
 * another of the user's own workspaces is picked.
 */
export function MonitorsSection({ roster }: { roster: OfficialRoster | undefined }) {
  const { t } = useTranslation();
  const homeZone = useHomeTimezone();
  const { homeId } = useAutomationPlace();
  const monitors = useMonitors();
  const [editing, setEditing] = useState<{ automation: Automation | null; draft: MonitorDraft } | null>(null);

  return (
    <section aria-labelledby="desk-monitors" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="desk-monitors" className="title-font text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          {t('desk:monitors.title')}
        </h2>
        {editing ? null : (
          <button
            type="button"
            onClick={() => setEditing({ automation: null, draft: newDraft('officials', homeZone) })}
            className="tap-target inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-sm transition-colors hover:bg-(--color-bg-hover)"
            style={{ ...MUTED, color: 'var(--color-text-primary)' }}
          >
            <Plus aria-hidden="true" className="h-4 w-4" style={{ color: 'var(--color-text-tertiary)' }} />
            {t('desk:monitors.new')}
          </button>
        )}
      </div>
      <p className="text-sm leading-6" style={{ color: 'var(--color-text-tertiary)' }}>
        {t('desk:monitors.lead')}
      </p>
      {editing ? (
        <MonitorForm
          key={editing.automation?.automation_id ?? 'new'}
          automation={editing.automation}
          initial={editing.draft}
          roster={roster}
          onDone={() => setEditing(null)}
        />
      ) : null}
      {monitors.isPending ? (
        <div role="status" className="flex items-center gap-2 text-sm">
          <Loader size={14} label={t('desk:monitors.loading')} />
        </div>
      ) : monitors.isError ? (
        <p role="alert" className="text-sm" style={{ color: 'var(--color-loss)' }}>
          {formatApiErrorDetail(monitors.error, t)}
        </p>
      ) : monitors.data.length === 0 ? (
        editing ? null : (
          <p className="dot-grid rounded-xl border px-6 py-8 text-center text-sm" style={{ ...MUTED, color: 'var(--color-text-tertiary)' }}>
            {t('desk:monitors.empty')}
          </p>
        )
      ) : (
        <ul className="divide-y rounded-xl border px-5 sm:px-6" style={{ ...MUTED, backgroundColor: 'var(--color-bg-card)' }}>
          {monitors.data.map((a) => (
            <MonitorRow
              key={a.automation_id}
              automation={a}
              onEdit={() => {
                const draft = draftOf(a, homeId);
                if (draft) setEditing({ automation: a, draft });
              }}
            />
          ))}
        </ul>
      )}
    </section>
  );
}
