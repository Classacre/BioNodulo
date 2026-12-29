// Inside an MCP host (Claude, ChatGPT) the host has verified the person's
// account before the editor mounts: the runtime's configuration is its
// /api/me answer. The editor takes the person from it at once. It does not
// ask /api/me a second time: that round trip left the person anonymous until
// it answered, for good when it failed, and a late answer could put the team
// back that the host had just switched away from.
import { renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore, useAtomValue } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AuthUser } from '../auth/authStorage';
import { useCloudConfig } from '../hooks/cloud/useCloudConfig';
import type { RecordValue, WorkbenchHost } from '../mcp/hostUtils';
import { McpCloudRuntime } from '../mcp/cloudRuntime';
import { installMcpRuntime } from '../mcp/runtime';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';

vi.mock('../hooks/cloud/desktopOAuth', () => ({ initDesktopOAuth: vi.fn() }));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(res => { resolve = res; });
  return { promise, resolve };
}

/** The website's /api/me answer for a team, as get_account_info hands it to the host. */
const account = (team: string, extra: RecordValue = {}) => ({
  id: 'user_site', clerkUserId: 'user_clerk', name: 'Ada', email: 'ada@example.org',
  team: { id: team, name: `Lab ${team}`, clerkOrgId: `org_${team}` }, ...extra,
});

/**
 * A host whose get_account_info answers `answer(team)`. A cloud_editor_request
 * for /api/me (the second read this editor must not make) waits until the
 * test lets it answer, with the team the editor started in.
 */
function hostWith(answer: (team: string) => RecordValue = team => account(team)) {
  const late = deferred<void>();
  const tool = vi.fn(async (name: string, args: RecordValue = {}) => {
    if (name === 'get_account_info') return answer(String(args.team_id || 'team_a'));
    if (name === 'cloud_editor_request' && args.path === '/api/me') {
      await late.promise;
      return { status: 200, content_type: 'application/json', body: { success: true, data: account('team_a') } };
    }
    throw new Error(`Unexpected tool ${name} ${String(args.path)}`);
  });
  const host = {
    connect: vi.fn(async () => {}), tool, onOpen: vi.fn(() => () => {}),
    context: vi.fn(async () => {}), message: vi.fn(async () => {}), openLink: vi.fn(async () => {}),
  } as unknown as WorkbenchHost;
  return { host, tool, answerLate: () => late.resolve() };
}

interface Frame { config: CloudConfig | null; user: AuthUser | null }

async function mountInHost(answer?: (team: string) => RecordValue) {
  const { host, tool, answerLate } = hostWith(answer);
  const runtime = new McpCloudRuntime(host);
  await runtime.connect();
  installMcpRuntime(runtime);
  const store = createStore();
  const frames: Frame[] = [];
  const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
  renderHook(() => {
    const { cloudConfig } = useCloudConfig();
    frames.push({ config: cloudConfig, user: useAtomValue(authUserAtom) });
  }, { wrapper });
  await waitFor(() => expect(store.get(cloudConfigAtom)).not.toBeNull());
  return { runtime, store, frames, tool, answerLate };
}

const meRequests = (tool: ReturnType<typeof hostWith>['tool']) =>
  tool.mock.calls.filter(([name, args]) => name === 'cloud_editor_request' && args?.path === '/api/me');

afterEach(() => {
  installMcpRuntime(undefined);
  vi.unstubAllGlobals();
});

describe('the person inside an MCP host', () => {
  it('is the host\'s verified account, by its Clerk id, in the first render that has the config', async () => {
    const { frames, tool } = await mountInHost();
    const withConfig = frames.filter(frame => frame.config);
    expect(withConfig.length).toBeGreaterThan(0);
    for (const frame of withConfig) {
      expect(frame.user).toMatchObject({ id: 'user_clerk', kind: 'account', name: 'Ada' });
    }
    expect(withConfig[0].config?.user).toMatchObject({ id: 'user_site', clerkUserId: 'user_clerk' });
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(meRequests(tool)).toEqual([]);
  });

  it('is named by the website id when the account carries no Clerk id', async () => {
    const { store, tool } = await mountInHost(team => account(team, { clerkUserId: undefined }));
    expect(store.get(authUserAtom)).toMatchObject({ id: 'user_site', kind: 'account', name: 'Ada' });
    expect(meRequests(tool)).toEqual([]);
  });

  it('keeps the team the host switched to', async () => {
    const { runtime, store, answerLate } = await mountInHost();
    // What the host bridge does when the host opens the app for another team.
    store.set(cloudConfigAtom, await runtime.selectTeam('team_b'));
    answerLate();
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(store.get(cloudConfigAtom)?.team?.id).toBe('team_b');
    expect(store.get(authUserAtom)?.id).toBe('user_clerk');
  });
});

describe('the person in the hosted editor', () => {
  it('is still read from /api/me', async () => {
    const asked: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      asked.push(String(url));
      if (String(url).endsWith('/api/config')) {
        return Response.json({ editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey: null, oauth: null });
      }
      return Response.json({ success: true, data: account('team_a') });
    }));
    const store = createStore();
    const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
    renderHook(() => useCloudConfig(), { wrapper });
    await waitFor(() => expect(store.get(authUserAtom)).toMatchObject({ id: 'user_clerk', kind: 'account' }));
    expect(asked.some(url => url.endsWith('/api/me'))).toBe(true);
  });
});
