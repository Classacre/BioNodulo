// How a website request says who sends it, in each place the editor runs:
// the hosted editor (cookie), the desktop app signed in to an account
// (bearer, refreshed once on 401) and an MCP host (none: the host signs).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { configureWebsiteApi, getCloudSession, websiteApiBase } from '../api/session';
import { listCloudWorkflows } from '../api/website';
import { registerTokenRefresher, setAuthUser, setToken } from '../auth/authStorage';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';

const TOKEN_KEY = 'bionodulo_auth_token';
const signIn = () => setAuthUser({ id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' });

function fetchAnswering(...statuses: number[]) {
  const fetchMock = vi.fn(async () => {
    const status = statuses.shift() ?? 200;
    return Response.json(status === 200 ? { success: true, data: [] } : { success: false, error: 'Unauthorized' }, { status });
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const sentInit = (fetchMock: ReturnType<typeof fetchAnswering>, call = 0) => fetchMock.mock.calls[call][1] as RequestInit;
const authorization = (init: RequestInit) => new Headers(init.headers).get('Authorization');

beforeEach(() => {
  configureWebsiteApi(null);
  installMcpRuntime(undefined);
  localStorage.removeItem(TOKEN_KEY);
});
afterEach(() => {
  vi.unstubAllGlobals();
  configureWebsiteApi(null);
  installMcpRuntime(undefined);
  registerTokenRefresher(null);
  localStorage.removeItem(TOKEN_KEY);
});

describe('the hosted editor', () => {
  it('sends the website session cookie to its own origin and no token, whatever token the page holds', async () => {
    setToken('collab-or-clerk-token');
    const session = getCloudSession();
    expect(session.kind).toBe('cookie');
    await expect(session.authHeader()).resolves.toEqual({});
    expect(websiteApiBase()).toBe('/api');

    const fetchMock = fetchAnswering(200);
    await listCloudWorkflows();
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/workflows', expect.anything());
    expect(sentInit(fetchMock).credentials).toBe('include');
    expect(authorization(sentInit(fetchMock))).toBeNull();
  });

  it('does not ask for a new token when the website refuses the session', async () => {
    const refresh = vi.fn(async () => 'new-token');
    registerTokenRefresher(refresh);
    const fetchMock = fetchAnswering(401);
    await expect(listCloudWorkflows()).rejects.toMatchObject({ status: 401 });
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(refresh).not.toHaveBeenCalled();
  });
});

describe('the desktop app signed in to an account', () => {
  beforeEach(() => configureWebsiteApi('https://cloud.example.test/api/'));

  it('sends the account token to the account\'s website and no cookie', async () => {
    setToken('desktop-token');
    signIn();
    const session = getCloudSession();
    expect(session.kind).toBe('bearer');
    await expect(session.authHeader()).resolves.toEqual({ Authorization: 'Bearer desktop-token' });
    expect(websiteApiBase()).toBe('https://cloud.example.test/api');

    const fetchMock = fetchAnswering(200);
    await listCloudWorkflows();
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('https://cloud.example.test/api/workflows', expect.anything());
    expect(sentInit(fetchMock).credentials).toBe('omit');
    expect(authorization(sentInit(fetchMock))).toBe('Bearer desktop-token');
  });

  it('asks for a new token once when the website refuses a lapsed one, and sends that one', async () => {
    setToken('lapsed-token');
    signIn();
    registerTokenRefresher(async () => {
      setToken('fresh-token');
      return 'fresh-token';
    });
    const fetchMock = fetchAnswering(401, 200);
    await expect(listCloudWorkflows()).resolves.toEqual([]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(authorization(sentInit(fetchMock, 0))).toBe('Bearer lapsed-token');
    expect(authorization(sentInit(fetchMock, 1))).toBe('Bearer fresh-token');
  });

  it('sends no Authorization header without a token', async () => {
    await expect(getCloudSession().authHeader()).resolves.toEqual({});
  });
});

describe('the editor inside an MCP host', () => {
  it('holds no credential and lets the host relay the request', async () => {
    setToken('stale-browser-token');
    const request = vi.fn(async () => Response.json({ success: true, data: [] }));
    installMcpRuntime({ request } as unknown as McpCloudRuntime);
    const fetchMock = fetchAnswering(200);

    const session = getCloudSession();
    expect(session.kind).toBe('none');
    await expect(session.authHeader()).resolves.toEqual({});
    await expect(listCloudWorkflows()).resolves.toEqual([]);
    expect(request).toHaveBeenCalledExactlyOnceWith('website', '/workflows', {});
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('is the host\'s even when a desktop account is configured', () => {
    configureWebsiteApi('https://cloud.example.test/api');
    installMcpRuntime({} as McpCloudRuntime);
    expect(getCloudSession().kind).toBe('none');
  });
});
