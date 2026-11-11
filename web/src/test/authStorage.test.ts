import { afterEach, beforeEach, it, expect } from 'vitest';
import { clearToken, setAuthUser, getAuthUser, isGuestUser } from '../collab/authStorage';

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
