// What the desktop app sends to the website: requests of a signed-in cloud
// account, with that account's token, and nothing else. The API clients, the
// stored sign-in and the editor's hooks are the real ones; the network is a
// stand-in that writes down everything that leaves the page.
import { act, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { streamAIChat } from '../api/aiChat';
import { apiGet } from '../api/client';
import { listCloudFiles } from '../api/cloudFileList';
import { configureWebsiteApi } from '../api/session';
import { getCloudCredits, getCurrentUser, inviteCollaborator, WebsiteApiError, websiteRequest } from '../api/website';
import { clearToken, setAuthSession, setAuthUser, setToken } from '../auth/authStorage';
import { useCloudCredits } from '../features/cloudRuns/useCloudCredits';
import { useCloudRunMonitor } from '../features/cloudRuns/useCloudRunMonitor';
import { useCloudConfig } from '../hooks/cloud/useCloudConfig';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { authUserAtom, cloudAccountAtom, cloudAccountReadyAtom, cloudConfigAtom } from '../state/appAtoms';
import { node, workflow } from './helpers/roomHost';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const WEBSITE = 'https://website.test';
const ada = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
const grace = { id: 'u_1', name: 'Grace', color: '#654321', kind: 'guest' as const };
const SIGN_IN_FIRST = 'Sign in to BioNodulo Cloud first.';
const store = getDefaultStore();

interface Sent { method: string; url: string; authorization: string | null; init: RequestInit }
let sent: Sent[] = [];
let answer: (request: Sent) => Response | undefined;
const toWebsite = () => sent.filter(request => request.url.startsWith(WEBSITE));

beforeEach(() => {
  sent = [];
  answer = () => undefined;
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const request: Sent = {
      method: init.method ?? 'GET', url: String(input), authorization: new Headers(init.headers).get('Authorization'), init,
    };
    sent.push(request);
    return answer(request) ?? Response.json({ success: true, data: [] });
  }));
  configureWebsiteApi(`${WEBSITE}/api`);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  configureWebsiteApi(null);
  store.set(authUserAtom, null);
  store.set(cloudConfigAtom, null);
  store.set(cloudAccountAtom, null);
});

const asAccount = () => { setToken('ACCOUNT'); setAuthUser(ada); };
const asGuest = () => { setToken('GUEST-TOKEN'); setAuthUser(grace); };

describe.each([['a guest', asGuest], ['nobody', clearToken]])('with %s stored', (_who, enter) => {
  beforeEach(enter);

  it('no request leaves for the website, and each caller gets what a 401 gives it', async () => {
    await expect(getCloudCredits()).resolves.toBeNull();
    for (const ask of [listCloudFiles, getCurrentUser, () => inviteCollaborator('eve@example.test')]) {
      const error = await ask().then(() => null, reason => reason);
      expect(error).toBeInstanceOf(WebsiteApiError);
      expect(error).toMatchObject({ status: 401, message: SIGN_IN_FIRST });
    }
    expect((await websiteRequest('/billing/estimate', { method: 'POST', body: '{}' })).status).toBe(401);
    expect(sent).toEqual([]);
  });

  it('the reason is in the language of the editor', async () => {
    await setLanguage('es');
    await expect(getCurrentUser()).rejects.toMatchObject({ message: 'Inicia sesión en BioNodulo Cloud primero.' });
  });

  it('the assistant gets no token to pass on', async () => {
    answer = () => new Response('data: {"type":"reply","content":"hi"}\n\ndata: [DONE]\n\n', { headers: { 'Content-Type': 'text/event-stream' } });
    await streamAIChat({ message: 'hi' }, () => undefined);
    expect(sent.map(({ url, authorization }) => [url, authorization])).toEqual([['/api/ai/chat/stream', null]]);
  });
});

describe('with a cloud account stored', () => {
  beforeEach(asAccount);

  it('a request goes to the website with that account\'s token, no cookie and no redirect', async () => {
    setAuthSession({ token: 'OWN-BACKEND', user: grace });
    await listCloudFiles();
    expect(sent.map(({ url, authorization }) => [url, authorization])).toEqual([[`${WEBSITE}/api/files`, 'Bearer ACCOUNT']]);
    expect(sent[0].init).toMatchObject({ credentials: 'omit', redirect: 'error' });
  });

  it('a tunnel\'s host never gets it', async () => {
    const base = 'https://anyone.trycloudflare.com';
    await apiGet('/collab/rooms', { collabHost: { base, guest: null } });
    await apiGet('/collab/rooms', { collabHost: { base, guest: { token: 'FROM-THAT-HOST', user: grace } } });
    expect(sent.map(({ url, authorization }) => [url, authorization])).toEqual([
      [`${base}/api/collab/rooms`, null], [`${base}/api/collab/rooms`, 'Bearer FROM-THAT-HOST'],
    ]);
  });

  it('the assistant passes on the account\'s token, not the one the own backend issued', async () => {
    setAuthSession({ token: 'OWN-BACKEND', user: grace });
    answer = () => new Response('data: {"type":"reply","content":"hi"}\n\ndata: [DONE]\n\n', { headers: { 'Content-Type': 'text/event-stream' } });
    await streamAIChat({ message: 'hi' }, () => undefined);
    expect(sent.map(({ url, authorization }) => [url, authorization])).toEqual([['/api/ai/chat/stream', 'Bearer ACCOUNT']]);
  });
});

describe('a signed-in desktop editor that is only worked in', () => {
  const PATIENTS = 'C:/Users/ada/data/patients.csv';
  const PASSWORD = 'correct horse battery';

  /** The hooks of App.tsx that know the website, wired as there. */
  function useEditor() {
    const { cloudConfig, editorMode } = useCloudConfig();
    const tabs = useWorkflow();
    const user = useAtomValue(authUserAtom);
    useCloudCredits({
      eligible: useAtomValue(cloudAccountReadyAtom), teamId: cloudConfig?.team?.id ?? null, accountId: editorMode ? null : user?.id ?? null,
    });
    useCloudRunMonitor({
      editorMode, cloudConfig, cloudInviteSession: null, cloudLogsKey: null, activeWorkflow: tabs.activeWorkflow, t: ((key: string) => key) as never,
    });
    return tabs;
  }

  /** Two local tabs, edited, one added, one closed, and a quarter of an hour. */
  async function work() {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    answer = ({ url }) => {
      if (url.endsWith('/api/config')) {
        return Response.json({
          editorMode: false, user: null, team: null, accountUrl: `${WEBSITE}/`, clerkPublishableKey: null, oauth: null, tunnelGuest: false,
        });
      }
      if (url.endsWith('/billing/credits')) return Response.json({ remaining: 12, monthlyCredits: 20, usedCredits: 8, plan: 'team' });
      return undefined;
    };
    configureWebsiteApi(null);
    const editor = renderHook(() => useEditor());
    await waitFor(() => expect(store.get(cloudConfigAtom)?.accountUrl).toBeTruthy());
    const secret = workflow('local-1', 'Trial of new drug', [node('read', { path: PATIENTS, password: PASSWORD }), node('b')]);
    act(() => { editor.result.current.addWorkflow(secret); });
    act(() => { editor.result.current.addWorkflow(workflow('local-2', 'Second study', [node('c')])); });
    for (let edit = 0; edit < 3; edit += 1) {
      act(() => { editor.result.current.workflows.forEach((_wf, index) => editor.result.current.editWorkflow(index, { description: `note ${edit}` })); });
      await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
    }
    act(() => { editor.result.current.addTab(); });
    act(() => { editor.result.current.closeTabs([editor.result.current.workflows[1].id]); });
    await act(async () => { await vi.advanceTimersByTimeAsync(15 * 60_000); });
    const names = editor.result.current.workflows.map(wf => wf.name);
    editor.unmount();
    return names;
  }

  it('sends the website its requests for the credits and nothing else', async () => {
    asAccount();
    store.set(authUserAtom, ada);
    expect(await work()).toContain('Second study');

    const requests = toWebsite();
    expect(new Set(requests.map(({ method, url }) => `${method} ${url}`))).toEqual(new Set([`GET ${WEBSITE}/api/billing/credits`]));
    expect(requests.length).toBeGreaterThanOrEqual(3);
    expect(requests.length).toBeLessThanOrEqual(4);
    const everything = JSON.stringify(requests);
    for (const secret of ['Trial of new drug', 'Second study', 'patients.csv', PASSWORD, 'note ', 'local-']) expect(everything).not.toContain(secret);
    expect(requests.every(({ init }) => init.body === undefined)).toBe(true);
  });

  it.each([['a guest', asGuest, grace], ['nobody', clearToken, null]])('sends it nothing for %s', async (_who, enter, user) => {
    enter();
    store.set(authUserAtom, user);
    await work();
    expect(toWebsite()).toEqual([]);
  });
});
