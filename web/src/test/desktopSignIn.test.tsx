import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  apiGet: vi.fn(),
  openExternal: vi.fn(),
  exchangeCode: vi.fn(),
  applyTokens: vi.fn(),
}));
vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: mocks.apiGet,
}));
vi.mock('../utils/links', () => ({ openExternal: mocks.openExternal }));
vi.mock('../hooks/cloud/desktopSignInCode', async importOriginal => ({
  ...(await importOriginal<typeof import('../hooks/cloud/desktopSignInCode')>()),
  exchangeCode: mocks.exchangeCode,
}));
vi.mock('../hooks/cloud/desktopOAuth', async importOriginal => ({
  ...(await importOriginal<typeof import('../hooks/cloud/desktopOAuth')>()),
  applyTokens: mocks.applyTokens,
}));

import { cloudConfigAtom } from '../state/appAtoms';
import { cancelBrowserSignIn, startBrowserSignIn, useDesktopAuth } from '../hooks/cloud/useDesktopAuth';

const OAUTH = { clientId: 'client', authorizeUrl: 'https://clerk.example/oauth/authorize', tokenUrl: 'https://clerk.example/oauth/token' };
const stateOf = (call: unknown[]) => new URLSearchParams(String(call[0]).split('?')[1]).get('state');
const openedState = (index: number) => new URL(String(mocks.openExternal.mock.calls[index][0])).searchParams.get('state');

beforeEach(() => {
  vi.useFakeTimers();
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.apiGet.mockResolvedValue({ code: null, error: null });
  mocks.exchangeCode.mockResolvedValue({ access_token: 'a' });
  mocks.applyTokens.mockReturnValue(true);
  getDefaultStore().set(cloudConfigAtom, { oauth: OAUTH } as never);
});

afterEach(() => {
  cancelBrowserSignIn();
  vi.useRealTimers();
});

describe('signing in to the cloud from the desktop app', () => {
  it('opens the sign-in page in the system browser and goes on after the Account panel closes', async () => {
    const { result, unmount } = renderHook(() => useDesktopAuth());
    act(() => result.current.signInViaBrowser());
    await vi.waitFor(() => expect(mocks.openExternal).toHaveBeenCalledOnce());
    expect(String(mocks.openExternal.mock.calls[0][0])).toContain('https://clerk.example/oauth/authorize?');
    expect(result.current.pending).toBe(true);

    unmount();
    mocks.apiGet.mockResolvedValue({ code: 'the-code', error: null });
    await vi.advanceTimersByTimeAsync(1500);
    expect(mocks.exchangeCode).toHaveBeenCalledWith(OAUTH, 'the-code', expect.any(String));
    await vi.advanceTimersByTimeAsync(3000);
    expect(mocks.apiGet).toHaveBeenCalledOnce();
  });

  it('replaces a sign-in under way, so a code is only ever asked for the newest', async () => {
    await startBrowserSignIn(OAUTH);
    await startBrowserSignIn(OAUTH);
    expect(mocks.openExternal).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(4500);
    const asked = new Set(mocks.apiGet.mock.calls.map(stateOf));
    expect(asked).toEqual(new Set([openedState(1)]));
  });

  it('asks again only once the last answer is in', async () => {
    let answer: ((value: unknown) => void) | undefined;
    mocks.apiGet.mockImplementation(() => new Promise(resolve => { answer = resolve; }));
    await startBrowserSignIn(OAUTH);

    await vi.advanceTimersByTimeAsync(6000);
    expect(mocks.apiGet).toHaveBeenCalledOnce();
    answer!({ code: null, error: null });
    await vi.advanceTimersByTimeAsync(1500);
    expect(mocks.apiGet).toHaveBeenCalledTimes(2);
  });

  it('stops when cancelled, and the panel shows it', async () => {
    const { result } = renderHook(() => useDesktopAuth());
    await act(() => startBrowserSignIn(OAUTH));
    expect(result.current.pending).toBe(true);
    act(() => result.current.cancel());
    expect(result.current.pending).toBe(false);
    await vi.advanceTimersByTimeAsync(4500);
    expect(mocks.apiGet).not.toHaveBeenCalled();
  });

  it('gives up after five minutes', async () => {
    const { result } = renderHook(() => useDesktopAuth());
    await act(() => startBrowserSignIn(OAUTH));
    await act(() => vi.advanceTimersByTimeAsync(5 * 60_000 + 1500));
    expect(result.current.pending).toBe(false);
  });
});
