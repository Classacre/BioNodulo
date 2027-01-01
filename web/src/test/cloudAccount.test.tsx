import { render, screen } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ComputePanel from '../components/panels/ComputePanel';
import UserPanel from '../components/panels/UserPanel';
import type { UseClerkAuthResult } from '../hooks/cloud/useClerkAuth';
import { authUserAtom, cloudAccountAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';

const websiteMocks = vi.hoisted(() => ({
  getCurrentUser: vi.fn(),
  getCloudCredits: vi.fn(),
}));

vi.mock('../hooks/cloud/useDesktopAuth', () => ({
  useDesktopAuth: () => ({ available: false, signInViaBrowser: vi.fn(), pending: false, cancel: vi.fn() }),
}));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(), ...websiteMocks,
}));

// The hosted editor: /api/config has the identity but never a plan.
const hostedEditorConfig: CloudConfig = {
  editorMode: true,
  user: { id: 'user-1', name: 'Ada', email: 'ada@example.test' },
  team: { id: 'team-1', name: 'Lab' },
  accountUrl: null, clerkPublishableKey: null, oauth: null,
};

const signedOutClerk: UseClerkAuthResult = { clerkEnabled: false, clerkSignedIn: false, openSignIn: vi.fn(), signOut: vi.fn() };

function storeWith(account: { plan: string | null; remaining: number; total: number } | null) {
  const store = createStore();
  store.set(authUserAtom, null);
  store.set(cloudConfigAtom, hostedEditorConfig);
  store.set(cloudAccountAtom, account && { plan: account.plan, credits: { remaining: account.remaining, total: account.total } });
  return store;
}

function renderCompute(store: ReturnType<typeof createStore>) {
  return render(
    <Provider store={store}><ComputePanel onClose={() => undefined} nodes={[]} edges={[]} objectInfo={{}} /></Provider>,
  );
}

beforeEach(async () => {
  vi.clearAllMocks();
  websiteMocks.getCurrentUser.mockResolvedValue(null);
  localStorage.clear();
  const { setLanguage } = await import('../i18n');
  await setLanguage('en');
});

describe('cloud account in the Compute panel', () => {
  it('uses the team plan from the billing API instead of Free caps', async () => {
    renderCompute(storeWith({ plan: 'team', remaining: 900, total: 1000 }));
    expect(screen.queryByText(/Free plan is capped/)).not.toBeInTheDocument();
    expect(Number((await screen.findByRole('slider', { name: /vCPU/ })).getAttribute('max'))).toBeGreaterThan(4);
  });

  it('keeps to the Free caps while the plan is not known, without calling it free', async () => {
    renderCompute(storeWith(null));
    expect(screen.getByText(/Your plan is not known yet/)).toBeInTheDocument();
    expect(screen.queryByText(/Free plan is capped/)).not.toBeInTheDocument();
    expect(Number((await screen.findByRole('slider', { name: /vCPU/ })).getAttribute('max'))).toBe(4);
  });
});

describe('cloud account in the account panel', () => {
  it('shows plan and credits from the shared poller and does not fetch credits itself', async () => {
    render(
      <Provider store={storeWith({ plan: 'professional', remaining: 1234, total: 5000 })}>
        <UserPanel onClose={() => undefined} clerkAuth={signedOutClerk} />
      </Provider>,
    );
    expect(screen.getByText('Professional')).toBeInTheDocument();
    expect(screen.getByText(`${(1234).toLocaleString()} / ${(5000).toLocaleString()}`)).toBeInTheDocument();
    expect(websiteMocks.getCloudCredits).not.toHaveBeenCalled();
  });
});
