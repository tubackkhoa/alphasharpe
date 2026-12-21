import { api } from '@/api/client';

/** The pack's routes for the signed-in person (`packs/accounts/invitation_routes.py`). */
const BASE = '/api/v1/accounts';

/** The query parameter of an invitation link (`{PUBLIC_APP_URL}/?invite=<code>`). */
export const INVITE_PARAM = 'invite';

/** The accounts pack's query keys, under one prefix. */
export const accountsKeys = {
  all: ['accounts'] as const,
  organization: () => [...accountsKeys.all, 'organization'] as const,
  invitations: () => [...accountsKeys.all, 'invitations'] as const,
};

export interface OrgTeam {
  id: string;
  name: string;
}

export interface MyOrganization {
  org: { id: string; name: string } | null;
  role: 'admin' | 'member' | null;
  /** Every team of the organization for a manager, else the person's own. */
  teams: OrgTeam[];
  can_invite: boolean;
}

export interface Invitation {
  id: string;
  team_id: string | null;
  team_name: string | null;
  role: 'admin' | 'member';
  created_at: string;
  expires_at: string;
  max_uses: number;
  use_count: number;
}

export interface NewInvitation {
  team_id?: string | null;
  role?: 'admin' | 'member';
  hours?: number;
  max_uses?: number;
}

export interface CreatedInvitation {
  invitation: Invitation;
  /** Shown once: the server keeps only its hash. */
  code: string;
  link: string;
}

export interface Redeemed {
  org: { id: string; name: string };
  team: OrgTeam | null;
  role: 'admin' | 'member';
  /** False for someone already in the organization. */
  joined: boolean;
}

export async function getMyOrganization(): Promise<MyOrganization> {
  const { data } = await api.get<MyOrganization>(`${BASE}/organization`);
  return data;
}

export async function listInvitations(): Promise<Invitation[]> {
  const { data } = await api.get<{ invitations: Invitation[] }>(`${BASE}/invitations`);
  return data.invitations;
}

export async function createInvitation(body: NewInvitation): Promise<CreatedInvitation> {
  const { data } = await api.post<CreatedInvitation>(`${BASE}/invitations`, body);
  return data;
}

export async function revokeInvitation(id: string): Promise<void> {
  await api.delete(`${BASE}/invitations/${encodeURIComponent(id)}`);
}

export async function redeemInvitation(code: string): Promise<Redeemed> {
  const { data } = await api.post<Redeemed>(`${BASE}/invitations/redeem`, { code });
  return data;
}

/** Why an invitation added no one, from the refusal's code (`accounts.invitation_<reason>`). */
export type RefusalReason = 'not_found' | 'revoked' | 'expired' | 'used_up' | 'other_org' | 'not_ready' | 'unknown';

const REASONS = new Set<RefusalReason>(['not_found', 'revoked', 'expired', 'used_up', 'other_org', 'not_ready']);

export function refusalReason(err: unknown): RefusalReason {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  const code = detail && typeof detail === 'object' ? (detail as { code?: unknown }).code : undefined;
  if (typeof code === 'string' && code.startsWith('accounts.invitation_')) {
    const reason = code.slice('accounts.invitation_'.length) as RefusalReason;
    if (REASONS.has(reason)) return reason;
  }
  return 'unknown';
}

/** The other organization a refusal of `other_org` names. */
export function refusalOrgName(err: unknown): string | null {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  const name = detail && typeof detail === 'object' ? (detail as { org_name?: unknown }).org_name : undefined;
  return typeof name === 'string' ? name : null;
}
