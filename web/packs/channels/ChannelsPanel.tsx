import { useCallback, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { queryKeys } from '@/lib/queryKeys';
import { SettingRow, SettingsGroup } from '@/pages/Settings/components/SettingsLayout';
import {
  connectOwnBot,
  getChannelApps,
  refusalMessage,
  removeOwnBot,
  startLink,
  unlink,
  channelKeys,
  type ChannelApp,
  type LinkCode,
} from './api';

/** How often the panel asks whether a pending link has landed. */
const PENDING_POLL_MS = 3_000;

function useInvalidate() {
  const queryClient = useQueryClient();
  return useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: channelKeys.apps });
    // Automations and the Integrations section read the linked apps there.
    void queryClient.invalidateQueries({ queryKey: queryKeys.automationDelivery.all });
  }, [queryClient]);
}

function AppLink({ app, pending, onPending }: {
  app: ChannelApp;
  pending: LinkCode | null;
  onPending: (code: LinkCode | null) => void;
}) {
  const { t } = useTranslation();
  const invalidate = useInvalidate();
  const link = useMutation({ mutationFn: () => startLink(app.app), onSuccess: onPending });
  const drop = useMutation({
    mutationFn: () => unlink(app.app),
    onSuccess: () => { onPending(null); invalidate(); },
  });
  const error = link.error ?? drop.error;
  const linked = app.linked;

  const description = linked
    ? t('settings:channelsPage.linkedAs', {
        name: linked.username ? `@${linked.username}` : (linked.display_name ?? ''),
      })
    : pending
      ? app.app === 'whatsapp'
        // A WhatsApp link opens a chat with the business number, the code filled in.
        ? t('settings:channelsPage.pendingWhatsapp', { number: `+${pending.bot}` })
        : t('settings:channelsPage.pending', { bot: `@${pending.bot}` })
      : t('settings:channelsPage.notLinked', { app: app.label });

  return (
    <SettingRow
      label={app.label}
      description={(
        <>
          {description}
          {error && <span role="alert" className="block" style={{ color: 'var(--color-loss)' }}>{refusalMessage(error) ?? t('settings:channelsPage.failed')}</span>}
        </>
      )}
    >
      {linked ? (
        <Button variant="outline" size="sm" disabled={drop.isPending} onClick={() => drop.mutate()}>
          {t('settings:channelsPage.unlink')}
        </Button>
      ) : pending ? (
        <a
          href={pending.url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center justify-center rounded-md text-sm font-medium h-9 px-3 bg-(--color-btn-primary-bg) text-(--color-btn-primary-text)"
        >
          {t('settings:channelsPage.open', { app: app.label })}
        </a>
      ) : (
        <Button size="sm" disabled={link.isPending} onClick={() => link.mutate()}>
          {t('settings:channelsPage.link')}
        </Button>
      )}
    </SettingRow>
  );
}

function OwnBot({ app }: { app: ChannelApp }) {
  const { t } = useTranslation();
  const invalidate = useInvalidate();
  const [token, setToken] = useState('');
  const connect = useMutation({
    mutationFn: () => connectOwnBot(app, token.trim()),
    onSuccess: () => { setToken(''); invalidate(); },
  });
  const remove = useMutation({ mutationFn: () => removeOwnBot(app.app), onSuccess: invalidate });
  const error = connect.error ?? remove.error;
  const alert = error && (
    <span role="alert" className="block" style={{ color: 'var(--color-loss)' }}>
      {refusalMessage(error) ?? t('settings:channelsPage.failed')}
    </span>
  );

  if (app.own_bot) {
    return (
      <SettingRow
        label={t('settings:channelsPage.ownBot')}
        description={<>{t('settings:channelsPage.ownBotOn', { bot: `@${app.own_bot.username ?? ''}` })}{alert}</>}
      >
        <Button variant="outline" size="sm" disabled={remove.isPending} onClick={() => remove.mutate()}>
          {t('settings:channelsPage.removeBot')}
        </Button>
      </SettingRow>
    );
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (token.trim()) connect.mutate();
  };
  const fieldId = `channels-${app.app}-token`;
  return (
    <SettingRow
      label={t('settings:channelsPage.ownBot')}
      htmlFor={fieldId}
      wide
      description={<>{t('settings:channelsPage.ownBotHint', { app: app.label, secret: app.vault_secret })}{alert}</>}
    >
      <form className="flex gap-2" onSubmit={submit}>
        <Input
          id={fieldId}
          type="password"
          autoComplete="off"
          placeholder={t('settings:channelsPage.tokenPlaceholder')}
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
        <Button type="submit" size="sm" disabled={!token.trim() || connect.isPending}>
          {t('settings:channelsPage.connectBot')}
        </Button>
      </form>
    </SettingRow>
  );
}

/** Chat apps: link this account to a bot, and bring a bot of one's own. */
export function ChannelsPanel() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [pending, setPending] = useState<Record<string, LinkCode | null>>({});
  const { data: apps, isPending, isError } = useQuery({
    queryKey: channelKeys.apps,
    queryFn: async () => {
      const next = await getChannelApps();
      const before = queryClient.getQueryData<ChannelApp[]>(channelKeys.apps);
      // A link that just landed changes what Automations can deliver to.
      if (before?.some((b) => !b.linked && next.find((a) => a.app === b.app)?.linked)) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.automationDelivery.all });
      }
      return next;
    },
    // While a link is open in the app, ask until it lands.
    refetchInterval: (query) =>
      (query.state.data ?? []).some((app) => !app.linked && pending[app.app]) ? PENDING_POLL_MS : false,
  });

  if (isError) return <SettingsGroup><SettingRow label={t('settings:channelsPage.loadFailed')} /></SettingsGroup>;
  if (isPending) return <SettingsGroup><SettingRow label={t('settings:channelsPage.loading')} /></SettingsGroup>;
  if (!apps.length) return <SettingsGroup><SettingRow label={t('settings:channelsPage.none')} /></SettingsGroup>;

  return (
    <>
      <SettingsGroup title={t('settings:channelsPage.linkTitle')} description={t('settings:channelsPage.linkDesc')}>
        {apps.map((app) => (
          <AppLink
            key={app.app}
            app={app}
            pending={pending[app.app] ?? null}
            onPending={(code) => setPending((p) => ({ ...p, [app.app]: code }))}
          />
        ))}
      </SettingsGroup>
      {apps.some((app) => app.own_bots) && (
        <SettingsGroup title={t('settings:channelsPage.ownTitle')} description={t('settings:channelsPage.ownDesc')}>
          {apps.filter((app) => app.own_bots).map((app) => <OwnBot key={app.app} app={app} />)}
        </SettingsGroup>
      )}
    </>
  );
}
