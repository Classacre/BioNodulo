import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiGet, apiPost } from '../api/client';
import { clearToken, getAuthUser, setAuthSession } from '../auth/authStorage';
import { fetchToken, generateGuestName, initAuth, isAuthTokenError } from '../auth/guestAuth';

const apiMocks = vi.hoisted(() => {
  class MockApiError extends Error {
    readonly status: number;
    readonly statusText: string;
    readonly body: unknown;

    constructor(message: string, status: number, statusText: string, body: unknown) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.statusText = statusText;
      this.body = body;
    }
  }

  return {
    ApiError: MockApiError,
    apiGet: vi.fn(),
    apiPost: vi.fn(),
  };
});

vi.mock('../api/client', () => apiMocks);

function jwtWithExp(expSeconds: number): string {
  const payload = btoa(JSON.stringify({ exp: expSeconds })).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return `header.${payload}.signature`;
}

describe('guest sign-in', () => {
  beforeEach(() => {
    clearToken();
    vi.mocked(apiGet).mockReset();
    vi.mocked(apiPost).mockReset();
  });

  afterEach(() => {
    clearToken();
    vi.restoreAllMocks();
  });

  it('fetches a token through the API client and shapes the auth session', async () => {
    vi.mocked(apiPost).mockResolvedValueOnce({
      token: 'jwt-token',
      user_id: 'user-1',
      name: 'Mika',
    });

    const session = await fetchToken('Guest');

    expect(apiPost).toHaveBeenCalledWith('/auth/token', { name: 'Guest' }, { anonymous: true });
    expect(session).toEqual({
      token: 'jwt-token',
      user: expect.objectContaining({ id: 'user-1', name: 'Mika' }),
    });
  });

  it('rejects token responses missing required fields', async () => {
    vi.mocked(apiPost).mockResolvedValueOnce({ name: 'Mika' });

    await expect(fetchToken('Mika')).rejects.toMatchObject({ code: 'missing_token' });
  });

  it('rejects API token failures with structured auth error context', async () => {
    vi.mocked(apiPost).mockRejectedValueOnce(new ApiError('unauthorized', 401, 'Unauthorized', 'invalid'));

    await expect(fetchToken('Mika')).rejects.toMatchObject({
      code: 'api_failed',
      status: 401,
      body: 'invalid',
    });
  });

  it('detects structured auth token failures', () => {
    expect(isAuthTokenError({ code: 'missing_token' })).toBe(true);
    expect(isAuthTokenError({ code: 'api_failed', status: 401 })).toBe(true);
    expect(isAuthTokenError(new Error('Auth failed'))).toBe(false);
  });

  it('uses locale copy for missing authenticated user names', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');
    await setLanguage('es');
    setAuthSession({
      token: jwtWithExp(Math.floor(Date.now() / 1000) + 60),
      user: { id: 'user-1', name: 'Mika', color: '#123456' },
    });
    vi.mocked(apiGet).mockResolvedValueOnce({ user_id: 'user-2' });

    await expect(initAuth()).resolves.toBe(true);

    expect(i18n.t('collab.authAnonymousName')).toBe('Anónimo');
    expect(getAuthUser()).toEqual(expect.objectContaining({ id: 'user-2', name: 'Anónimo' }));
  });

  it('generates guest names from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');
    await setLanguage('es');
    vi.spyOn(Math, 'random').mockReturnValue(0);

    expect(i18n.t('collab.guestName', {
      adjective: i18n.t('collab.guestAdjectives.azure'),
      noun: i18n.t('collab.guestNouns.phoenix'),
      number: 1000,
    })).toBe('Invitado AzulFénix1000');
    expect(generateGuestName()).toBe('Invitado AzulFénix1000');
  });

  it('clears invalid stored tokens when auth validation returns an API error', async () => {
    setAuthSession({
      token: jwtWithExp(Math.floor(Date.now() / 1000) + 60),
      user: { id: 'user-1', name: 'Mika', color: '#123456' },
    });
    expect(getAuthUser()).toEqual({ id: 'user-1', name: 'Mika', color: '#123456', kind: 'guest' });
    vi.mocked(apiGet).mockRejectedValueOnce(new ApiError('unauthorized', 401, 'Unauthorized', 'invalid'));

    await expect(initAuth()).resolves.toBe(false);

    expect(getAuthUser()).toBeNull();
  });

  it('keeps the stored user when auth validation has a network failure', async () => {
    setAuthSession({
      token: jwtWithExp(Math.floor(Date.now() / 1000) + 60),
      user: { id: 'user-1', name: 'Mika', color: '#123456' },
    });
    expect(getAuthUser()).toEqual({ id: 'user-1', name: 'Mika', color: '#123456', kind: 'guest' });
    vi.mocked(apiGet).mockRejectedValueOnce(new TypeError('network down'));

    await expect(initAuth()).resolves.toBe(true);

    expect(getAuthUser()).toEqual({ id: 'user-1', name: 'Mika', color: '#123456', kind: 'guest' });
  });
});
