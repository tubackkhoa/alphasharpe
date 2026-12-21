import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { QRCodeSVG } from 'qrcode.react';
import { Copy } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Select } from '@/components/ui/select';
import { useLocale } from '@/hooks/useLocale';
import { copyWithToast } from '@/lib/clipboard';
import { formatTimestamp } from '@/lib/format';
import {
  accountsKeys,
  createInvitation,
  listInvitations,
  revokeInvitation,
  type CreatedInvitation,
  type Invitation,
  type OrgTeam,
} from './api';

const HOURS = [24, 7 * 24, 30 * 24] as const;
const USES = [1, 5, 25, 100] as const;

interface Props {
  open: boolean;
  onClose: () => void;
  orgName: string;
  teams: readonly OrgTeam[];
}

function Uses({ invitation }: { invitation: Pick<Invitation, 'max_uses' | 'use_count'> }) {
  const { t } = useTranslation();
  return (
    <>
      {invitation.max_uses === 1
        ? t('settings:organization.dialog.singleUse')
        : t('settings:organization.dialog.usedOf', { used: invitation.use_count, max: invitation.max_uses })}
    </>
  );
}

/**
 * An organization manager's invitations: a new one as a QR code to show and
 * a link to copy (the code is shown once; the server keeps only its hash),
 * with when it expires and how many people can use it, and every open one
 * with a way to revoke it.
 */
export default function InviteDialog({ open, onClose, orgName, teams }: Props) {
  const { t } = useTranslation();
  const locale = useLocale();
  const queryClient = useQueryClient();
  const ids = { team: useId(), hours: useId(), uses: useId(), role: useId(), link: useId() };
  const [teamId, setTeamId] = useState('');
  const [hours, setHours] = useState<number>(7 * 24);
  const [maxUses, setMaxUses] = useState<number>(1);
  const [role, setRole] = useState<'member' | 'admin'>('member');
  const [made, setMade] = useState<CreatedInvitation | null>(null);

  const open_ = useQuery({ queryKey: accountsKeys.invitations(), queryFn: listInvitations, enabled: open });
  const create = useMutation({
    mutationFn: () => createInvitation({ team_id: teamId || null, hours, max_uses: maxUses, role }),
    onSuccess: (created) => {
      setMade(created);
      void queryClient.invalidateQueries({ queryKey: accountsKeys.invitations() });
    },
  });
  const revoke = useMutation({
    mutationFn: revokeInvitation,
    onSuccess: (_, id) => {
      if (made?.invitation.id === id) setMade(null);
      void queryClient.invalidateQueries({ queryKey: accountsKeys.invitations() });
    },
  });

  const copy = (link: string) =>
    copyWithToast(link, t('settings:organization.dialog.copied'), t('settings:organization.dialog.copyFailed'));

  const listed = open_.data ?? [];

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent
        className="sm:max-w-lg sm:max-h-[calc(100dvh-4rem)] sm:overflow-y-auto"
        style={{ backgroundColor: 'var(--color-shell-float, var(--color-bg-page))', borderColor: 'var(--color-shell-edge, var(--color-border-muted))' }}
      >
        <DialogHeader>
          <DialogTitle>{t('settings:organization.dialog.title', { org: orgName })}</DialogTitle>
          <DialogDescription>{t('settings:organization.dialog.description')}</DialogDescription>
        </DialogHeader>

        {made ? (
          <div className="flex flex-col items-center gap-3">
            <div className="rounded-lg bg-white p-3" data-testid="invite-qr">
              <QRCodeSVG value={made.link} size={208} level="M" title={t('settings:organization.dialog.qrLabel')} />
            </div>
            <div className="flex w-full gap-2">
              <label htmlFor={ids.link} className="sr-only">{t('settings:organization.dialog.link')}</label>
              <Input id={ids.link} value={made.link} readOnly className="min-w-0 flex-1 font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
              <Button type="button" variant="outline" onClick={() => copy(made.link)}>
                <Copy aria-hidden="true" className="mr-1.5 h-4 w-4" />
                {t('settings:organization.dialog.copy')}
              </Button>
            </div>
            <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
              {t('settings:organization.dialog.expires', { when: formatTimestamp(made.invitation.expires_at, locale) })}
              {' · '}
              <Uses invitation={made.invitation} />
              {made.invitation.team_name ? ` · ${made.invitation.team_name}` : ''}
            </p>
            <Button type="button" variant="ghost" size="sm" onClick={() => setMade(null)}>
              {t('settings:organization.dialog.another')}
            </Button>
          </div>
        ) : (
          <form
            className="grid grid-cols-2 gap-3"
            onSubmit={(e) => { e.preventDefault(); create.mutate(); }}
          >
            <label className="flex flex-col gap-1 text-xs" htmlFor={ids.hours}>
              {t('settings:organization.dialog.expiresIn')}
              <Select id={ids.hours} value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                {HOURS.map((h) => (
                  <option key={h} value={h}>{t('settings:organization.dialog.days', { count: h / 24 })}</option>
                ))}
              </Select>
            </label>
            <label className="flex flex-col gap-1 text-xs" htmlFor={ids.uses}>
              {t('settings:organization.dialog.uses')}
              <Select id={ids.uses} value={maxUses} onChange={(e) => setMaxUses(Number(e.target.value))}>
                {USES.map((n) => (
                  <option key={n} value={n}>{t('settings:organization.dialog.people', { count: n })}</option>
                ))}
              </Select>
            </label>
            <label className="flex flex-col gap-1 text-xs" htmlFor={ids.team}>
              {t('settings:organization.dialog.team')}
              <Select id={ids.team} value={teamId} onChange={(e) => setTeamId(e.target.value)}>
                <option value="">{t('settings:organization.dialog.noTeam')}</option>
                {teams.map((team) => (
                  <option key={team.id} value={team.id}>{team.name}</option>
                ))}
              </Select>
            </label>
            <label className="flex flex-col gap-1 text-xs" htmlFor={ids.role}>
              {t('settings:organization.dialog.role')}
              <Select id={ids.role} value={role} onChange={(e) => setRole(e.target.value === 'admin' ? 'admin' : 'member')}>
                <option value="member">{t('settings:organization.roleMember')}</option>
                <option value="admin">{t('settings:organization.roleManager')}</option>
              </Select>
            </label>
            <div className="col-span-2 flex items-center justify-between gap-3">
              {create.isError ? (
                <span role="alert" className="text-xs" style={{ color: 'var(--color-loss)' }}>
                  {t('settings:organization.dialog.createFailed')}
                </span>
              ) : <span />}
              <Button type="submit" disabled={create.isPending}>{t('settings:organization.dialog.create')}</Button>
            </div>
          </form>
        )}

        <section aria-labelledby={`${ids.link}-open`} className="flex flex-col gap-2">
          <h3 id={`${ids.link}-open`} className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>
            {t('settings:organization.dialog.open')}
          </h3>
          {listed.length === 0 ? (
            <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
              {open_.isPending ? t('settings:organization.loading') : t('settings:organization.dialog.noneOpen')}
            </p>
          ) : (
            <ul className="flex flex-col">
              {listed.map((inv) => (
                <li key={inv.id} className="flex items-center gap-3 py-2" style={{ borderTop: '1px solid var(--color-border-muted)' }}>
                  <span className="min-w-0 flex-1 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                    {inv.team_name ?? t('settings:organization.dialog.noTeam')}
                    {' · '}
                    {inv.role === 'admin' ? t('settings:organization.roleManager') : t('settings:organization.roleMember')}
                    {' · '}
                    <Uses invitation={inv} />
                    {' · '}
                    {t('settings:organization.dialog.expires', { when: formatTimestamp(inv.expires_at, locale) })}
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={revoke.isPending}
                    onClick={() => revoke.mutate(inv.id)}
                    style={{ color: 'var(--color-loss)' }}
                  >
                    {t('settings:organization.dialog.revoke')}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </DialogContent>
    </Dialog>
  );
}
