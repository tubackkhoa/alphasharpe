/**
 * PlanPanel: the plan the server names, and the console's usage and billing
 * pages only where there is a console to open them in. A server that answers
 * plans itself (no console) shows the plan alone, with no link to change it.
 */
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '@/test/utils';

const h = vi.hoisted(() => ({
  console: null as string | null,
  plan: 'Retail' as string | null,
}));

vi.mock('@/hooks/useUser', () => ({
  useUser: () => ({ user: { plan_display_name: h.plan, access_tier: 1 }, isLoading: false }),
}));

vi.mock('@/config/supportLinks', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config/supportLinks')>()),
  consoleUrl: (path: string) => (h.console ? `${h.console}/${path}` : null),
}));

import { PlanPanel } from '../PlanPanel';

describe('PlanPanel', () => {
  beforeEach(() => {
    h.console = null;
    h.plan = 'Retail';
  });

  it('shows the plan name and nothing to change or pay with no console', () => {
    renderWithProviders(<PlanPanel />);
    expect(screen.getByText("You're on the Retail plan.")).toBeInTheDocument();
    expect(screen.queryByText('Change plan')).toBeNull();
    expect(screen.queryByText('Usage')).toBeNull();
    expect(screen.queryByText('Billing')).toBeNull();
    expect(screen.queryAllByRole('link')).toHaveLength(0);
  });

  it('keeps the console rows where a console exists', () => {
    h.console = 'https://console.example/account';
    renderWithProviders(<PlanPanel />);
    expect(screen.getByText("You're on the Retail plan.")).toBeInTheDocument();
    expect(screen.getByText('Usage')).toBeInTheDocument();
    expect(screen.getByText('Billing')).toBeInTheDocument();
    expect(screen.getByText('Change plan').closest('a')).toHaveAttribute(
      'href',
      'https://console.example/account/plans',
    );
  });
});
