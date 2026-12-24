import { afterEach, describe, expect, it, vi } from 'vitest';
import { getCloudCredits, listCloudWorkflows, WebsiteApiError } from '../api/website';
import { configureWebsiteApi } from '../api/session';
import { sendWithAuthRetry } from '../api/client';
import { registerTokenRefresher, setAuthUser, setToken } from '../auth/authStorage';

const TOKEN_KEY = 'bionodulo_auth_token';

function authHeader(init: RequestInit | undefined): string | null {
  return new Headers(init?.headers).get('Authorization');
}

afterEach(() => {
  vi.unstubAllGlobals();
  registerTokenRefresher(null);
  configureWebsiteApi(null);
  localStorage.removeItem(TOKEN_KEY);
});

describe('sendWithAuthRetry', () => {
  it('refreshes once after a 401 and returns the retried response', async () => {
    const refresher = vi.fn().mockResolvedValue('fresh');
    registerTokenRefresher(refresher);
    const send = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response('ok', { status: 200 }));
    const response = await sendWithAuthRetry(send);
    expect(response.status).toBe(200);
    expect(refresher).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('returns the 401 when no fresh token can be obtained, and never retries an anonymous call', async () => {
    registerTokenRefresher(vi.fn().mockResolvedValue(null));
    const send = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
    expect((await sendWithAuthRetry(send)).status).toBe(401);
    expect(send).toHaveBeenCalledTimes(1);
    const refresher = vi.fn().mockResolvedValue('fresh');
    registerTokenRefresher(refresher);
    expect((await sendWithAuthRetry(send, true)).status).toBe(401);
    expect(refresher).not.toHaveBeenCalled();
  });
});

describe('website requests from the desktop app', () => {
  it('retries a cross-origin 401 once with the refreshed bearer token', async () => {
    configureWebsiteApi('https://cloud.example.test/api');
    setToken('stale');
    setAuthUser({ id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' });
    registerTokenRefresher(async () => { setToken('fresh'); return 'fresh'; });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ success: false, error: 'Unauthorized' }), { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ remaining: 42, monthlyCredits: 100, usedCredits: 58, plan: 'team' })));
    vi.stubGlobal('fetch', fetchMock);

    const credits = await getCloudCredits();

    expect(credits).toEqual({ remaining: 42, monthlyCredits: 100, usedCredits: 58, plan: 'team' });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0][0]).toBe('https://cloud.example.test/api/billing/credits');
    expect(authHeader(fetchMock.mock.calls[0][1])).toBe('Bearer stale');
    expect(authHeader(fetchMock.mock.calls[1][1])).toBe('Bearer fresh');
  });

  it('keeps same-origin cookie requests to one attempt and reports the status', async () => {
    const refresher = vi.fn().mockResolvedValue('fresh');
    registerTokenRefresher(refresher);
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ success: false, error: 'Unauthorized' }), { status: 401 }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const error = await listCloudWorkflows().catch(err => err);

    expect(error).toBeInstanceOf(WebsiteApiError);
    expect((error as WebsiteApiError).status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(refresher).not.toHaveBeenCalled();
  });
});
