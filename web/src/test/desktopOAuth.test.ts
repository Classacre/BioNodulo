import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { apiPost } from '../api/client';
import { useBootSequence } from '../app/useBootSequence';
import { authUserAtom } from '../state/appAtoms';
import { getAuthUser, getToken, ownSession, setAuthSession, setAuthUser, setToken } from '../auth/authStorage';
import { applyTokens, initDesktopOAuth, signOutOAuth, type OAuthConfig } from '../hooks/cloud/desktopOAuth';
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

    it('keeps no session beside an account the provider gave no identity', () => {
      // Without an id_token the account is stored under "me", which a second
      // such account in this browser would share, and with it the sign-in the
      // own backend issued to the guest before.
      signOutOAuth();
      setAuthUser(grace);
      setAuthSession({ token: 'OWN', user: grace });
      setToken('OWN');

      applyTokens(oauth, { access_token: 'first-access', refresh_token: 'refresh', expires_in: 3600 });

      expect(getAuthUser()).toMatchObject({ id: 'me', kind: 'account' });
      expect(ownSession()).toBeNull();
    });

    it('ends both when the session is at another machine\'s host, which has a token of its own', () => {
      store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', host: { base: 'https://x.trycloudflare.com', guest: null } });
      signOutOAuth();
      expect([getToken(), getAuthUser(), store.get(authUserAtom)]).toEqual([null, null, null]);
    });
  });

  describe('after a start with a sign-in kept from the last one', () => {
    const ada = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
    const grace = { id: 'u_1', name: 'Grace', color: '#654321', kind: 'guest' as const };
    const shown = () => getDefaultStore().get(authUserAtom);
    /** What an earlier page left in this browser; the new page shows nothing yet. */
    function kept(leftMs: number, user: typeof ada | typeof grace = ada): void {
      setToken('stored-access');
      setAuthUser(user);
      localStorage.setItem('bionodulo_oauth_refresh', 'refresh');
      localStorage.setItem('bionodulo_oauth_exp', String(Date.now() + leftMs));
    }

    it('shows the account at once while its token holds, and only plans the renewal', async () => {
      kept(3_600_000);
      vi.mocked(apiPost).mockResolvedValue({ access_token: 'renewed-access', expires_in: 3600 });
      void initDesktopOAuth(oauth);
      expect(shown()).toEqual(ada);
      await vi.advanceTimersByTimeAsync(3_539_000);
      expect(apiPost).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(1_000);
      expect(apiPost).toHaveBeenCalledOnce();
    });

    it('shows the account while a token that is about to run out is renewed', () => {
      kept(30_000);
      vi.mocked(apiPost).mockReturnValueOnce(new Promise(() => {}));
      void initDesktopOAuth(oauth);
      expect(shown()).toEqual(ada);
      expect(apiPost).toHaveBeenCalledOnce();
    });

    it('shows the account after a run-out token is renewed without an id_token', async () => {
      kept(-1_000);
      let answer!: (tokens: unknown) => void;
      vi.mocked(apiPost).mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
      const restored = initDesktopOAuth(oauth);
      expect(shown()).toBeNull();
      answer({ access_token: 'renewed-access', expires_in: 3600 });
      await restored;
      expect(shown()).toEqual(ada);
      expect(getToken()).toBe('renewed-access');
    });

    it('signs out when the renewal of a run-out token is refused', async () => {
      kept(-1_000);
      vi.mocked(apiPost).mockResolvedValueOnce({ error: 'invalid_grant' });
      await initDesktopOAuth(oauth);
      expect([shown(), getToken(), getAuthUser()]).toEqual([null, null, null]);
    });

    it('never shows a guest as the account', () => {
      kept(3_600_000, grace);
      void initDesktopOAuth(oauth);
      expect(shown()).toBeNull();
    });

    it('shows the account and not the name the own backend gave beside it', () => {
      kept(3_600_000);
      setAuthSession({ token: 'OWN', user: grace });
      void initDesktopOAuth(oauth);
      expect(shown()).toEqual(ada);
    });

    const boot = () => renderHook(() => useBootSequence({
      settingsReady: false, catalogueLoaded: false, configResolved: false, editorMode: false,
      cloudRestored: false, hostFeaturesEnabled: false, authUserId: undefined, t: ((key: string) => key) as never,
    }));

    it('shows the account before the configuration has arrived', () => {
      kept(3_600_000);
      boot();
      expect(shown()).toEqual(ada);
      expect(apiPost).not.toHaveBeenCalled();
    });

    it.each([
      ['a guest is kept', () => kept(3_600_000, grace)],
      ['the token has run out', () => kept(-1_000)],
      ['no sign-in of this app is kept', () => { setToken('session-token'); setAuthUser(ada); }],
      ['the token is gone', () => { kept(3_600_000); localStorage.removeItem('bionodulo_auth_token'); }],
    ])('shows nobody before the configuration when %s', (_case, keep) => {
      keep();
      boot();
      expect(shown()).toBeNull();
    });
  });
});
