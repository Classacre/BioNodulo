// The hosted editor's build says which deployment it is for, so the editor
// starts without asking for /api/config; a desktop or self-hosted build asks
// its backend.
import { renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiGet } from '../api/client';
import { getCurrentUser } from '../api/website';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';

vi.mock('../api/client', () => ({ apiGet: vi.fn(), ApiError: class ApiError extends Error {} }));
vi.mock('../api/website', () => ({ getCurrentUser: vi.fn() }));
vi.mock('../hooks/cloud/desktopOAuth', () => ({ initDesktopOAuth: vi.fn() }));

const configRequests = () => vi.mocked(apiGet).mock.calls.filter(([path]) => path === '/api/config');

const desktopConfig: CloudConfig = {
  editorMode: false, user: null, team: null, accountUrl: null, clerkPublishableKey: null, oauth: null,
};

beforeEach(() => {
  vi.resetModules();
  vi.mocked(apiGet).mockReset().mockResolvedValue({});
  vi.mocked(getCurrentUser).mockReset().mockRejectedValue(new Error('Unauthorized'));
  getDefaultStore().set(cloudConfigAtom, null);
});
afterEach(() => {
  vi.unstubAllEnvs();
  getDefaultStore().set(cloudConfigAtom, null);
});

describe('a hosted editor build', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_EDITOR_API_BASE', '/api/editor');
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', ' pk_live_example ');
  });

  it('starts as the cloud editor with its Clerk key, without asking for /api/config', async () => {
    const { boot, takeCloudConfigRequest } = await import('../boot');
    boot();
    await expect(takeCloudConfigRequest()).resolves.toEqual({
      editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey: 'pk_live_example', oauth: null,
    });
    expect(configRequests()).toEqual([]);
  });

  it('has its configuration in the editor at once, and reads the account from the website', async () => {
    const { useCloudConfig } = await import('../hooks/cloud/useCloudConfig');
    const { boot } = await import('../boot');
    boot();
    const { result } = renderHook(() => useCloudConfig());
    await waitFor(() => expect(result.current.editorMode).toBe(true));
    expect(result.current.cloudConfig?.clerkPublishableKey).toBe('pk_live_example');
    await waitFor(() => expect(getCurrentUser).toHaveBeenCalledOnce());
    expect(configRequests()).toEqual([]);
  });

  it('still asks the website for its configuration when the build was not given the Clerk key', async () => {
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', '');
    vi.mocked(apiGet).mockImplementation(async path => (path === '/api/config'
      ? { ...desktopConfig, editorMode: true, clerkPublishableKey: 'pk_from_website' } : {}));
    const { boot, takeCloudConfigRequest } = await import('../boot');
    boot();
    await expect(takeCloudConfigRequest()).resolves.toMatchObject({ editorMode: true, clerkPublishableKey: 'pk_from_website' });
    expect(configRequests()).toHaveLength(1);
  });
});

describe('the hosted build served as an MCP app', () => {
  const hostConfig: CloudConfig = {
    editorMode: true,
    user: { id: 'user_site', clerkUserId: 'user_clerk', name: 'Ada', email: 'ada@example.org' },
    team: { id: 'team_1', name: 'Lab', clerkOrgId: 'org_1' },
    accountUrl: 'https://bionodulo.example', clerkPublishableKey: null, oauth: null,
  };

  beforeEach(async () => {
    vi.stubEnv('VITE_EDITOR_API_BASE', '/api/editor');
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', 'pk_live_example');
    // The real client, so the request goes where an MCP page sends it: to the host.
    const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
    vi.mocked(apiGet).mockImplementation(actual.apiGet);
  });
  afterEach(async () => {
    (await import('../mcp/runtime')).installMcpRuntime(undefined);
  });

  it('asks its host for /api/config, not the build, and so never gets a Clerk key', async () => {
    const request = vi.fn(async (_surface: string, path: string) => new Response(
      JSON.stringify(path === '/api/config' ? hostConfig : {}),
      { status: 200, headers: { 'content-type': 'application/json' } }));
    const { installMcpRuntime } = await import('../mcp/runtime');
    installMcpRuntime({ request } as unknown as Parameters<typeof installMcpRuntime>[0]);
    // As mcp/index.tsx does: the host's verified configuration is in place before the App mounts.
    getDefaultStore().set(cloudConfigAtom, hostConfig);

    const { useCloudConfig } = await import('../hooks/cloud/useCloudConfig');
    const { authUserAtom } = await import('../state/appAtoms');
    const { useAtomValue } = await import('jotai');
    const { result } = renderHook(() => ({ ...useCloudConfig(), person: useAtomValue(authUserAtom) }));
    await waitFor(() => expect(request).toHaveBeenCalledWith('editor', '/api/config', expect.anything()));
    expect(configRequests()).toHaveLength(1);
    // The host verified the account: the person is taken from it, and /api/me is not read again.
    await waitFor(() => expect(result.current.person).toMatchObject({ id: 'user_clerk', kind: 'account' }));
    expect(getCurrentUser).not.toHaveBeenCalled();
    expect(result.current.cloudConfig).toEqual(hostConfig);
    expect(result.current.cloudConfig?.clerkPublishableKey).toBeNull();
  });
});

describe('a desktop or self-hosted build', () => {
  it('asks its backend for /api/config at start-up, and the editor takes that answer', async () => {
    vi.stubEnv('VITE_EDITOR_API_BASE', '');
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', 'pk_ignored_without_a_hosted_build');
    vi.mocked(apiGet).mockImplementation(async path => (path === '/api/config' ? desktopConfig : {}));
    const { boot } = await import('../boot');
    boot();
    expect(configRequests()).toEqual([['/api/config', { anonymous: true }]]);

    const { useCloudConfig } = await import('../hooks/cloud/useCloudConfig');
    const { result } = renderHook(() => useCloudConfig());
    await waitFor(() => expect(result.current.cloudConfig).toEqual(desktopConfig));
    expect(result.current.editorMode).toBe(false);
    expect(configRequests()).toHaveLength(1);
    expect(getCurrentUser).not.toHaveBeenCalled();
  });
});
