import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import i18n from '@/i18n';
import { api } from '@/api/client';
import * as clipboard from '@/lib/clipboard';
import { renderWithProviders } from '@/test/utils';
import copy from '../locales/+settings/en-US.json';
import { OrganizationPanel } from '../OrganizationPanel';
import { redeemWithRetry } from '../redeem';

/**
 * Settings → Organization against the accounts pack's routes: an invitation
 * link lands here once signed in and is redeemed once, saying which
 * organization the person joined or why it added no one; a manager invites
 * with a QR code and a link, and revokes.
 */

const CODE = 'Ab3dEf6hIj9k';
const LINK = `https://app.example.test/?invite=${CODE}`;
const ok = (data: unknown) => ({ data, status: 200, statusText: '', headers: {} });

function refusal(status: number, detail: unknown) {
  return Object.assign(new Error('refused'), { response: { status, data: { detail } } });
}

const nobody = { org: null, role: null, teams: [], can_invite: false };
const joined = { org: { id: 'o1', name: 'Acme' }, role: 'member', teams: [{ id: 't1', name: 'Semis' }], can_invite: false };
const manager = { org: { id: 'o1', name: 'Acme' }, role: 'admin', teams: [{ id: 't1', name: 'Semis' }], can_invite: true };
const invitation = {
  id: 'inv-1',
  team_id: null,
  team_name: null,
  role: 'member',
  created_at: '2026-12-21T00:00:00Z',
  expires_at: '2026-12-28T00:00:00Z',
  max_uses: 1,
  use_count: 0,
};

function serve(organization: unknown, invitations: unknown[] = []) {
  return vi.spyOn(api, 'get').mockImplementation(async (url: string) =>
    ok(url.endsWith('/invitations') ? { invitations } : organization),
  );
}

beforeAll(() => {
  i18n.addResourceBundle('en-US', 'settings', copy, true, true);
});

afterEach(() => vi.restoreAllMocks());

describe('an invitation link landing in Settings → Organization', () => {
  it('redeems the code once and says which organization and team the person joined', async () => {
    serve(nobody);
    const post = vi.spyOn(api, 'post').mockResolvedValue(
      ok({ org: { id: 'o1', name: 'Acme' }, team: { id: 't1', name: 'Semis' }, role: 'member', joined: true }),
    );
    renderWithProviders(<OrganizationPanel />, { route: `/settings?tab=organization&invite=${CODE}` });
    expect(await screen.findByText('You joined Acme and its team Semis.')).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith('/api/v1/accounts/invitations/redeem', { code: CODE });
  });

  it.each([
    ['accounts.invitation_expired', 410, 'This invitation has expired. Ask for a new one.'],
    ['accounts.invitation_revoked', 410, 'This invitation was revoked. Ask for a new one.'],
    ['accounts.invitation_used_up', 410, 'This invitation has already been used. Ask for a new one.'],
    ['accounts.invitation_not_found', 404, 'This invitation link is not valid. Ask for a new one.'],
  ])('says why %s added no one', async (code, status, words) => {
    serve(nobody);
    vi.spyOn(api, 'post').mockRejectedValue(refusal(status, { code, message: 'English' }));
    renderWithProviders(<OrganizationPanel />, { route: `/settings?tab=organization&invite=${CODE}` });
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
  });

  it('names the other organization someone is already in', async () => {
    serve(joined);
    vi.spyOn(api, 'post').mockRejectedValue(
      refusal(409, { code: 'accounts.invitation_other_org', message: 'English', org_name: 'Globex' }),
    );
    renderWithProviders(<OrganizationPanel />, { route: `/settings?tab=organization&invite=${CODE}` });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "You're already in another organization (Globex). Leave it before you join another.",
    );
  });

  it('asks again while a new account is still being set up', async () => {
    const post = vi
      .spyOn(api, 'post')
      .mockRejectedValueOnce(refusal(409, { code: 'accounts.invitation_not_ready', message: 'wait' }))
      .mockResolvedValueOnce(ok({ org: { id: 'o1', name: 'Acme' }, team: null, role: 'member', joined: true }));
    const outcome = await redeemWithRetry(CODE, 3, 0);
    expect(outcome).toMatchObject({ kind: 'joined', redeemed: { org: { name: 'Acme' } } });
    expect(post).toHaveBeenCalledTimes(2);
  });

  it('shows a person with no organization how to join one, redeeming nothing', async () => {
    serve(nobody);
    const post = vi.spyOn(api, 'post');
    renderWithProviders(<OrganizationPanel />, { route: '/settings?tab=organization' });
    expect(await screen.findByText(/You're not in an organization/)).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Invite people' })).not.toBeInTheDocument();
  });
});

describe('the Invite dialog', () => {
  it('draws a QR code of the link, copies the link and revokes', async () => {
    serve(manager, [invitation]);
    const post = vi.spyOn(api, 'post').mockResolvedValue(
      ok({ invitation: { ...invitation, id: 'inv-2', team_id: 't1', team_name: 'Semis', max_uses: 5 }, code: CODE, link: LINK }),
    );
    const del = vi.spyOn(api, 'delete').mockResolvedValue(ok({ id: 'inv-1', revoked: true }));
    const copied = vi.spyOn(clipboard, 'copyWithToast').mockImplementation(() => {});
    renderWithProviders(<OrganizationPanel />, { route: '/settings?tab=organization' });

    await userEvent.click(await screen.findByRole('button', { name: 'Invite people' }));
    expect(await screen.findByRole('dialog', { name: 'Invite people to Acme' })).toBeInTheDocument();
    expect(await screen.findByText(/Single use · Expires/)).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Can be used by'), '5');
    await userEvent.selectOptions(screen.getByLabelText('Also join team'), 't1');
    await userEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    expect(post).toHaveBeenCalledWith('/api/v1/accounts/invitations', {
      team_id: 't1',
      hours: 168,
      max_uses: 5,
      role: 'member',
    });

    const qr = await screen.findByTestId('invite-qr');
    expect(qr.querySelector('svg')).not.toBeNull();
    expect(qr.querySelector('title')).toHaveTextContent('QR code of the invitation link');
    expect(screen.getByLabelText('Invitation link')).toHaveValue(LINK);
    expect(screen.getByText(/0 of 5 used/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Copy' }));
    expect(copied).toHaveBeenCalledWith(LINK, 'Link copied', "Couldn't copy the link");

    await userEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(del).toHaveBeenCalledWith('/api/v1/accounts/invitations/inv-1'));
  });
});
