import { act, render, screen } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { describe, expect, it, vi } from 'vitest';
import UserPanel from '../components/panels/UserPanel';
import { setLanguage } from '../i18n';
import type { UseClerkAuthResult } from '../hooks/cloud/useClerkAuth';
import { authUserAtom, cloudConfigAtom } from '../state/appAtoms';

/**
 * "Sessions and security does nothing, manage team does nothing and edit
 * profile does nothing." Reported twice, because the first fix addressed only
 * half of it.
 *
 * Clerk's modal has never worked in EITHER place it can run: the desktop CSP
 * blocks its UI fetch, and the browser bundle ships clerk-js without the UI
 * chunks. The first link fallback waited for a configured address, which the
 * hosted editor does not have, so it rendered nothing. Every action is now a link to the
 * website with a derived destination.
 */
vi.mock('../hooks/cloud/useDesktopAuth', () => ({
  useDesktopAuth: () => ({ available: false, signInViaBrowser: vi.fn(), pending: false, cancel: vi.fn() }),
}));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(),
  getCurrentUser: vi.fn().mockResolvedValue(null),
}));

const signedOutClerk: UseClerkAuthResult = { clerkEnabled: false, clerkSignedIn: false, openSignIn: vi.fn(), signOut: vi.fn() };

function renderPanel({ signedIn, accountUrl = null, clerk = signedOutClerk }: {
  signedIn: boolean;
  accountUrl?: string | null;
  clerk?: UseClerkAuthResult;
}) {
  const store = createStore();
  store.set(authUserAtom, null);
  store.set(cloudConfigAtom, {
    editorMode: true,
    user: signedIn ? { id: 'user-1', name: 'Ada', email: 'ada@example.test' } : null,
    team: signedIn ? { id: 'team-1', name: 'Lab' } : null,
    accountUrl, clerkPublishableKey: null, oauth: null,
  });
  return render(<Provider store={store}><UserPanel onClose={() => {}} clerkAuth={clerk} /></Provider>);
}

const ACCOUNT_ACTIONS: Array<[RegExp, string]> = [
  [/sessions & security/i, '/dashboard/account'],
  [/manage team/i, '/dashboard/team'],
  [/edit profile/i, '/dashboard/account'],
];

describe('account actions', () => {
  it('renders every account action as a link to a real dashboard page, not a button', () => {
    renderPanel({ signedIn: true });

    for (const [name, path] of ACCOUNT_ACTIONS) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
      expect(screen.getByRole('link', { name })).toHaveAttribute('href', `https://bionodulo.com${path}`);
    }
  });

  it('uses the configured account site as an override', () => {
    renderPanel({ signedIn: true, accountUrl: 'https://staging.example.test/' });

    expect(screen.getByRole('link', { name: /manage team/i })).toHaveAttribute('href', 'https://staging.example.test/dashboard/team');
  });

  it('still shows the dashboard deep links', () => {
    renderPanel({ signedIn: true });

    expect(screen.getByRole('link', { name: /billing/i })).toHaveAttribute('href', 'https://bionodulo.com/dashboard/billing');
    expect(screen.getByRole('link', { name: 'Integrations' })).toHaveAttribute('href', 'https://bionodulo.com/dashboard/settings');
    expect(screen.getByRole('link', { name: /cloud files/i })).toHaveAttribute('href', 'https://bionodulo.com/dashboard/files');
  });

  it('has one link to the Integrations page, and none that promises API keys', async () => {
    renderPanel({ signedIn: true });
    const toSettings = () => screen.getAllByRole('link').filter(link => link.getAttribute('href')?.includes('/dashboard/settings'));
    expect(toSettings().map(link => link.textContent?.trim())).toEqual(['Integrations']);
    expect(screen.queryByText(/api keys/i)).not.toBeInTheDocument();

    await act(() => setLanguage('es'));
    expect(toSettings().map(link => link.textContent?.trim())).toEqual(['Integraciones']);
    expect(screen.queryByText(/claves api/i)).not.toBeInTheDocument();
    await act(() => setLanguage('en'));
  });

  it('opens the website in a new tab without leaking the opener', () => {
    renderPanel({ signedIn: true });

    for (const link of screen.getAllByRole('link')) {
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    }
  });

  it('does not offer account links to a signed-out user', () => {
    renderPanel({ signedIn: false });

    expect(screen.queryAllByRole('link')).toHaveLength(0);
  });

  it('treats a local Clerk sign-in as a cloud account', () => {
    renderPanel({ signedIn: false, clerk: { clerkEnabled: true, clerkSignedIn: true, openSignIn: vi.fn(), signOut: vi.fn() } });

    expect(screen.getByRole('link', { name: /edit profile/i })).toHaveAttribute('href', 'https://bionodulo.com/dashboard/account');
  });
});
