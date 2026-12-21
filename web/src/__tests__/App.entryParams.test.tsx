/**
 * A parameter the app was opened with that a pack takes (an invitation link,
 * `/?invite=<code>`) survives sign-in: the signed-in entry opens the pack's
 * page with it, once.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { keepEntryParams, keptEntryPage } from '@/lib/entryParams';

const h = vi.hoisted(() => ({ loggedIn: false }));
const INVITE = { pack: 'accounts', name: 'invite', page: '/settings?tab=organization' };

vi.mock('@/lib/appRoutes', async (original) => ({
  ...(await original<typeof import('@/lib/appRoutes')>()),
  ENTRY_PARAMS: [{ pack: 'accounts', name: 'invite', page: '/settings?tab=organization' }],
}));
vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ isLoggedIn: h.loggedIn, isInitialized: true }),
}));
vi.mock('@/pages/Login/LoginPage', () => ({ default: () => <div>sign in</div> }));
vi.mock('@/hooks/useAppearance', () => ({ useSyncAppearance: () => {} }));
vi.mock('@/hooks/useSetupGate', () => ({ setupSkipped: () => false }));
vi.mock('@/hooks/useOnboardingRoute', () => ({ useOnboardingRoute: () => ({ kind: 'done' }), useShellOnboardingRoute: () => ({ kind: 'done' }) }));
function At() {
  const { pathname, search } = useLocation();
  return <div data-testid="at">{pathname + search}</div>;
}
vi.mock('@/components/Main/Main', () => ({ default: At, preloadRouteChunk: () => {} }));
vi.mock('@/pages/Onboarding', () => ({
  OnboardingProvider: ({ children }: { children: React.ReactNode }) => children,
  OnboardingHostGate: () => null,
}));
vi.mock('@/lib/threadLifecycle/ThreadLifecycleFeed', () => ({ ThreadLifecycleFeed: () => null }));
vi.mock('@/components/WarmHome', () => ({ WarmHome: () => null }));
vi.mock('@/pages/Plugins/components/ConnectConsentHost', () => ({ ConnectConsentHost: () => null }));
vi.mock('@/pages/Plugins/components/ConnectLandingHost', () => ({ ConnectLandingHost: () => null }));
vi.mock('@/components/Sidebar/AppSidebar', () => ({ default: () => null }));
vi.mock('@/components/TopBar/AppTopBar', () => ({ default: () => null }));

import App from '../App';

function renderAt(path: string) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  h.loggedIn = false;
});
afterEach(() => localStorage.clear());

describe('an invitation link through sign-in', () => {
  it('keeps the code while signed out, then opens the pack’s page with it once', async () => {
    // As main.tsx does when the app loads from the link.
    keepEntryParams([INVITE], '?invite=Ab3dEf6hIj9k');
    const signedOut = renderAt('/?invite=Ab3dEf6hIj9k');
    expect(await screen.findByText('sign in')).toBeInTheDocument();
    signedOut.unmount();

    // Signed in, perhaps in another tab that came back to the root.
    h.loggedIn = true;
    const first = renderAt('/');
    expect(await screen.findByTestId('at')).toHaveTextContent('/settings?tab=organization&invite=Ab3dEf6hIj9k');
    expect(keptEntryPage([INVITE], { has: () => true })).toBeNull();
    first.unmount();

    // The next visit to the entry opens the app as usual.
    renderAt('/');
    expect(await screen.findByTestId('at')).not.toHaveTextContent('invite=');
  });
});
