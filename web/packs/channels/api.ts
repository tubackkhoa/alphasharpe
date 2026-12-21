import { api } from '@/api/client';
import { apiErrorDetail, apiErrorDetailMessage } from '@/api/errors';

/** The pack's routes for the signed-in person (`packs/channels/routes.py`). */
const BASE = '/api/v1/channels/apps';

/** The pack's query keys, under one prefix. */
export const channelKeys = { apps: ['channels', 'apps'] as const };

export interface ChannelLink {
  username: string | null;
  display_name: string | null;
  linked_at: string;
  /** Linked through the person's own bot rather than the deployment's. */
  own_bot: boolean;
}

export interface ChannelApp {
  app: string;
  label: string;
  /** The deployment runs a bot of its own for this app. */
  deployment_bot: boolean;
  /** A person may bring a bot of their own (the server has a public address for its webhook). */
  own_bots: boolean;
  /** The vault secret an own bot's token is kept in. */
  vault_secret: string;
  own_bot: { username: string | null } | null;
  linked: ChannelLink | null;
}

export interface LinkCode {
  /** Opens the app on the bot with the one-time code. */
  url: string;
  bot: string;
  expires_at: string;
}

export async function getChannelApps(): Promise<ChannelApp[]> {
  const { data } = await api.get<{ apps: ChannelApp[] }>(BASE);
  return data.apps;
}

export async function startLink(app: string): Promise<LinkCode> {
  const { data } = await api.post<LinkCode>(`${BASE}/${app}/link`);
  return data;
}

export async function unlink(app: string): Promise<void> {
  await api.delete(`${BASE}/${app}/link`);
}

/** Keep the bot's token in the vault (replacing one there), then connect the bot. */
export async function connectOwnBot(app: ChannelApp, token: string): Promise<void> {
  const secret = { name: app.vault_secret, value: token };
  try {
    await api.post('/api/v1/mcp/vault/secrets', secret);
  } catch (err) {
    if ((err as { response?: { status?: number } })?.response?.status !== 409) throw err;
    await api.put(`/api/v1/mcp/vault/secrets/${app.vault_secret}`, { value: token });
  }
  await api.post(`${BASE}/${app.app}/bot`);
}

export async function removeOwnBot(app: string): Promise<void> {
  await api.delete(`${BASE}/${app}/bot`);
}

/** The server's words for a refusal, a plain string detail included. */
export function refusalMessage(err: unknown): string | null {
  const detail = apiErrorDetail(err);
  return typeof detail === 'string' && detail ? detail : apiErrorDetailMessage(err);
}
