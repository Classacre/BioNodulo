import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getDefaultStore } from 'jotai';
import { apiPost } from '../api/client';
import { authUserAtom } from '../state/appAtoms';
import { getAuthUser, getToken, ownSession, setAuthSession } from '../auth/authStorage';
import { applyTokens, signOutOAuth, type OAuthConfig } from '../hooks/cloud/desktopOAuth';
import { collabSessionAtom, IDLE_COLLAB_SESSION } from '../state/collabSession';

vi.mock('../api/client', () => ({ apiPost: vi.fn() }));
vi.mock('../auth/userColor', () => ({ getUserColor: () => '#123456' }));

const oauth: OAuthConfig = {
  clientId: 'test-client',
  authorizeUrl: 'https://auth.example/oauth/authorize',
  tokenUrl: 'https://auth.example/oauth/token',
};

describe('desktop OAuth session lifecycle', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    localStorage.clear();
    signOutOAuth();
  });

  afterEach(() => {
    signOutOAuth();
    vi.useRealTimers();
  });

  it('retries refresh after a temporary network failure', async () => {
    vi.mocked(apiPost)
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({ access_token: 'renewed-access', expires_in: 3600 });
    applyTokens(oauth, { access_token: 'initial-access', refresh_token: 'refresh', expires_in: 65 });

    await vi.advanceTimersByTimeAsync(5_000);
    expect(apiPost).toHaveBeenCalledOnce();
    expect(getToken()).toBe('initial-access');
    await vi.advanceTimersByTimeAsync(30_000);

    expect(apiPost).toHaveBeenCalledTimes(2);
    expect(getToken()).toBe('renewed-access');
  });

  it('does not restore a session when an in-flight refresh finishes after sign-out', async () => {
    let finishRefresh!: (tokens: unknown) => void;
    vi.mocked(apiPost).mockReturnValueOnce(new Promise(resolve => { finishRefresh = resolve; }));
    applyTokens(oauth, { access_token: 'initial-access', refresh_token: 'refresh', expires_in: 65 });
    await vi.advanceTimersByTimeAsync(5_000);
    expect(apiPost).toHaveBeenCalledOnce();

    signOutOAuth();
    finishRefresh({ access_token: 'late-access', refresh_token: 'late-refresh', expires_in: 3600 });
    await vi.advanceTimersByTimeAsync(0);

    expect(getToken()).toBeNull();
    expect(localStorage.getItem('bionodulo_oauth_refresh')).toBeNull();
    expect(getDefaultStore().get(authUserAtom)).toBeNull();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('does not schedule retries when a failed refresh finishes after sign-out', async () => {
    let failRefresh!: (error: Error) => void;
    vi.mocked(apiPost).mockReturnValueOnce(new Promise((_, reject) => { failRefresh = reject; }));
    applyTokens(oauth, { access_token: 'initial-access', refresh_token: 'refresh', expires_in: 65 });
    await vi.advanceTimersByTimeAsync(5_000);
    signOutOAuth();
    failRefresh(new TypeError('Failed to fetch'));
    await vi.advanceTimersByTimeAsync(30_000);

    expect(apiPost).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });

  describe('during a session on the app\'s own backend', () => {
    const grace = { id: 'u_1', name: 'Grace', color: '#654321', kind: 'guest' as const };
    const idToken = `x.${btoa(JSON.stringify({ sub: 'user_ada', name: 'Ada' }))}.y`;
    const store = getDefaultStore();
    beforeEach(() => {
      store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
      applyTokens(oauth, { access_token: 'initial-access', refresh_token: 'refresh', id_token: idToken, expires_in: 65 });
      setAuthSession({ token: 'OWN', user: grace });
    });
    afterEach(() => { store.set(collabSessionAtom, IDLE_COLLAB_SESSION); });

    it('leaves what that backend issued when the account is renewed, also without an id_token', async () => {
      vi.mocked(apiPost).mockResolvedValueOnce({ access_token: 'renewed-access', expires_in: 3600 });
      await vi.advanceTimersByTimeAsync(5_000);
      expect(getToken()).toBe('renewed-access');
      expect(getAuthUser()).toMatchObject({ id: 'user_ada', name: 'Ada', kind: 'account' });
      expect(ownSession()).toEqual({ token: 'OWN', user: grace });
    });

    it('ends the account and not the session when the renewal is refused', async () => {
      vi.mocked(apiPost).mockResolvedValueOnce({ error: 'invalid_grant' });
      await vi.advanceTimersByTimeAsync(5_000);
      expect(localStorage.getItem('bionodulo_oauth_refresh')).toBeNull();
      expect([getToken(), getAuthUser(), store.get(authUserAtom)]).toEqual(['OWN', grace, grace]);
    });

    it('ends both when the session is at another machine\'s host, which has a token of its own', () => {
      store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', host: { base: 'https://x.trycloudflare.com', guest: null } });
      signOutOAuth();
      expect([getToken(), getAuthUser(), store.get(authUserAtom)]).toEqual([null, null, null]);
    });
  });
});
