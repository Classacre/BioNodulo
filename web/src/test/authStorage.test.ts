import { afterEach, beforeEach, describe, it, expect } from 'vitest';
import {
  clearOwnSession, clearToken, cloudAccount, getAuthUser, getToken, isGuestUser, ownSession, setAuthSession, setAuthUser, setToken, type AuthUser,
} from '../auth/authStorage';

beforeEach(() => {
  clearToken();
});

afterEach(() => {
  clearToken();
});

it('round-trips the identity kind and defaults to guest', () => {
  setAuthUser({ id: 'u1', name: 'Ada', color: '#fff', kind: 'guest' });
  expect(getAuthUser()?.kind).toBe('guest');
  expect(isGuestUser(getAuthUser())).toBe(true);

  setAuthUser({ id: 'u2', name: 'Cloud', color: '#000', kind: 'account' });
  expect(isGuestUser(getAuthUser())).toBe(false);
});

describe('what the app\'s own backend issued beside a cloud account', () => {
  const account = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
  const grace = { id: 'u_1', name: 'Grace', color: '#654321', kind: 'guest' as const };
  const expiring = (seconds: number) => `e30.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + seconds }))}.sig`;
  const signIn = (user: AuthUser = account) => { setToken('ACCOUNT'); setAuthUser(user); };
  afterEach(() => localStorage.clear());

  it('is kept apart from the account, and dropped without it', () => {
    signIn();
    setAuthSession({ token: 'OWN', user: grace });
    expect(ownSession()).toEqual({ token: 'OWN', user: grace });
    expect([getToken(), getAuthUser()]).toEqual(['ACCOUNT', account]);
    clearOwnSession();
    expect(ownSession()).toBeNull();
    expect([getToken(), cloudAccount()]).toEqual(['ACCOUNT', account]);
  });

  it('counts for that account only', () => {
    signIn();
    setAuthSession({ token: 'OWN', user: grace });
    signIn({ ...account, id: 'user_eve' });
    expect(ownSession()).toBeNull();
    clearToken();
    expect(ownSession()).toBeNull();
    signIn();
    expect(ownSession()?.token).toBe('OWN');
  });

  it('runs out with its token, also when the account goes on', () => {
    signIn();
    setAuthSession({ token: expiring(60), user: grace });
    expect(ownSession()?.user).toEqual(grace);
    setAuthSession({ token: expiring(-60), user: grace });
    expect(ownSession()).toBeNull();
    expect(getToken()).toBe('ACCOUNT');
  });

  it.each(['not json', 'null', '7', '{"account":"user_ada"}'])('is nothing when the stored text is %s', text => {
    signIn();
    localStorage.setItem('bionodulo_own_session', text);
    expect(ownSession()).toBeNull();
  });

  it('is the sign-in of this browser for a person without an account', () => {
    setAuthSession({ token: 'OWN', user: grace });
    expect([getToken(), getAuthUser(), ownSession(), cloudAccount()]).toEqual(['OWN', grace, null, null]);
  });
});
