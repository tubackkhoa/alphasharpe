import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import i18n from '@/i18n';
import { api } from '@/api/client';
import { renderWithProviders } from '@/test/utils';
import copy from '../locales/+settings/en-US.json';
import { ChannelsPanel } from '../ChannelsPanel';

/**
 * Settings → Chat apps against the channels routes: link through a one-time
 * link, unlink, and bring a bot of one's own whose token goes to the vault.
 */

const telegram = (over: Record<string, unknown> = {}) => ({
  app: 'telegram',
  label: 'Telegram',
  deployment_bot: true,
  own_bots: true,
  vault_secret: 'TELEGRAM_BOT_TOKEN',
  own_bot: null,
  linked: null,
  ...over,
});

const ok = (data: unknown) => ({ data, status: 200, statusText: '', headers: {} });

function answer(...apps: unknown[]) {
  return vi.spyOn(api, 'get').mockImplementation(async () => ok({ apps }));
}

function refusal(status: number, detail: unknown) {
  return Object.assign(new Error('refused'), { response: { status, data: { detail } } });
}

beforeAll(() => {
  i18n.addResourceBundle('en-US', 'settings', copy, true, true);
});

afterEach(() => vi.restoreAllMocks());

describe('Settings → Chat apps', () => {
  it('links through a one-time link that opens the bot', async () => {
    answer(telegram());
    const post = vi.spyOn(api, 'post').mockResolvedValue(
      ok({ url: 'https://t.me/NovalexBot?start=abc', bot: 'NovalexBot', expires_at: '2026-12-21T12:15:00Z' }),
    );
    renderWithProviders(<ChannelsPanel />);
    expect(await screen.findByText('Not linked. Link it to message the agent from Telegram.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Link' }));
    expect(post).toHaveBeenCalledWith('/api/v1/channels/apps/telegram/link');
    const open = await screen.findByRole('link', { name: 'Open Telegram' });
    expect(open).toHaveAttribute('href', 'https://t.me/NovalexBot?start=abc');
    expect(screen.getByText(/press Start in the chat with @NovalexBot/)).toBeInTheDocument();
  });

  it('shows the linked account and unlinks it', async () => {
    answer(telegram({ linked: { username: 'tu', display_name: 'Tu', linked_at: '2026-12-21T12:00:00Z', own_bot: false } }));
    const del = vi.spyOn(api, 'delete').mockResolvedValue(ok({ unlinked: true }));
    renderWithProviders(<ChannelsPanel />);
    expect(await screen.findByText('Linked as @tu')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Unlink' }));
    expect(del).toHaveBeenCalledWith('/api/v1/channels/apps/telegram/link');
  });

  it('keeps an own bot’s token in the vault, replacing one there, then connects it', async () => {
    answer(telegram());
    const post = vi.spyOn(api, 'post').mockImplementation(async (url: string) => {
      if (url === '/api/v1/mcp/vault/secrets') throw refusal(409, { code: 'secret_exists' });
      return ok({ bot_id: '42', username: 'my_bot' });
    });
    const put = vi.spyOn(api, 'put').mockResolvedValue(ok({ name: 'TELEGRAM_BOT_TOKEN' }));
    renderWithProviders(<ChannelsPanel />);
    await userEvent.type(await screen.findByLabelText('Own bot'), '42:secret');
    await userEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(post).toHaveBeenCalledWith('/api/v1/mcp/vault/secrets', { name: 'TELEGRAM_BOT_TOKEN', value: '42:secret' });
    expect(put).toHaveBeenCalledWith('/api/v1/mcp/vault/secrets/TELEGRAM_BOT_TOKEN', { value: '42:secret' });
    expect(post).toHaveBeenCalledWith('/api/v1/channels/apps/telegram/bot');
  });

  it('says why a bot could not be connected', async () => {
    answer(telegram());
    vi.spyOn(api, 'post').mockImplementation(async (url: string) => {
      if (url.endsWith('/bot')) throw refusal(409, '@my_bot is already connected to another account.');
      return ok({ name: 'TELEGRAM_BOT_TOKEN' });
    });
    renderWithProviders(<ChannelsPanel />);
    await userEvent.type(await screen.findByLabelText('Own bot'), '42:secret');
    await userEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('@my_bot is already connected to another account.');
  });

  it('shows a connected own bot and removes it', async () => {
    answer(telegram({ own_bot: { username: 'my_bot' } }));
    const del = vi.spyOn(api, 'delete').mockResolvedValue(ok({ removed: true }));
    renderWithProviders(<ChannelsPanel />);
    expect(await screen.findByText(/@my_bot serves your account/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(del).toHaveBeenCalledWith('/api/v1/channels/apps/telegram/bot');
  });

  it('links WhatsApp through a chat with the business number, the code filled in', async () => {
    answer(telegram(), {
      app: 'whatsapp',
      label: 'WhatsApp',
      deployment_bot: true,
      own_bots: false,
      vault_secret: '',
      own_bot: null,
      linked: null,
    });
    const post = vi.spyOn(api, 'post').mockResolvedValue(
      ok({ url: 'https://wa.me/15551234567?text=abc', bot: '15551234567', expires_at: '2026-12-21T12:15:00Z' }),
    );
    renderWithProviders(<ChannelsPanel />);
    expect(await screen.findByText('Not linked. Link it to message the agent from WhatsApp.')).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: 'Link' })[1]);
    expect(post).toHaveBeenCalledWith('/api/v1/channels/apps/whatsapp/link');
    const open = await screen.findByRole('link', { name: 'Open WhatsApp' });
    expect(open).toHaveAttribute('href', 'https://wa.me/15551234567?text=abc');
    expect(screen.getByText(/send the message it fills in to \+15551234567/)).toBeInTheDocument();
    // Only Telegram takes a bot of one's own.
    expect(screen.getAllByLabelText('Own bot')).toHaveLength(1);
  });

  it('shows a linked WhatsApp account by its name', async () => {
    answer({
      app: 'whatsapp',
      label: 'WhatsApp',
      deployment_bot: true,
      own_bots: false,
      vault_secret: '',
      own_bot: null,
      linked: { username: null, display_name: 'Tu', linked_at: '2026-12-21T12:00:00Z', own_bot: false },
    });
    renderWithProviders(<ChannelsPanel />);
    expect(await screen.findByText('Linked as Tu')).toBeInTheDocument();
    expect(screen.queryByText('Your own bot')).toBeNull();
  });

  it('offers no own bot where the server has no public address for one', async () => {
    answer(telegram({ own_bots: false }));
    renderWithProviders(<ChannelsPanel />);
    expect(await screen.findByRole('button', { name: 'Link' })).toBeInTheDocument();
    expect(screen.queryByText('Your own bot')).toBeNull();
  });
});
