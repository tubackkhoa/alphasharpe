import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { QrCode } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { queryKeys } from '@/lib/queryKeys';
import { SettingRow, SettingsCardBody, SettingsGroup } from '@/pages/Settings/components/SettingsLayout';
import { INVITE_PARAM, accountsKeys, getMyOrganization, type RefusalReason } from './api';
import { redeemWithRetry, type Outcome } from './redeem';

// The QR code's library comes with the dialog, so Settings never loads it unopened.
const InviteDialog = lazy(() => import('./InviteDialog'));

const REFUSAL_KEYS: Record<RefusalReason, string> = {
  not_found: 'settings:organization.refused.notFound',
  revoked: 'settings:organization.refused.revoked',
  expired: 'settings:organization.refused.expired',
  used_up: 'settings:organization.refused.usedUp',
  other_org: 'settings:organization.refused.otherOrg',
  not_ready: 'settings:organization.refused.notReady',
  unknown: 'settings:organization.refused.unknown',
};

function OutcomeNotice({ outcome }: { outcome: Outcome }) {
  const { t } = useTranslation();
  if (outcome.kind === 'joined') {
    const { redeemed } = outcome;
    const text = !redeemed.joined
      ? t('settings:organization.alreadyIn', { org: redeemed.org.name })
      : redeemed.team
        ? t('settings:organization.joinedTeam', { org: redeemed.org.name, team: redeemed.team.name })
        : t('settings:organization.joined', { org: redeemed.org.name });
    return (
      <div role="status" className="shell-box px-4 py-3 text-sm" style={{ color: 'var(--color-text-primary)' }}>
        {text}
      </div>
    );
  }
  return (
    <div role="alert" className="shell-box px-4 py-3 text-sm" style={{ color: 'var(--color-loss)' }}>
      {t(REFUSAL_KEYS[outcome.reason], { org: outcome.orgName ?? '' })}
    </div>
  );
}

/**
 * The person's organization, where an invitation link lands once they have
 * signed in (`?invite=<code>`, kept through sign-in by the shell's entry
 * params): it is redeemed once and the page says which organization they
 * joined, or why the invitation added no one. A manager invites people here
 * with a QR code and a link.
 */
export function OrganizationPanel() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const code = params.get(INVITE_PARAM);
  const taken = useRef<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [inviting, setInviting] = useState(false);
  const mine = useQuery({ queryKey: accountsKeys.organization(), queryFn: getMyOrganization, staleTime: 30_000 });

  useEffect(() => {
    if (!code || taken.current === code) return;
    taken.current = code;
    void redeemWithRetry(code).then((result) => {
      setOutcome(result);
      // Off the address once answered, so a reload or Back never asks again.
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete(INVITE_PARAM);
          return next;
        },
        { replace: true },
      );
      if (result.kind === 'joined') {
        void queryClient.invalidateQueries({ queryKey: accountsKeys.all });
        void queryClient.invalidateQueries({ queryKey: queryKeys.user.all });
      }
    });
  }, [code, setParams, queryClient]);

  const view = mine.data;

  return (
    <div className="flex flex-col gap-4">
      {code && !outcome && (
        <div role="status" className="shell-box px-4 py-3 text-sm" style={{ color: 'var(--color-text-secondary)' }}>
          {t('settings:organization.joining')}
        </div>
      )}
      {outcome && <OutcomeNotice outcome={outcome} />}
      <SettingsGroup>
        {view?.org ? (
          <>
            <SettingRow
              label={view.org.name}
              description={view.role === 'admin' ? t('settings:organization.roleManager') : t('settings:organization.roleMember')}
            >
              {view.can_invite && (
                <Button variant="outline" onClick={() => setInviting(true)}>
                  <QrCode aria-hidden="true" className="mr-1.5 h-4 w-4" />
                  {t('settings:organization.invite')}
                </Button>
              )}
            </SettingRow>
            {view.role !== 'admin' && view.teams.length > 0 && (
              <SettingRow
                label={t('settings:organization.teams')}
                description={view.teams.map((team) => team.name).join(', ')}
              />
            )}
          </>
        ) : (
          <SettingsCardBody>
            <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
              {mine.isPending ? t('settings:organization.loading') : t('settings:organization.none')}
            </p>
          </SettingsCardBody>
        )}
      </SettingsGroup>
      {inviting && view?.can_invite && (
        <Suspense fallback={null}>
          <InviteDialog open onClose={() => setInviting(false)} orgName={view.org?.name ?? ''} teams={view.teams} />
        </Suspense>
      )}
    </div>
  );
}
