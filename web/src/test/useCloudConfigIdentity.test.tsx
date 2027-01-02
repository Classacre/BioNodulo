import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SIGN_IN_WAIT_MS, useCloudConfig } from '../hooks/cloud/useCloudConfig';
import { useClerkAuth } from '../hooks/cloud/useClerkAuth';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { resolveBrowserStorageScope } from '../utils/browserStorageScope';

const mocks = vi.hoisted(() => {
  const getToken = vi.fn();
  const session = { id: 'session-a', getToken };
  const user = { id: 'user-a', fullName: 'Ada', primaryEmailAddress: null, username: null };
  const clerk = {
    session: session as typeof session | null,
    user: user as typeof user | null,
    organization: { id: 'org-a' } as { id: string } | null,
    load: vi.fn(), addListener: vi.fn(), openSignIn: vi.fn(), signOut: vi.fn(),
  };
  return {
    clerk, getToken, apiGet: vi.fn(), getCurrentUser: vi.fn(), configureWebsiteApi: vi.fn(),
    clearToken: vi.fn(), setAuthUser: vi.fn(), setToken: vi.fn(), registerTokenRefresher: vi.fn(),
    initDesktopOAuth: vi.fn(), setSettingsEditorMode: vi.fn(),
    Clerk: vi.fn(function Clerk() { return clerk; }),
  };
});
vi.mock('@clerk/clerk-js', () => ({ Clerk: mocks.Clerk }));
vi.mock('../api/client', () => ({ apiGet: mocks.apiGet }));
vi.mock('../api/website', () => ({ getCurrentUser: mocks.getCurrentUser }));
vi.mock('../api/session', () => ({ configureWebsiteApi: mocks.configureWebsiteApi }));
vi.mock('../auth/userColor', () => ({ getUserColor: () => '#123456' }));
vi.mock('../auth/authStorage', () => ({
  clearToken: mocks.clearToken, setAuthUser: mocks.setAuthUser, setToken: mocks.setToken,
  registerTokenRefresher: mocks.registerTokenRefresher,
}));
vi.mock('../settings/store', () => ({ setSettingsEditorMode: mocks.setSettingsEditorMode }));
vi.mock('../hooks/cloud/desktopOAuth', () => ({ initDesktopOAuth: mocks.initDesktopOAuth }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const config: CloudConfig = {
  editorMode: true, user: null, team: null,
  accountUrl: null, clerkPublishableKey: 'pk_test_example', oauth: null,
};
const me = (user = 'a', org = user) => ({
  id: `db-${user}`, clerkUserId: `user-${user}`, name: user.toUpperCase(), email: `${user}@example.test`,
  team: { id: `db-team-${org}`, name: org.toUpperCase(), clerkOrgId: `org-${org}` },
});
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}
let listener: (() => void) | undefined;
function mount() {
  const store = createStore();
  const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
  const hook = renderHook(() => {
    const cloud = useCloudConfig();
    const clerk = useClerkAuth(cloud.syncClerkIdentity);
    return { cloud, clerk };
  }, { wrapper });
  return { ...hook, store };
}
async function changeSession(user: string, org = user, session = user, token = Promise.resolve(`token-${user}`)) {
  await act(async () => {
    mocks.clerk.session = { id: `session-${session}`, getToken: vi.fn().mockReturnValue(token) };
    mocks.clerk.user = { id: `user-${user}`, fullName: user.toUpperCase(), primaryEmailAddress: null, username: null };
    mocks.clerk.organization = { id: `org-${org}` };
    listener?.();
  });
}

describe('cloud identity recovery after Clerk readiness', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    mocks.apiGet.mockResolvedValue({ ...config });
    mocks.clerk.load.mockResolvedValue(undefined);
    mocks.getToken.mockResolvedValue('token-a');
    mocks.clerk.session = { id: 'session-a', getToken: mocks.getToken };
    mocks.clerk.user = { id: 'user-a', fullName: 'Ada', primaryEmailAddress: null, username: null };
    mocks.clerk.organization = { id: 'org-a' };
    listener = undefined;
    mocks.clerk.addListener.mockImplementation(callback => { listener = callback; return vi.fn(); });
  });
  afterEach(() => vi.useRealTimers());

  it('recovers initial cookie 401 after real Clerk sync without changing DB-owned storage keys', async () => {
    const clerkLoaded = deferred<void>();
    mocks.clerk.load.mockReturnValue(clerkLoaded.promise);
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValueOnce(me());
    const { result, store, unmount } = mount();
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledOnce());
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    await act(async () => { clerkLoaded.resolve(); });
    await waitFor(() => expect(result.current.cloud.cloudConfig?.user?.id).toBe('db-a'));
    expect(result.current.cloud.cloudConfig?.user?.clerkUserId).toBe('user-a');
    expect(store.get(authUserAtom)?.id).toBe('user-a');
    expect(resolveBrowserStorageScope(result.current.cloud.cloudConfig).storageSuffix)
      .toBe('.cloud.db-a.db-team-a');
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
    await act(async () => { listener?.(); });
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
    unmount();
  });

  it('invalidates the bootstrap read before token await and ignores its late cookie identity', async () => {
    const initial = deferred<ReturnType<typeof me>>();
    const token = deferred<string>();
    mocks.getCurrentUser.mockReturnValueOnce(initial.promise).mockResolvedValueOnce(me());
    mocks.getToken.mockReturnValue(token.promise);
    const { store, unmount } = mount();
    await waitFor(() => expect(mocks.getToken).toHaveBeenCalled());
    expect(mocks.getCurrentUser.mock.calls[0][0].aborted).toBe(true);
    await act(async () => { initial.resolve(me('foreign')); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    await act(async () => { token.resolve('token-a'); });
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a'));
    unmount();
  });

  it('clears a changed organization before token await, then rejects the previous organization cookie', async () => {
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValue(me());
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a'));
    const token = deferred<string>();
    await changeSession('a', 'b', 'b', token.promise);
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(cloudConfigAtom)?.team).toBeNull();
    expect(store.get(authUserAtom)).toBeNull();
    await act(async () => { token.resolve('token-b'); });
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(3));
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    mocks.getCurrentUser.mockResolvedValue(me('a', 'b'));
    await act(async () => { listener?.(); });
    await waitFor(() => expect(store.get(cloudConfigAtom)?.team?.id).toBe('db-team-b'));
    unmount();
  });

  it('rejects delayed identities across A→B→A, including the first A request', async () => {
    const firstA = deferred<ReturnType<typeof me>>();
    const b = deferred<ReturnType<typeof me>>();
    const secondA = deferred<ReturnType<typeof me>>();
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized'))
      .mockReturnValueOnce(firstA.promise).mockReturnValueOnce(b.promise).mockReturnValueOnce(secondA.promise);
    const { store, unmount } = mount();
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2));
    await changeSession('b');
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(3));
    await changeSession('a', 'a', 'a-returned');
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(4));
    await act(async () => { firstA.resolve(me()); b.resolve(me('b')); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(mocks.getCurrentUser.mock.calls[1][0].aborted).toBe(true);
    expect(mocks.getCurrentUser.mock.calls[2][0].aborted).toBe(true);
    await act(async () => { secondA.resolve({ ...me(), name: 'Returned A' }); });
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.name).toBe('Returned A'));
    expect(store.get(authUserAtom)?.id).toBe('user-a');
    unmount();
  });

  it.each([
    ['different canonical user', { ...me(), clerkUserId: 'user-other' }],
    ['legacy DB id with no canonical user', { ...me(), clerkUserId: undefined }],
    ['different canonical organization', me('a', 'other')],
  ])('fails closed for %s after Clerk sync', async (_label, response) => {
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValue(response);
    const { store, unmount } = mount();
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2));
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(cloudConfigAtom)?.team).toBeNull();
    unmount();
  });

  it('allows the authoritative server fallback team when Clerk has no active organization', async () => {
    mocks.clerk.organization = null;
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValue(me('a', 'fallback'));
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)?.team?.id).toBe('db-team-fallback'));
    unmount();
  });

  it('blocks the previous organization while org→null waits for its authoritative fallback team', async () => {
    const fallback = deferred<ReturnType<typeof me>>();
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized'))
      .mockResolvedValueOnce(me()).mockReturnValueOnce(fallback.promise);
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)?.team?.id).toBe('db-team-a'));
    await act(async () => { mocks.clerk.organization = null; listener?.(); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(cloudConfigAtom)?.team).toBeNull();
    expect(resolveBrowserStorageScope(store.get(cloudConfigAtom)).mode).toBe('blocked');
    await act(async () => { fallback.resolve(me('a', 'fallback')); });
    await waitFor(() => expect(store.get(cloudConfigAtom)?.team?.id).toBe('db-team-fallback'));
    unmount();
  });

  it('clears identity when Clerk retains a user resource after removing its session', async () => {
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValue(me());
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a'));
    await act(async () => { mocks.clerk.session = null; listener?.(); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(cloudConfigAtom)?.team).toBeNull();
    expect(store.get(authUserAtom)).toBeNull();
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
    unmount();
  });

  it('blocks a previously ready identity on a same-session null token and recovers on the next valid sync', async () => {
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValue(me());
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a'));
    mocks.getToken.mockResolvedValueOnce(null);
    await act(async () => { listener?.(); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(cloudConfigAtom)?.team).toBeNull();
    expect(store.get(authUserAtom)).toBeNull();
    expect(resolveBrowserStorageScope(store.get(cloudConfigAtom)).mode).toBe('blocked');
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
    await act(async () => { listener?.(); });
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a'));
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(3);
    unmount();
  });

  it('revalidates a new session for the same user/org and ignores superseded token completion', async () => {
    const oldToken = deferred<string>();
    mocks.getToken.mockReturnValue(oldToken.promise);
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockResolvedValue(me('b'));
    const { store, unmount } = mount();
    await waitFor(() => expect(mocks.getToken).toHaveBeenCalled());
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(1);
    await changeSession('b');
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-b'));
    await act(async () => { oldToken.resolve('old-token-a'); });
    expect(mocks.setToken).not.toHaveBeenCalledWith('old-token-a');
    expect(store.get(authUserAtom)?.id).toBe('user-b');
    await changeSession('b', 'b', 'b-renewed');
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(3));
    unmount();
  });

  it('does not revive identity after sign-out while /me is pending', async () => {
    const pending = deferred<ReturnType<typeof me>>();
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockReturnValueOnce(pending.promise);
    const { result, store, unmount } = mount();
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2));
    await act(async () => { result.current.clerk.signOut(); });
    await act(async () => {
      pending.resolve(me());
      // Clerk may replace a resource object while sign-out is still pending.
      mocks.clerk.session = { id: 'session-a', getToken: vi.fn().mockResolvedValue('resurrected-token') };
      listener?.();
    });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(authUserAtom)).toBeNull();
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
    expect(mocks.setToken).not.toHaveBeenCalledWith('resurrected-token');
    unmount();
  });

  it('ignores retained callbacks and pending identity reads after unmount', async () => {
    const pending = deferred<ReturnType<typeof me>>();
    mocks.getCurrentUser.mockRejectedValueOnce(new Error('Unauthorized')).mockReturnValueOnce(pending.promise);
    const { store, unmount } = mount();
    await waitFor(() => expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2));
    const retained = listener;
    unmount();
    await act(async () => { pending.resolve(me()); retained?.(); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
  });

  it('preserves local mode without Clerk or shared-editor identity reads', async () => {
    mocks.apiGet.mockResolvedValue({ ...config, editorMode: false, clerkPublishableKey: null, user: null, team: null });
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)).not.toBeNull());
    expect(mocks.Clerk).not.toHaveBeenCalled();
    expect(mocks.getCurrentUser).not.toHaveBeenCalled();
    expect(store.get(authUserAtom)).toBeNull();
    unmount();
  });

  it('signs nobody in from an account a local configuration names: the account comes from the website', async () => {
    mocks.apiGet.mockResolvedValue({ ...config, editorMode: false, clerkPublishableKey: null,
      user: { id: 'named-user', name: 'Named', email: '' }, team: { id: 'named-team', name: 'Team' } });
    const { store, unmount } = mount();
    await waitFor(() => expect(store.get(cloudConfigAtom)).not.toBeNull());
    expect(mocks.getCurrentUser).not.toHaveBeenCalled();
    expect(store.get(authUserAtom)).toBeNull();
    unmount();
  });
});

describe('whether anybody is signed in', () => {
  const nobody = () => { Object.assign(mocks.clerk, { session: null, user: null, organization: null }); };

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    mocks.apiGet.mockResolvedValue({ ...config });
    mocks.clerk.load.mockResolvedValue(undefined);
    mocks.clerk.session = { id: 'session-a', getToken: mocks.getToken.mockResolvedValue('token-a') };
    mocks.clerk.user = { id: 'user-a', fullName: 'Ada', primaryEmailAddress: null, username: null };
    mocks.clerk.organization = { id: 'org-a' };
    listener = undefined;
    mocks.clerk.addListener.mockImplementation(callback => { listener = callback; return vi.fn(); });
    mocks.getCurrentUser.mockRejectedValue(new Error('Unauthorized'));
  });
  afterEach(() => vi.useRealTimers());
  const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

  it('is not known from a 401 alone: Clerk may still renew the session', async () => {
    const clerkLoaded = deferred<void>();
    mocks.clerk.load.mockReturnValue(clerkLoaded.promise);
    const { result, store, unmount } = mount();
    await pass(SIGN_IN_WAIT_MS - 1_000);
    expect(mocks.getCurrentUser).toHaveBeenCalledOnce();
    expect(store.get(authUserAtom)).toBeNull();
    expect(result.current.cloud.signedOut).toBe(false);
    mocks.getCurrentUser.mockResolvedValue(me());
    await act(async () => { clerkLoaded.resolve(); });
    await pass(SIGN_IN_WAIT_MS);
    expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a');
    expect(result.current.cloud.signedOut).toBe(false);
    unmount();
  });

  it('is settled when Clerk has loaded without a session, until somebody signs in', async () => {
    nobody();
    const { result, store, unmount } = mount();
    await pass(0);
    expect(result.current.cloud.signedOut).toBe(true);

    // The account is on its way: what waits for its tabs waits again.
    const identity = deferred<ReturnType<typeof me>>();
    mocks.getCurrentUser.mockReturnValue(identity.promise);
    await changeSession('a');
    expect(result.current.cloud.signedOut).toBe(false);
    await act(async () => { identity.resolve(me()); });
    expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a');
    expect(result.current.cloud.signedOut).toBe(false);

    nobody();
    await act(async () => { listener?.(); });
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(result.current.cloud.signedOut).toBe(true);
    unmount();
  });

  it('is settled by the website\'s answer alone where there is no Clerk to sign in with', async () => {
    mocks.apiGet.mockResolvedValue({ ...config, clerkPublishableKey: null });
    const answer = deferred<ReturnType<typeof me>>();
    mocks.getCurrentUser.mockReturnValue(answer.promise);
    const { result, unmount } = mount();
    await pass(0);
    expect(result.current.cloud.signedOut).toBe(false);
    await act(async () => { answer.reject(new Error('Unauthorized')); });
    expect(result.current.cloud.signedOut).toBe(true);
    unmount();
  });

  it.each([
    ['never loads', () => new Promise<void>(() => undefined)],
    ['is blocked', () => Promise.reject(new Error('blocked'))],
  ])('is taken for nobody after a time when Clerk %s, and an account that appears later is taken over', async (_how, load) => {
    mocks.clerk.load.mockImplementation(load);
    const { result, store, unmount } = mount();
    await pass(0);
    await pass(SIGN_IN_WAIT_MS - 1);
    expect(result.current.cloud.signedOut).toBe(false);
    await pass(1);
    expect(result.current.cloud.signedOut).toBe(true);

    mocks.getCurrentUser.mockResolvedValue(me());
    await act(async () => { await result.current.cloud.syncClerkIdentity({ owner: {}, userId: 'user-a', orgId: 'org-a', ready: true }); });
    expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a');
    expect(result.current.cloud.signedOut).toBe(false);
    unmount();
  });

  it('keeps the account that the cookie named when Clerk confirms it, and reads it once more', async () => {
    const clerkLoaded = deferred<void>();
    mocks.clerk.load.mockReturnValue(clerkLoaded.promise);
    mocks.getCurrentUser.mockResolvedValue(me());
    const { store, unmount } = mount();
    await pass(0);
    const users: Array<string | undefined> = [store.get(cloudConfigAtom)?.user?.id];
    const stop = store.sub(cloudConfigAtom, () => users.push(store.get(cloudConfigAtom)?.user?.id));
    await act(async () => { clerkLoaded.resolve(); });
    await pass(0);
    expect(mocks.getCurrentUser).toHaveBeenCalledTimes(2);
    expect(new Set(users)).toEqual(new Set(['db-a']));
    stop();
    unmount();
  });

  it.each([['person', 'b', 'a'], ['team', 'a', 'b']])('does not when Clerk names another %s', async (_what, user, org) => {
    const clerkLoaded = deferred<void>();
    mocks.clerk.load.mockReturnValue(clerkLoaded.promise);
    mocks.getCurrentUser.mockResolvedValueOnce(me()).mockReturnValue(new Promise(() => undefined));
    Object.assign(mocks.clerk, { user: { id: `user-${user}`, fullName: 'X', primaryEmailAddress: null, username: null }, organization: { id: `org-${org}` } });
    const { store, unmount } = mount();
    await pass(0);
    expect(store.get(cloudConfigAtom)?.user?.id).toBe('db-a');
    await act(async () => { clerkLoaded.resolve(); });
    await pass(0);
    expect(store.get(cloudConfigAtom)?.user).toBeNull();
    expect(store.get(cloudConfigAtom)?.team).toBeNull();
    unmount();
  });

  it('does not waver while Clerk knows the person and the website cannot say who it is', async () => {
    const { result, unmount } = mount();
    await pass(0);
    await pass(SIGN_IN_WAIT_MS);
    expect(result.current.cloud.signedOut).toBe(true);
    // Every renewal of the token asks the website again.
    for (let renewal = 0; renewal < 3; renewal += 1) {
      await pass(45_000);
      expect(result.current.cloud.signedOut).toBe(true);
    }
    expect(mocks.getCurrentUser.mock.calls.length).toBeGreaterThan(3);
    unmount();
  });

  it('is no question on a computer of one\'s own', async () => {
    mocks.apiGet.mockResolvedValue({ ...config, editorMode: false, clerkPublishableKey: null });
    const { result, unmount } = mount();
    await pass(SIGN_IN_WAIT_MS * 2);
    expect(result.current.cloud.signedOut).toBe(false);
    unmount();
  });
});
