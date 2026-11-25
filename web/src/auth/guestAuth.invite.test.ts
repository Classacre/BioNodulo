import { afterEach, describe, expect, it, vi } from 'vitest';

const apiPost = vi.hoisted(() => vi.fn());

vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn(),
  apiPost,
}));

async function fetchTokenFromLanding(search: string) {
  window.history.replaceState({}, '', `/${search}`);
  vi.resetModules();
  const { fetchToken } = await import('./guestAuth');
  apiPost.mockResolvedValueOnce({ token: 'jwt-token', user_id: 'user-1', name: 'Guest' });
  return fetchToken;
}

describe('guest sign-in invite token', () => {
  afterEach(() => {
    window.history.replaceState({}, '', '/');
    apiPost.mockReset();
  });

  it('sends the invite from the landing URL even after the URL is cleaned', async () => {
    const fetchToken = await fetchTokenFromLanding('?workflow=wf-1&invite=invite-abc');
    window.history.replaceState({}, '', '/');

    await fetchToken('Guest');

    expect(apiPost).toHaveBeenCalledWith(
      '/auth/token',
      { name: 'Guest', invite_token: 'invite-abc' },
      { anonymous: true },
    );
  });

  it('sends only the name when the app was not opened from an invite', async () => {
    const fetchToken = await fetchTokenFromLanding('?workflow=wf-1');

    await fetchToken('Guest');

    expect(apiPost).toHaveBeenCalledWith('/auth/token', { name: 'Guest' }, { anonymous: true });
  });
});
