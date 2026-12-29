// What the Account and the Compute panel of the desktop app say about the
// cloud account: what the website answered, and while it has not answered a
// dash with the reason. The website client and the credits poller are the real
// ones; only the network is a stand-in.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { configureWebsiteApi } from '../api/session';
import { clearToken, getAuthUser, setAuthUser, setToken } from '../auth/authStorage';
import ComputePanel from '../components/panels/ComputePanel';
import UserPanel from '../components/panels/UserPanel';
import { forgetComputeTerms } from '../features/cloudRuns/computeRates';
import { useCloudCredits } from '../features/cloudRuns/useCloudCredits';
import { signOutOAuth } from '../hooks/cloud/desktopOAuth';
import type { UseClerkAuthResult } from '../hooks/cloud/useClerkAuth';
import { setLanguage } from '../i18n';
import {
  authUserAtom, cloudAccountAtom, cloudAccountReadyAtom, cloudConfigAtom, computeAutoAtom, type CloudConfig,
} from '../state/appAtoms';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const WEBSITE = 'https://website.test';
const DESKTOP: CloudConfig = { editorMode: false, user: null, team: null, accountUrl: WEBSITE, clerkPublishableKey: null, oauth: null };
const ada = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
const eve = { ...ada, id: 'user_eve', name: 'Eve' };
const store = getDefaultStore();
const clerkAuth: UseClerkAuthResult = { clerkEnabled: false, clerkSignedIn: false, openSignIn: vi.fn(), signOut: vi.fn() };

type Answer = Response | Promise<Response>;
const me = (user = ada, team = 'Curie Lab') => Response.json({ success: true, data: {
  id: `db-${user.id}`, clerkUserId: user.id, name: user.name, email: `${user.name.toLowerCase()}@example.test`, team: { id: 't', name: team, clerkOrgId: null },
} });
const credits = (plan = 'team', remaining = 1234) => Response.json({ remaining, monthlyCredits: 5000, usedCredits: 5000 - remaining, plan });
const failing = (status: number, error = 'no') => () => Response.json({ success: false, error }, { status });
let answers: { me: () => Answer; credits: () => Answer; estimate: () => Answer };
let asked: string[] = [];

beforeEach(() => {
  asked = [];
  answers = { me, credits, estimate: failing(503) };
  forgetComputeTerms();
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input).replace(`${WEBSITE}/api/`, '');
    asked.push(path);
    return path === 'me' ? answers.me() : path === 'billing/credits' ? answers.credits() : answers.estimate();
  }));
  configureWebsiteApi(`${WEBSITE}/api`);
  setToken('ACCOUNT');
  setAuthUser(ada);
  store.set(authUserAtom, ada);
  store.set(cloudConfigAtom, DESKTOP);
  store.set(computeAutoAtom, false);
});
afterEach(() => {
  vi.unstubAllGlobals();
  configureWebsiteApi(null);
  store.set(authUserAtom, null);
  store.set(cloudConfigAtom, null);
});

/** The panel with the credits poller of App.tsx beside it. */
function Editor({ children }: { children: React.ReactNode }) {
  const user = useAtomValue(authUserAtom);
  useCloudCredits({ eligible: useAtomValue(cloudAccountReadyAtom), teamId: null, accountId: user?.id ?? null });
  return <>{children}</>;
}
const openAccount = () => render(<Editor><UserPanel onClose={() => {}} clerkAuth={clerkAuth} /></Editor>);
const openCompute = () => render(<Editor><ComputePanel onClose={() => {}} nodes={[]} edges={[]} objectInfo={{}} /></Editor>);
const valueOf = (label: string) => screen.getByText(label, { selector: '.account-row > span' }).nextElementSibling!.textContent;
const planAndCredits = () => [valueOf('Plan'), valueOf('Credits')];
const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
const count = (path: string) => asked.filter(item => item === path).length;

const NO_ANSWER = 'BioNodulo Cloud does not answer. Your plan and credits show here when it does.';
const REFUSED = 'BioNodulo Cloud does not accept this sign-in. Sign out and sign in again.';
const NO_TEAM = 'This account has no team yet. Create one on the website, then try again.';

describe('the Account panel of the desktop app', () => {
  it('shows dashes until the website has answered, then team, e-mail, plan and credits', async () => {
    let answerCredits!: (response: Response) => void;
    answers.credits = () => new Promise(resolve => { answerCredits = resolve; });
    openAccount();
    expect(planAndCredits()).toEqual(['—', '—']);
    expect(await screen.findByText('ada@example.test')).toBeInTheDocument();
    expect(screen.getByText('Team: Curie Lab')).toBeInTheDocument();
    expect(planAndCredits()).toEqual(['—', '—']);
    expect(screen.queryByText(/free/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    await act(async () => { answerCredits(credits()); });
    await waitFor(() => expect(planAndCredits()).toEqual(['Team', '1,234 / 5,000']));
  });

  it.each([['en', 'Plan', 'Free'], ['es', 'Plan', 'Gratis']] as const)('names the free plan only when the plan is free (%s)', async (language, label, free) => {
    await act(() => setLanguage(language));
    answers.credits = () => credits('free', 5);
    openAccount();
    expect(valueOf(label)).toBe('—');
    expect(screen.queryByText(free)).not.toBeInTheDocument();
    await waitFor(() => expect(valueOf(label)).toBe(free));
  });

  it('asks once the configuration has come, once, for an account that was there before it', async () => {
    store.set(cloudConfigAtom, null);
    configureWebsiteApi(null);
    openAccount();
    await settle();
    expect(screen.getByText('Ada')).toBeInTheDocument();
    expect(asked).toEqual([]);
    configureWebsiteApi(`${WEBSITE}/api`);
    act(() => store.set(cloudConfigAtom, DESKTOP));
    expect(await screen.findByText('Team: Curie Lab')).toBeInTheDocument();
    expect([count('me'), count('billing/credits')]).toEqual([1, 1]);
  });

  it.each<[string, () => Answer]>([
    ['the connection fails', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['the website fails', failing(500)], ['the website is over its limit', failing(429)],
  ])('says that nobody answers when %s, and asks both again on Try again', async (_case, failure) => {
    answers = { ...answers, me: failure, credits: failure };
    openAccount();
    expect(await screen.findByRole('status')).toHaveTextContent(NO_ANSWER);
    expect(planAndCredits()).toEqual(['—', '—']);
    answers = { ...answers, me, credits };
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(planAndCredits()).toEqual(['Team', '1,234 / 5,000']));
    expect(screen.getByText('Team: Curie Lab')).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect([count('me'), count('billing/credits')]).toEqual([2, 2]);
  });

  it('gives the reason also when only the credits fail, and no longer once they were answered', async () => {
    answers.credits = failing(500);
    openAccount();
    expect(await screen.findByRole('status')).toHaveTextContent(NO_ANSWER);
    expect(screen.getByText('Team: Curie Lab')).toBeInTheDocument();
    answers.credits = credits;
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(planAndCredits()).toEqual(['Team', '1,234 / 5,000']));
    // A later poll that fails keeps what is known.
    answers.credits = failing(500);
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await waitFor(() => expect(count('billing/credits')).toBe(3));
    await settle();
    expect(planAndCredits()).toEqual(['Team', '1,234 / 5,000']);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('shows no plan beside a reason, also when an earlier poll had one', async () => {
    answers.me = failing(500);
    openAccount();
    await waitFor(() => expect(store.get(cloudAccountAtom)?.plan).toBe('team'));
    expect(await screen.findByRole('status')).toHaveTextContent(NO_ANSWER);
    expect(planAndCredits()).toEqual(['—', '—']);
  });

  it.each([401, 403])('says that the sign-in is not accepted after a %i', async status => {
    answers = { ...answers, me: failing(status), credits: failing(status) };
    openAccount();
    expect(await screen.findByRole('status')).toHaveTextContent(REFUSED);
    expect(planAndCredits()).toEqual(['—', '—']);
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('leads a person without a team to the website', async () => {
    answers = { ...answers, me: failing(404, 'Team not found'), credits: failing(404, 'Team not found') };
    openAccount();
    expect(await screen.findByRole('status')).toHaveTextContent(NO_TEAM);
    expect(screen.getByRole('link', { name: 'Open the website' })).toHaveAttribute('href', `${WEBSITE}/dashboard`);
    answers = { ...answers, me, credits };
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Team: Curie Lab')).toBeInTheDocument();
  });

  it('says all of it in Spanish', async () => {
    await act(() => setLanguage('es'));
    answers = { ...answers, me: failing(500), credits: failing(500) };
    openAccount();
    expect(await screen.findByRole('status')).toHaveTextContent('BioNodulo Cloud no responde. Tu plan y tus créditos aparecerán aquí cuando responda.');
    answers.me = failing(401);
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('BioNodulo Cloud no acepta este inicio de sesión. Cierra la sesión y vuelve a iniciarla.'));
  });

  it('forgets the account on Sign out, and asks nothing after it', async () => {
    answers.credits = failing(500);
    openAccount();
    await screen.findByText('Team: Curie Lab');
    await screen.findByRole('status');
    const before = asked.length;
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(screen.getByText('Not signed in')).toBeInTheDocument();
    expect(screen.queryByText(/Curie Lab/)).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    await settle();
    expect(asked).toHaveLength(before);
    expect([store.get(cloudAccountAtom), getAuthUser()]).toEqual([null, null]);
  });

  it('shows nothing of the first account once another one is signed in, not even a late answer', async () => {
    openAccount();
    await screen.findByText('Team: Curie Lab');
    let answerLate!: (response: Response) => void;
    answers.me = () => new Promise(resolve => { answerLate = resolve; });
    const signIn = (user: typeof ada) => act(() => { setAuthUser(user); store.set(authUserAtom, user); });
    signIn(eve);
    expect(screen.getByText('Eve')).toBeInTheDocument();
    expect(screen.queryByText(/Curie Lab|ada@example/)).not.toBeInTheDocument();
    expect(planAndCredits()).toEqual(['—', '—']);
    await waitFor(() => expect(count('me')).toBe(2));
    const answerEve = answerLate;
    answers.me = () => me(ada, 'Second Lab');
    signIn(ada);
    await act(async () => { answerEve(me(eve, 'Eve Lab')); });
    expect(await screen.findByText('Team: Second Lab')).toBeInTheDocument();
    expect(screen.queryByText(/Eve/)).not.toBeInTheDocument();
  });

  it('asks nothing without an address, and says that there is no cloud here', async () => {
    store.set(cloudConfigAtom, { ...DESKTOP, accountUrl: null });
    configureWebsiteApi(null);
    openAccount();
    await settle();
    expect(asked).toEqual([]);
    expect(planAndCredits()).toEqual(['—', '—']);
    expect(screen.getByRole('status')).toHaveTextContent('BioNodulo Cloud is not available in this build.');
  });

  it('gives an account an older version stored as "me" its id and name back', async () => {
    const nameless = { ...ada, id: 'me', name: 'me' };
    setAuthUser(nameless);
    store.set(authUserAtom, nameless);
    openAccount();
    await waitFor(() => expect(store.get(authUserAtom)).toMatchObject({ id: 'user_ada', name: 'Ada', kind: 'account' }));
    expect(getAuthUser()).toMatchObject({ id: 'user_ada', name: 'Ada', kind: 'account' });
  });

  it('asks nothing for a person who only gave a name', async () => {
    const guest = { ...ada, kind: 'guest' as const };
    setAuthUser(guest);
    store.set(authUserAtom, guest);
    openAccount();
    await settle();
    expect(screen.getByText('Signed in as guest')).toBeInTheDocument();
    expect(asked).toEqual([]);
  });
});

describe('the Account panel of the hosted editor', () => {
  it('shows the dash for a plan that is not known yet, and no reason', async () => {
    answers = { ...answers, me: failing(500), credits: failing(500) };
    configureWebsiteApi(null);
    store.set(cloudConfigAtom, {
      ...DESKTOP, editorMode: true, accountUrl: null, user: { id: 'db', name: 'Ada', email: 'ada@example.test' }, team: { id: 't', name: 'Curie Lab', clerkOrgId: null },
    });
    openAccount();
    await settle();
    expect(planAndCredits()).toEqual(['—', '—']);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});

describe('what the Compute panel says about the plan', () => {
  const UNKNOWN = /Your plan is not known yet\. Until BioNodulo Cloud answers, sizes stay within 4 vCPU \/ 16 GB, which every plan allows\./;
  const upgrade = () => screen.queryByRole('link', { name: 'Upgrade plan' });

  it('says that it is not known, without calling it free or offering an upgrade', async () => {
    answers.credits = failing(500);
    openCompute();
    await settle();
    expect(screen.getByText(UNKNOWN)).toBeInTheDocument();
    expect(screen.queryByText(/free plan/i)).not.toBeInTheDocument();
    expect(upgrade()).not.toBeInTheDocument();
  });

  it('offers the upgrade to a team whose plan is free', async () => {
    answers.credits = () => credits('free');
    openCompute();
    expect(await screen.findByText(/Free plan is capped at/)).toBeInTheDocument();
    expect(upgrade()).toHaveAttribute('href', `${WEBSITE}/pricing`);
  });

  it('says nothing of the kind for another plan', async () => {
    openCompute();
    await waitFor(() => expect(screen.queryByText(UNKNOWN)).not.toBeInTheDocument());
    expect(screen.queryByText(/Free plan/)).not.toBeInTheDocument();
    expect(within(document.body).getByRole('slider', { name: /GPU/ })).toHaveAttribute('max', '4');
  });

  it('asks a person without a cloud account to sign in', async () => {
    clearToken();
    store.set(authUserAtom, { ...ada, kind: 'guest' });
    openCompute();
    await settle();
    expect(screen.getByText('Sign in to BioNodulo Cloud first.')).toBeInTheDocument();
    expect(screen.queryByText(UNKNOWN)).not.toBeInTheDocument();
    expect(upgrade()).not.toBeInTheDocument();
    expect(asked).toEqual([]);
  });

  it('is in Spanish too', async () => {
    await act(() => setLanguage('es'));
    answers.credits = failing(500);
    openCompute();
    await settle();
    expect(screen.getByText(/^Tu plan todavía no se conoce\. .* 4 vCPU \/ 16 GB, que todos los planes permiten\.$/)).toBeInTheDocument();
  });
});

it('signing out during a request of the credits leaves none behind', async () => {
  let answerCredits!: (response: Response) => void;
  answers.credits = () => new Promise(resolve => { answerCredits = resolve; });
  openAccount();
  await waitFor(() => expect(count('billing/credits')).toBe(1));
  act(() => signOutOAuth());
  await act(async () => { answerCredits(credits()); });
  expect(store.get(cloudAccountAtom)).toBeNull();
});
