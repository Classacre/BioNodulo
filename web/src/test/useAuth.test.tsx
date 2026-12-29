import { renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { setAuthUser, setToken } from '../auth/authStorage';
import { authReadyAtom, authUserAtom, showAuthDialogAtom } from '../state/appAtoms';
import { useAuth } from '../hooks/collab/useAuth';

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('fresh launch with collab disabled stays signed out', () => {
  const store = createStore();
  const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
  renderHook(() => useAuth({ collabEnabled: false, settingsReady: true }), { wrapper });
  expect(store.get(authUserAtom)).toBeNull();
});

it('takes the stored cloud account for who the person is, asks nobody about it and leaves an open dialog open', async () => {
  const account = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
  setToken('ACCOUNT');
  setAuthUser(account);
  const fetchSpy = vi.fn(async () => new Response('{}', { status: 401 }));
  vi.stubGlobal('fetch', fetchSpy);
  const store = createStore();
  store.set(showAuthDialogAtom, true);
  const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
  const { rerender } = renderHook(({ settingsReady }) => useAuth({ collabEnabled: true, settingsReady }), { wrapper, initialProps: { settingsReady: true } });
  await new Promise(resolve => setTimeout(resolve, 20));
  const known = store.get(authUserAtom);
  expect(known).toEqual(account);
  expect(store.get(authReadyAtom)).toBe(true);
  expect(store.get(showAuthDialogAtom)).toBe(true);
  expect(fetchSpy).not.toHaveBeenCalled();
  // The object of the same person is kept, so nothing that hangs on it starts again.
  rerender({ settingsReady: false });
  rerender({ settingsReady: true });
  expect(store.get(authUserAtom)).toBe(known);
});
