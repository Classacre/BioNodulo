import { act, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getCollabHost } from '../api/remoteBase';
import { setAuthSession, setAuthUser, getToken } from '../auth/authStorage';
import { collabSessionReducer, useCollabSession, type CollabSessionEvent } from '../collab/session/useCollabSession';
import { cloudInviteTransport, localRoomTransport, type SessionShell } from '../collab/session/transports';
import { noteShared } from '../collab/sharedHere';
import { CLOUD_HOST } from '../collab/shareLinks';
import { activeModalAtom } from '../features/modals/modalRegistry';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabRequestsAtom, collabSessionAtom, IDLE_COLLAB_SESSION, requestCollab, useCollabBackendSwitch, useCollabShare,
  type CollabSessionState,
} from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { openWorkflowAtom, openWorkflowNamesAtom } from '../state/openTab';
import type { Workflow } from '../types';
import '../i18n';

const api = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(message: string, readonly status: number, readonly statusText: string, readonly body: unknown) { super(message); }
  }
  return { ApiError, apiPost: vi.fn(), apiGet: vi.fn(), apiDelete: vi.fn() };
});
const website = vi.hoisted(() => ({ call: vi.fn() }));
const settings = vi.hoisted(() => ({ values: {} as Record<string, unknown>, setSetting: vi.fn() }));

vi.mock('../api/client', () => api);
vi.mock('../api/website', () => website);
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
// The link the page was opened with.
const page = vi.hoisted(() => ({ link: null as { workflowId: string; inviteToken: string } | null }));
vi.mock('../state/collabSession', async importOriginal => {
  const actual = await importOriginal<typeof import('../state/collabSession')>();
  return { ...actual, get initialCollabLink() { return page.link; } };
});
vi.mock('../settings/store', () => ({
  useSettingsReady: () => true,
  getSetting: (key: string) => settings.values[key] ?? false,
  setSetting: (key: string, value: unknown) => { settings.values[key] = value; settings.setSetting(key, value); },
}));

const store = getDefaultStore();
const session = () => store.get(collabSessionAtom);
const toasts = () => getNotificationsSnapshot().map(toast => ({ tone: toast.tone, title: toast.title, message: toast.message }));

function workflow(id = 'wf-open'): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name: 'Open', description: '', nodes: [], edges: [], outputs: {} };
}

/** The editor around the session: one tab on screen. */
function editor(openCloudWorkflow = vi.fn(async () => true)) {
  const state = { tab: workflow() };
  const openRoomTab = vi.fn<SessionShell['openRoomTab']>();
  const hostedRooms = vi.fn<SessionShell['hostedRooms']>(() => []);
  const shell: SessionShell = { getWorkflow: () => state.tab, openRoomTab, openCloudWorkflow, hostedRooms };
  return { shell, state, openCloudWorkflow, openRoomTab, hostedRooms };
}

const signedIn = { id: 'user-1', name: 'Ada', color: '#123456' };
const cloudEditor = { editorMode: true, user: { id: 'user-1' } } as unknown as CloudConfig;
const localHost = { editorMode: false, user: null } as unknown as CloudConfig;

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  dismissAllNotifications();
  settings.values = {};
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, null);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
  store.set(activeModalAtom, null);
  store.set(cloudConfigAtom, localHost);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: vi.fn().mockResolvedValue(undefined) } });
});

describe('the session reducer', () => {
  const run = (events: CollabSessionEvent[], from: CollabSessionState = IDLE_COLLAB_SESSION) => events.reduce(collabSessionReducer, from);
  const target = { workflowId: 'wf-room', inviteToken: 'inv' };

  it('goes from idle through sign-in and joining to active, and back to idle on leave', () => {
    const pending = run([{ type: 'authRequired', action: { type: 'join', target } }]);
    expect(pending).toMatchObject({ status: 'authPending', pending: { type: 'join', target } });
    const joining = run([{ type: 'started' }], pending);
    expect(joining).toMatchObject({ status: 'joining', pending: null });
    const active = run([{ type: 'opened', invite: target, publicBaseUrl: 'https://a.trycloudflare.com' }], joining);
    expect(active).toEqual({
      status: 'active', host: null, pending: null, invite: target, shared: [target.workflowId], joined: null,
      publicBaseUrl: 'https://a.trycloudflare.com', cloudLink: null,
    });
    expect(run([{ type: 'left' }], active)).toEqual(IDLE_COLLAB_SESSION);
  });

  it('remembers, until the next session is asked for, that the host ended the last one', () => {
    const active = run([{ type: 'started' }, { type: 'opened' }]);
    const ended = run([{ type: 'left', endedByHost: true }], active);
    expect(ended).toEqual({ ...IDLE_COLLAB_SESSION, endedByHost: true });
    expect(run([{ type: 'started' }], ended).endedByHost).toBeUndefined();
    expect(run([{ type: 'authRequired', action: { type: 'create' } }], ended).endedByHost).toBeUndefined();
    expect(run([{ type: 'left' }], active)).toEqual(IDLE_COLLAB_SESSION);
  });

  it('returns to idle when sign-in is cancelled or the room cannot be opened', () => {
    expect(run([{ type: 'authRequired', action: { type: 'create' } }, { type: 'authCancelled' }])).toEqual(IDLE_COLLAB_SESSION);
    expect(run([{ type: 'started' }, { type: 'failed' }])).toEqual(IDLE_COLLAB_SESSION);
    expect(run([{ type: 'started' }, { type: 'cancelled' }])).toEqual(IDLE_COLLAB_SESSION);
  });

  it('keeps an open session through a second link request, a join that is given up or refused and a stray cancel', () => {
    const active = run([{ type: 'started' }, { type: 'opened', cloudLink: { workflowId: 'wf', link: 'https://x/1', id: 'invite' } }]);
    expect(run([{ type: 'started' }], active)).toEqual(active);
    expect(run([{ type: 'started' }, { type: 'cancelled' }], active)).toEqual(active);
    expect(run([{ type: 'started' }, { type: 'failed' }], active)).toEqual(active);
    expect(run([{ type: 'authCancelled' }], active)).toEqual(active);
    // A new link replaces the old one and keeps the rest.
    expect(run([{ type: 'opened', cloudLink: { workflowId: 'wf', link: 'https://x/2', id: 'invite' } }], active).cloudLink?.link).toBe('https://x/2');
  });

  it('keeps the role in the joined room current, and nothing else changes with it', () => {
    const joined = { workflowId: 'wf-room', role: 'editor' };
    const active = run([{ type: 'started' }, { type: 'opened', invite: target, joined }]);
    expect(run([{ type: 'roleRead', workflowId: 'wf-room', role: 'viewer' }], active))
      .toEqual({ ...active, joined: { workflowId: 'wf-room', role: 'viewer' } });
    // The same role, another room, and a session without a joined room: the state is the same object.
    expect(run([{ type: 'roleRead', workflowId: 'wf-room', role: 'editor' }], active)).toBe(active);
    expect(run([{ type: 'roleRead', workflowId: 'wf-other', role: 'viewer' }], active)).toBe(active);
    expect(run([{ type: 'roleRead', workflowId: 'wf-room', role: 'viewer' }])).toBe(IDLE_COLLAB_SESSION);
  });

  it('forgets whose guest the person was when they open a room of their own in the hosted editor, and not on a rejoin', () => {
    const joined = { workflowId: 'wf-room', role: 'viewer' };
    const active = run([{ type: 'opened', joined }]);
    expect(run([{ type: 'opened', joined: null, cloudLink: { workflowId: 'wf-own', link: 'https://x/1', id: 'invite' } }], active).joined).toBeNull();
    expect(run([{ type: 'opened' }], active).joined).toEqual(joined);
  });

  it('closes the room while a rejected token waits for a new sign-in', () => {
    const active = run([{ type: 'started' }, { type: 'opened' }]);
    expect(run([{ type: 'authRequired', action: { type: 'create' } }], active).status).toBe('authPending');
  });
});

describe('the local transport', () => {
  it('creates a room, stores a starting point for guests, and hands out a link through the tunnel', async () => {
    const { shell } = editor();
    api.apiPost.mockImplementation(async (path: string) => {
      if (path === '/api/collab/rooms') return { workflow_id: 'wf-open', invite_token: 'inv-1', role: 'owner', public_url: null };
      if (path === '/api/collab/tunnel') return { public_url: 'https://calm-river.trycloudflare.com' };
      return {};
    });
    const { t } = (await import('../i18n')).default;

    const opened = await localRoomTransport.create(shell, t);
    expect(opened).toEqual({ invite: { workflowId: 'wf-open', inviteToken: 'inv-1' }, publicBaseUrl: 'https://calm-river.trycloudflare.com' });
    expect(api.apiPost.mock.calls.map(call => call[0])).toEqual(['/api/collab/rooms', '/api/collab/tunnel', '/api/collab/workflows/wf-open/snapshot']);
    // The starting point fills an empty room only: a room people worked in is not replaced by the host's tab.
    // It names the parameters and the comments, also when there are none.
    expect(api.apiPost.mock.calls[2][1]).toEqual({ workflow: { ...workflow(), parameters: [], comments: [] }, only_if_empty: true });
    const copied = vi.mocked(navigator.clipboard.writeText).mock.calls[0][0];
    expect(copied).toContain('/j#h=https%3A%2F%2Fcalm-river.trycloudflare.com&w=wf-open&i=inv-1');
    expect(store.get(activeModalAtom)?.id).toBe('share');
    expect(toasts()).toEqual([{ tone: 'success', title: 'Collaboration link copied', message: 'Share it with collaborators while this app is running.' }]);
  });

  it('joins a room by asking the backend first, then bringing the room\'s workflow on screen in a tab of its own', async () => {
    const { shell, state, openRoomTab } = editor();
    api.apiPost.mockImplementation(async () => {
      // Nothing on screen has changed while the backend is being asked.
      expect(openRoomTab).not.toHaveBeenCalled();
      return { workflow_id: 'wf-room', role: 'viewer' };
    });
    const { t } = (await import('../i18n')).default;
    const opened = await localRoomTransport.join({ workflowId: 'wf-room', inviteToken: 'inv' }, shell, t);
    expect(api.apiPost).toHaveBeenCalledWith('/api/collab/rooms/join', { workflow_id: 'wf-room', invite_token: 'inv' }, { collabHost: null });
    expect(openRoomTab).toHaveBeenCalledWith('wf-room', { own: false });
    // The tab on screen is not turned into the room's workflow.
    expect(state.tab.id).toBe('wf-open');
    expect(opened).toEqual({
      host: null, invite: { workflowId: 'wf-room', inviteToken: 'inv' }, joined: { workflowId: 'wf-room', role: 'viewer' },
    });
    expect(toasts()).toContainEqual(expect.objectContaining({ title: 'Joined collaboration', message: 'Connected as Viewer.' }));
  });

  it('opens no tab for a join the backend refuses', async () => {
    const { shell, openRoomTab } = editor();
    api.apiPost.mockRejectedValue(new Error('Invalid or expired collaboration invite'));
    const { t } = (await import('../i18n')).default;
    await expect(localRoomTransport.join({ workflowId: 'wf-room', inviteToken: 'bad' }, shell, t)).rejects.toThrow('Invalid or expired');
    expect(openRoomTab).not.toHaveBeenCalled();
  });

  it('treats the owner of a workflow who follows a link to it as its host', async () => {
    const { shell, openRoomTab } = editor();
    api.apiPost.mockResolvedValue({ workflow_id: 'wf-open', role: 'owner' });
    const { t } = (await import('../i18n')).default;
    const opened = await localRoomTransport.join({ workflowId: 'wf-open', inviteToken: 'inv' }, shell, t);
    expect(openRoomTab).toHaveBeenCalledWith('wf-open', { own: true });
    expect(opened?.joined).toBeNull();
  });
});

describe('the end of a session on the local transport', () => {
  it('ends the rooms the person hosts when they leave, and none when the host ended it', () => {
    const host = editor();
    host.hostedRooms.mockReturnValue(['wf-a', 'wf-b']);
    api.apiPost.mockResolvedValue({ ended: ['wf-a', 'wf-b'] });
    localRoomTransport.leave(host.shell, { endedByHost: false });
    expect(api.apiPost).toHaveBeenCalledWith('/api/collab/rooms/end', { workflow_ids: ['wf-a', 'wf-b'] }, { collabHost: null });

    api.apiPost.mockClear();
    localRoomTransport.leave(host.shell, { endedByHost: true });
    host.hostedRooms.mockReturnValue([]);
    localRoomTransport.leave(host.shell, { endedByHost: false });
    expect(api.apiPost).not.toHaveBeenCalled();
  });

  /** Makes a link for each workflow, as the person does from its tab. */
  async function share(host: ReturnType<typeof editor>, ...ids: string[]) {
    const { t } = (await import('../i18n')).default;
    api.apiPost.mockImplementation(async (path: string, body: { workflow_id?: string }) => (
      path === '/api/collab/rooms' ? { workflow_id: body.workflow_id, invite_token: 'inv', role: 'editor', public_url: null } : {}));
    for (const id of ids) {
      host.state.tab = { ...workflow(id), name: `Name of ${id}` };
      await localRoomTransport.create(host.shell, t);
    }
    api.apiPost.mockReset();
  }
  const named = () => api.apiPost.mock.calls.filter(call => call[0] === '/api/collab/rooms/end').map(call => (call[1] as { workflow_ids: string[] }).workflow_ids);

  it('ends every workflow a link was made for, also one whose tab is closed or whose page was loaded again', async () => {
    const host = editor();
    await share(host, 'wf-a', 'wf-b');
    // The tab of wf-a is closed: no room of it is open here any more. Another page knows both all the same.
    const later = editor();
    later.hostedRooms.mockReturnValue(['wf-b', 'wf-c']);
    api.apiPost.mockResolvedValue({ ended: ['wf-a', 'wf-b', 'wf-c'] });
    expect(await localRoomTransport.leave(later.shell, { endedByHost: false })).toEqual([]);
    expect(named()).toEqual([['wf-b', 'wf-c', 'wf-a']]);
    // Ended is ended.
    later.hostedRooms.mockReturnValue([]);
    expect(await localRoomTransport.leave(later.shell, { endedByHost: false })).toEqual([]);
    expect(named()).toHaveLength(1);
  });

  it('answers the names of those that were not ended, and names them again at the next stop', async () => {
    const host = editor();
    await share(host, 'wf-a', 'wf-b');
    api.apiPost.mockResolvedValue({ ended: ['wf-a'] });
    expect(await localRoomTransport.leave(host.shell, { endedByHost: false })).toEqual(['Name of wf-b']);
    api.apiPost.mockRejectedValue(new api.ApiError('expired', 401, 'Unauthorized', null));
    expect(await localRoomTransport.leave(host.shell, { endedByHost: false })).toEqual(['Name of wf-b']);
    expect(named()).toEqual([['wf-a', 'wf-b'], ['wf-b']]);
  });

  it('names no room of somebody else that the backend left alone, also when the first request failed', async () => {
    // A guest of two rooms: the editor takes the one joined first for their own.
    const guest = editor();
    guest.hostedRooms.mockReturnValue(['wf-theirs']);
    store.set(openWorkflowNamesAtom, { 'wf-theirs': 'Theirs' });
    api.apiPost.mockResolvedValue({ ended: [] });
    expect(await localRoomTransport.leave(guest.shell, { endedByHost: false })).toEqual([]);

    // Without an answer nobody knows whose it is, so the next try names it too, although its tab is out of the room.
    api.apiPost.mockRejectedValue(new Error('No answer'));
    expect(await localRoomTransport.leave(guest.shell, { endedByHost: false })).toEqual(['Theirs']);
    guest.hostedRooms.mockReturnValue([]);
    api.apiPost.mockResolvedValue({ ended: [] });
    expect(await localRoomTransport.leave(guest.shell, { endedByHost: false })).toEqual([]);
    expect(named()).toEqual([['wf-theirs'], ['wf-theirs'], ['wf-theirs']]);
    // Answered is settled.
    expect(await localRoomTransport.leave(guest.shell, { endedByHost: false })).toEqual([]);
    expect(named()).toHaveLength(3);
  });

  it('leaves out an id no room can have, for which the backend would refuse the whole request', async () => {
    const host = editor();
    host.hostedRooms.mockReturnValue(['my reads/2026', 'wf-a']);
    api.apiPost.mockResolvedValue({ ended: ['wf-a'] });
    expect(await localRoomTransport.leave(host.shell, { endedByHost: false })).toEqual([]);
    expect(named()).toEqual([['wf-a']]);
  });

  it('counts a workflow as shared as soon as its link lets people in, also when a later step fails', async () => {
    const host = editor();
    const { t } = (await import('../i18n')).default;
    api.apiPost.mockImplementation(async (path: string) => {
      if (path === '/api/collab/rooms') return { workflow_id: 'wf-open', invite_token: 'inv', role: 'editor', public_url: 'https://a.trycloudflare.com' };
      if (path.endsWith('/snapshot')) throw new Error('No answer');
      return {};
    });
    await expect(localRoomTransport.create(host.shell, t)).rejects.toThrow('No answer');
    api.apiPost.mockReset();
    api.apiPost.mockResolvedValue({ ended: ['wf-open'] });
    await localRoomTransport.leave(host.shell, { endedByHost: false });
    expect(named()).toEqual([['wf-open']]);
  });
});

describe('the cloud transport', () => {
  it('says which passwords the link it made shows, unless the Share dialog does', async () => {
    const { shell } = editor();
    website.call.mockResolvedValue({ link: 'https://cloud.example/build?workflow=wf-open&invite=bni_1', token: 'bni_1' });
    const { t } = (await import('../i18n')).default;
    const step = { id: 's', type: 's3_download', position: [0, 0] as [number, number], params: { secret_key: 'typed' }, ui: { title: 'Fetch' } };
    store.set(openWorkflowAtom, { ...workflow(), nodes: [step] });
    await cloudInviteTransport.create(shell, t);
    const [warning] = toasts().filter(toast => toast.tone === 'warning');
    expect(warning.message).toContain('Fetch: ');
    expect(warning.message).not.toContain('typed');

    dismissAllNotifications();
    store.set(activeModalAtom, { id: 'share', args: undefined });
    await cloudInviteTransport.create(shell, t);
    store.set(activeModalAtom, null);
    store.set(openWorkflowAtom, { ...workflow(), nodes: [{ ...step, params: { secret_key: '' } }] });
    await cloudInviteTransport.create(shell, t);
    store.set(openWorkflowAtom, null);
    expect(toasts().filter(toast => toast.tone === 'warning')).toEqual([]);
  });

  it('makes a share link for the workflow on screen and offers to invite teammates', async () => {
    const { shell } = editor();
    website.call.mockResolvedValue({ link: 'https://cloud.example/build?workflow=wf-open&invite=bni_1', token: 'bni_1' });
    const { t } = (await import('../i18n')).default;
    const opened = await cloudInviteTransport.create(shell, t);
    expect(website.call).toHaveBeenCalledWith('/collab/invites', expect.objectContaining({ body: JSON.stringify({ workflowId: 'wf-open', role: 'editor' }) }));
    // On a workflow of their own the person is nobody's guest.
    expect(opened).toEqual({ joined: null, cloudLink: { workflowId: 'wf-open', link: 'https://cloud.example/build?workflow=wf-open&invite=bni_1' } });
    expect(api.apiPost).not.toHaveBeenCalled();
    expect(store.get(activeModalAtom)?.id).toBe('invite');
  });

  it('says until when the link works, and that it lets people edit, not run', async () => {
    const { shell } = editor();
    const expiresAt = new Date(Date.now() + 30 * 24 * 3600_000).toISOString();
    website.call.mockResolvedValue({ id: 'invite-1', link: 'https://cloud.example/l', token: 'bni_1', expiresInHours: 720, expiresAt });
    const i18n = (await import('../i18n')).default;
    const opened = await cloudInviteTransport.create(shell, i18n.t);
    // The Share dialog names the day, and cancels the link by its id.
    expect(opened.cloudLink).toEqual({ workflowId: 'wf-open', link: 'https://cloud.example/l', id: 'invite-1', expiresAt });
    const day = new Intl.DateTimeFormat('en', { dateStyle: 'long' }).format(new Date(expiresAt));
    expect(toasts()[0].message).toBe(`Share link copied — anyone who opens it can edit this workflow, until ${day}.`);

    // A website from before links always ended.
    dismissAllNotifications();
    website.call.mockResolvedValue({ id: 'invite-1', link: 'https://cloud.example/l', token: 'bni_1', expiresInHours: null });
    await cloudInviteTransport.create(shell, i18n.t);
    expect(toasts()[0].message).toBe('Share link copied — anyone who opens it can edit this workflow.');
  });

  it('still opens the room for the team when the link cannot be made, and stays in the Share dialog that asked', async () => {
    const { shell } = editor();
    store.set(activeModalAtom, { id: 'share', args: undefined });
    website.call.mockRejectedValue(new Error('Only the owner can create share links'));
    const { t } = (await import('../i18n')).default;
    expect(await cloudInviteTransport.create(shell, t)).toEqual({ joined: null });
    expect(store.get(activeModalAtom)?.id).toBe('share');
    expect(toasts()).toContainEqual(expect.objectContaining({ tone: 'info', message: 'Live collaboration is on. Invite teammates to edit together.' }));
  });

  it('joins by opening the team workflow, and gives up when it cannot be opened', async () => {
    const { t } = (await import('../i18n')).default;
    const opens = editor();
    expect(await cloudInviteTransport.join({ workflowId: 'wf-team' }, opens.shell, t)).toEqual({});
    expect(opens.openCloudWorkflow).toHaveBeenCalledWith('wf-team');
    const refused = editor(vi.fn(async () => false));
    expect(await cloudInviteTransport.join({ workflowId: 'wf-gone' }, refused.shell, t)).toBeNull();
    expect(toasts()).toContainEqual(expect.objectContaining({ tone: 'error', title: 'Could not join collaboration' }));
  });
});

describe('a session in the editor', () => {
  const mount = (transport = localRoomTransport, host = editor()) => ({
    host,
    ...renderHook(() => useCollabSession({ shell: host.shell, transport })),
  });
  const rooms = (answer: () => Promise<unknown>) => api.apiPost.mockImplementation(async (path: string) => {
    if (path === '/api/collab/rooms') return answer();
    if (path === '/api/collab/tunnel') return { public_url: null };
    return {};
  });
  const room = { workflow_id: 'wf-open', invite_token: 'inv-1', role: 'owner', public_url: null };

  it('asks a person who is not signed in to sign in, and creates the room once they have', async () => {
    rooms(async () => room);
    api.apiGet.mockRejectedValue(new api.ApiError('no token', 401, 'Unauthorized', null));
    const { result } = mount();
    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(session().status).toBe('authPending'));
    expect(result.current.authDialog.open).toBe(true);
    expect(api.apiPost).not.toHaveBeenCalled();

    // The dialog signed them in.
    act(() => {
      setAuthSession({ token: 'e30.e30.sig', user: signedIn });
      result.current.authDialog.onLogin('Ada');
    });
    await waitFor(() => expect(session().status).toBe('active'));
    expect(result.current.authDialog.open).toBe(false);
    expect(session().invite).toEqual({ workflowId: 'wf-open', inviteToken: 'inv-1' });
  });

  it('returns to idle when the sign-in dialog is closed without signing in', async () => {
    const { result } = mount();
    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(result.current.authDialog.open).toBe(true));
    act(() => result.current.authDialog.onClose());
    expect(session()).toEqual(IDLE_COLLAB_SESSION);
    expect(result.current.authDialog.open).toBe(false);
  });

  it('keeps the sign-in dialog open when the host rejects the token while creating a link', async () => {
    store.set(authUserAtom, signedIn);
    setAuthSession({ token: 'e30.e30.sig', user: signedIn });
    api.apiGet.mockResolvedValue({ user_id: 'user-1', name: 'Ada' });
    rooms(async () => { throw new api.ApiError('expired', 401, 'Unauthorized', null); });
    const { result } = mount();

    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(result.current.authDialog.open).toBe(true));
    // The session stays wanted, so nothing closes the dialog again, and the action waits for the new sign-in.
    await act(async () => { await Promise.resolve(); });
    expect(result.current.authDialog.open).toBe(true);
    expect(session()).toMatchObject({ status: 'authPending', pending: { type: 'create' } });
    expect(getToken()).toBeNull();
    expect(store.get(authUserAtom)).toBeNull();
    expect(toasts()).toEqual([]);

    // Signing in again runs the create that waited, once.
    rooms(async () => room);
    act(() => {
      setAuthSession({ token: 'e30.e30.sig2', user: signedIn });
      result.current.authDialog.onLogin('Ada');
    });
    await waitFor(() => expect(session().status).toBe('active'));
    expect(api.apiPost.mock.calls.filter(call => call[0] === '/api/collab/rooms')).toHaveLength(2);
  });

  it('runs a create that waits in the hosted editor as soon as the account is read again, with the dialog still open', async () => {
    const account = { ...signedIn, kind: 'account' as const };
    store.set(cloudConfigAtom, cloudEditor);
    store.set(authUserAtom, account);
    setAuthUser(account);
    rooms(async () => { throw new api.ApiError('expired', 401, 'Unauthorized', null); });
    const { result } = mount();
    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(result.current.authDialog.open).toBe(true));
    expect(result.current.authDialog.name).toBe('');
    expect(store.get(authUserAtom)).toBeNull();

    rooms(async () => room);
    act(() => {
      setAuthUser(account);
      store.set(authUserAtom, account);
    });
    await waitFor(() => expect(session().status).toBe('active'));
    expect(api.apiPost.mock.calls.filter(call => call[0] === '/api/collab/rooms')).toHaveLength(2);
  });

  it("shows the host's reason and keeps the identity when the host refuses this person", async () => {
    store.set(authUserAtom, signedIn);
    setAuthSession({ token: 'e30.e30.sig', user: signedIn });
    api.apiGet.mockResolvedValue({ user_id: 'user-1', name: 'Ada' });
    rooms(async () => { throw new api.ApiError('HTTP 403', 403, 'Forbidden', { detail: 'Only the owner can create share links' }); });
    const { result } = mount();
    act(() => requestCollab({ type: 'create' }));
    await waitFor(() => expect(toasts()).toHaveLength(1));
    expect(toasts()[0]).toEqual({ tone: 'error', title: 'Could not create collaboration link', message: 'Only the owner can create share links' });
    expect(session()).toEqual(IDLE_COLLAB_SESSION);
    expect(getToken()).toBe('e30.e30.sig');
    expect(result.current.authDialog.open).toBe(false);
  });

  describe('and the host a desktop link names', () => {
    const TUNNEL = 'https://calm-river.trycloudflare.com';
    const linkTo = (base: string, workflowId: string) => ({ workflowId, inviteToken: 'inv', host: { base, guest: null } });
    const followLink = (base: string, workflowId: string) => act(() => requestCollab({ type: 'join', target: linkTo(base, workflowId) }));
    const guest = (id: string) => ({ token: `${id}-token`, user: { id, name: 'Grace', color: '#654321', kind: 'guest' as const } });
    const signIn = () => {
      store.set(authUserAtom, signedIn);
      setAuthSession({ token: 'e30.e30.sig', user: signedIn });
      api.apiGet.mockResolvedValue({ user_id: 'user-1', name: 'Ada' });
    };
    type Mounted = ReturnType<typeof mount>['result'];
    const asked = (result: Mounted) => waitFor(() => expect(result.current.authDialog.room).toBeDefined());
    /** The dialog got a guest token from the host. */
    const nameGiven = (result: Mounted, id = 'guest-1') => {
      const { target, onGuest } = result.current.authDialog.room!;
      act(() => onGuest(target, guest(id)));
    };
    const hostLetsIn = () => api.apiPost.mockImplementation(async (_path: string, body: { workflow_id: string }) => {
      if (body.workflow_id === 'wf-gone') throw new Error('gone');
      return { workflow_id: body.workflow_id, role: 'editor' };
    });

    it('is asked nothing before the person has given a name, also when they are signed in here', async () => {
      signIn();
      hostLetsIn();
      const { result } = mount();
      followLink(TUNNEL, 'wf-room');
      await asked(result);
      expect(result.current.authDialog).toMatchObject({ open: true, room: { name: 'Ada', target: linkTo(TUNNEL, 'wf-room') } });
      expect(session().status).toBe('authPending');
      expect(api.apiPost).not.toHaveBeenCalled();
      // Who this person is on their own backend is no question for this room.
      expect(api.apiGet).not.toHaveBeenCalled();

      nameGiven(result);
      await waitFor(() => expect(session().status).toBe('active'));
      expect(result.current.authDialog.open).toBe(false);
      const host = { base: TUNNEL, guest: guest('guest-1') };
      expect(api.apiPost.mock.calls).toEqual([['/api/collab/rooms/join', { workflow_id: 'wf-room', invite_token: 'inv' }, { collabHost: host }]]);
      expect(session()).toMatchObject({ host, joined: { workflowId: 'wf-room', role: 'editor' } });
      expect(getCollabHost()).toEqual(host);
      expect(api.apiGet).not.toHaveBeenCalled();
    });

    it('signs nobody out by refusing its guest', async () => {
      signIn();
      api.apiPost.mockRejectedValue(new api.ApiError('HTTP 401', 401, 'Unauthorized', { detail: 'Invalid or missing authentication token' }));
      const { result } = mount();
      followLink(TUNNEL, 'wf-room');
      await asked(result);
      nameGiven(result);
      await waitFor(() => expect(toasts()).toEqual([
        { tone: 'error', title: 'Could not join collaboration', message: 'Invalid or missing authentication token' },
      ]));
      expect(getToken()).toBe('e30.e30.sig');
      expect(store.get(authUserAtom)).toEqual(signedIn);
      // The guest token went with the join; the next room is made on the own backend.
      expect(session()).toEqual(IDLE_COLLAB_SESSION);
      expect(getCollabHost()).toBeNull();
      expect(result.current.authDialog.open).toBe(false);
    });

    it('is forgotten when the dialog is closed, also when its answer comes later', async () => {
      signIn();
      const { result } = mount();
      followLink(TUNNEL, 'wf-room');
      await asked(result);
      const { target, onGuest } = result.current.authDialog.room!;
      act(() => result.current.authDialog.onClose());
      expect(session()).toEqual(IDLE_COLLAB_SESSION);
      act(() => onGuest(target, guest('late')));
      expect(session()).toEqual(IDLE_COLLAB_SESSION);
      expect(api.apiPost).not.toHaveBeenCalled();
      expect(getCollabHost()).toBeNull();
    });

    it('stays the open room\'s while another link is asked for, closed or refused, and goes when the room is left', async () => {
      hostLetsIn();
      const { result } = mount();
      followLink(TUNNEL, 'wf-room');
      await asked(result);
      nameGiven(result);
      await waitFor(() => expect(session().status).toBe('active'));
      const open = session();

      followLink('https://dry-lake.trycloudflare.com', 'wf-gone');
      await asked(result);
      expect(getCollabHost()).toBe(open.host);
      act(() => result.current.authDialog.onClose());
      expect(session()).toEqual(open);
      expect(store.get(requestedWorkflowIdAtom)).toBe('wf-room');

      followLink('https://dry-lake.trycloudflare.com', 'wf-gone');
      await asked(result);
      nameGiven(result, 'guest-2');
      await waitFor(() => expect(toasts()).toContainEqual(expect.objectContaining({ tone: 'error' })));
      expect(getCollabHost()).toBe(open.host);
      expect(session()).toEqual(open);

      act(() => requestCollab({ type: 'leave' }));
      expect(getCollabHost()).toBeNull();
    });

    it('takes the session over: the rooms this person hosts end, and nothing of them is kept', async () => {
      signIn();
      hostLetsIn();
      const own = editor();
      own.hostedRooms.mockReturnValue(['wf-open']);
      store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', invite: { workflowId: 'wf-open', inviteToken: 'own' }, publicBaseUrl: 'https://mine.trycloudflare.com' });
      const { result } = mount(localRoomTransport, own);
      followLink(TUNNEL, 'wf-room');
      await asked(result);
      // Until the other room is open this one is.
      expect(session().status).toBe('active');
      nameGiven(result);
      await waitFor(() => expect(session().host).not.toBeNull());
      expect(api.apiPost).toHaveBeenCalledWith('/api/collab/rooms/end', { workflow_ids: ['wf-open'] }, { collabHost: null });
      expect(session()).toMatchObject({ status: 'active', invite: { workflowId: 'wf-room' }, publicBaseUrl: null });
    });

    it('is not where a room of this person is made', async () => {
      signIn();
      hostLetsIn();
      const { result } = mount();
      followLink(TUNNEL, 'wf-room');
      await asked(result);
      nameGiven(result);
      await waitFor(() => expect(session().status).toBe('active'));
      api.apiPost.mockClear();
      rooms(async () => room);
      act(() => requestCollab({ type: 'create' }));
      await waitFor(() => expect(session().host).toBeNull());
      expect(api.apiPost.mock.calls.map(call => [call[0], call[2]])).toEqual([
        ['/api/collab/rooms', { collabHost: null }],
        ['/api/collab/tunnel', { collabHost: null }],
        ['/api/collab/workflows/wf-open/snapshot', { collabHost: null }],
      ]);
      expect(getCollabHost()).toBeNull();
      expect(session()).toMatchObject({ status: 'active', joined: null });
    });

    it('cannot make a tab of this person the source of its room by calling them the owner', async () => {
      const { shell, openRoomTab } = editor();
      api.apiPost.mockResolvedValue({ workflow_id: 'wf-open', role: 'owner' });
      const { t } = (await import('../i18n')).default;
      const opened = await localRoomTransport.join({ ...linkTo(TUNNEL, 'wf-open'), host: { base: TUNNEL, guest: guest('guest-1') } }, shell, t);
      expect(openRoomTab).toHaveBeenCalledWith('wf-open', { own: false });
      expect(opened?.joined).toEqual({ workflowId: 'wf-open', role: 'owner' });
    });
  });

  it('says that a session could not be ended, not that it stopped, and tries again on request', async () => {
    store.set(authUserAtom, signedIn);
    const host = editor();
    host.hostedRooms.mockReturnValue(['wf-open']);
    noteShared('wf-open', 'Open');
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', invite: { workflowId: 'wf-open', inviteToken: 'own' }, shared: ['wf-open'] });
    mount(localRoomTransport, host);
    store.set(openWorkflowNamesAtom, { 'wf-open': 'Open' });
    api.apiPost.mockResolvedValue({ ended: [] });
    act(() => requestCollab({ type: 'leave' }));
    await waitFor(() => expect(toasts()).toHaveLength(1));
    expect(toasts()[0]).toMatchObject({ tone: 'error', title: 'The session is not ended' });
    expect(toasts()[0].message).toContain('"Open" is still shared');

    host.hostedRooms.mockReturnValue([]);
    api.apiPost.mockResolvedValue({ ended: ['wf-open'] });
    const [shown] = getNotificationsSnapshot();
    expect(shown.duration).toBe(0);
    act(() => shown.actions[0].onClick(shown.id));
    await waitFor(() => expect(toasts()).toContainEqual(expect.objectContaining({ tone: 'info', title: 'Collaboration stopped' })));
    expect(api.apiPost).toHaveBeenLastCalledWith('/api/collab/rooms/end', { workflow_ids: ['wf-open'] }, { collabHost: null });
  });

  it.each([
    ['ended or was cancelled', 404, 'Invite not found', 'Your access to this shared workflow has ended. Ask for a new link.'],
    ['cannot be looked up now', 503, 'Collaboration backend not configured', 'Collaboration backend not configured'],
  ])('tells a person whose link %s what to do', async (_case, status, error, message) => {
    page.link = { workflowId: 'wf-shared', inviteToken: 'bni_old' };
    localStorage.setItem('bionodulo.collab.guestName', 'Grace');
    website.call.mockRejectedValue(Object.assign(new Error(error), { status }));
    store.set(cloudConfigAtom, { editorMode: true, user: null } as unknown as CloudConfig);
    const { unmount } = mount(cloudInviteTransport);
    await waitFor(() => expect(toasts()).toEqual([{ tone: 'error', title: 'Could not join collaboration', message }]));
    expect(website.call).toHaveBeenCalledWith('/collab/join', expect.anything());
    expect(session()).toEqual(IDLE_COLLAB_SESSION);
    unmount();
    page.link = null;
  });

  it('joins a team workflow from a link, and leaves the session on request', async () => {
    store.set(authUserAtom, signedIn);
    store.set(cloudConfigAtom, cloudEditor);
    const host = editor();
    mount(cloudInviteTransport, host);
    act(() => requestCollab({ type: 'join', target: { workflowId: 'wf-team' } }));
    await waitFor(() => expect(session().status).toBe('active'));
    expect(store.get(requestedWorkflowIdAtom)).toBe('wf-team');
    expect(host.openCloudWorkflow).toHaveBeenCalledWith('wf-team');

    act(() => requestCollab({ type: 'leave' }));
    expect(session()).toEqual(IDLE_COLLAB_SESSION);
    expect(store.get(requestedWorkflowIdAtom)).toBeNull();
    expect(toasts()).toContainEqual(expect.objectContaining({ tone: 'info', title: 'Collaboration stopped' }));
  });

  it('keeps an open cloud session when another workflow cannot be joined', async () => {
    store.set(authUserAtom, signedIn);
    store.set(cloudConfigAtom, cloudEditor);
    const host = editor(vi.fn(async (id: string) => id !== 'wf-gone'));
    mount(cloudInviteTransport, host);
    act(() => requestCollab({ type: 'join', target: { workflowId: 'wf-team' } }));
    await waitFor(() => expect(session().status).toBe('active'));
    act(() => requestCollab({ type: 'join', target: { workflowId: 'wf-gone' } }));
    await waitFor(() => expect(host.openCloudWorkflow).toHaveBeenCalledWith('wf-gone'));
    await act(async () => { await Promise.resolve(); });
    expect(session().status).toBe('active');
    // The room of the workflow that is open is not left waiting for one that never comes.
    expect(store.get(requestedWorkflowIdAtom)).toBe('wf-team');
  });

  it('tells a guest whose host ended the session, and keeps nothing of the session', async () => {
    store.set(authUserAtom, signedIn);
    const host = editor();
    api.apiPost.mockResolvedValue({ workflow_id: 'wf-room', role: 'editor' });
    mount(localRoomTransport, host);
    act(() => requestCollab({ type: 'join', target: { workflowId: 'wf-room', inviteToken: 'inv' } }));
    await waitFor(() => expect(session().status).toBe('active'));
    dismissAllNotifications();

    act(() => requestCollab({ type: 'leave', endedByHost: true }));
    expect(session()).toEqual({ ...IDLE_COLLAB_SESSION, endedByHost: true });
    expect(toasts()).toEqual([expect.objectContaining({ tone: 'info', title: 'The host ended the session' })]);
  });
});

describe('what the controls show of a session', () => {
  it('shows the link made for the workflow on screen, not one made for another tab', () => {
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', cloudLink: { workflowId: 'wf-a', link: 'https://cloud.example/a', id: 'invite' } });
    const onA = renderHook(() => useCollabShare('wf-a')).result.current;
    expect(onA).toMatchObject({ enabled: true, shareLink: 'https://cloud.example/a', linkCreated: true });
    const onB = renderHook(() => useCollabShare('wf-b')).result.current;
    expect(onB.linkCreated).toBe(false);
    expect(onB.shareLink).toContain('workflow=wf-b');
    expect(onB.shareLink).not.toContain('cloud.example/a');
  });

  it('shows a guest in a room on another machine the invitation they came with, never an address of this page', () => {
    const host = { base: 'https://anyone.trycloudflare.com', guest: null };
    const invite = { workflowId: 'wf-room', inviteToken: 'tok', host };
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', host, invite, joined: { workflowId: 'wf-room', role: 'editor' } });
    const shareOf = (id: string) => renderHook(() => useCollabShare(id)).result.current;
    expect(shareOf('wf-room')).toMatchObject({
      linkCreated: true, shareLink: `${CLOUD_HOST}/j#h=${encodeURIComponent(host.base)}&w=wf-room&i=tok`,
    });
    // Their other tabs are not in that session: there is no address to show.
    expect(shareOf('wf-mine')).toMatchObject({ linkCreated: false, shareLink: '' });
  });

  it('offers to join the room a followed link asked for, while no session is on', () => {
    store.set(requestedWorkflowIdAtom, 'wf-a');
    expect(renderHook(() => useCollabShare('wf-a')).result.current).toMatchObject({ enabled: false, hasJoinLink: true });
    expect(renderHook(() => useCollabShare('wf-b')).result.current.hasJoinLink).toBe(false);
  });
});

describe('the backend switch', () => {
  it('is turned off when the editor starts, on while a session is wanted and off again when it ends', () => {
    // A window closed in the middle of a session left it on.
    settings.values['bionodulo.collab.enabled'] = true;
    renderHook(() => useCollabBackendSwitch());
    expect(settings.setSetting.mock.calls).toEqual([['bionodulo.collab.enabled', false]]);

    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'authPending', pending: { type: 'create' } }));
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    expect(settings.setSetting.mock.calls).toEqual([['bionodulo.collab.enabled', false], ['bionodulo.collab.enabled', true]]);

    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(settings.setSetting).toHaveBeenLastCalledWith('bionodulo.collab.enabled', false);
  });

  it('stays off for a session at another machine\'s host, which gives no sign-in for this backend', () => {
    renderHook(() => useCollabBackendSwitch());
    const host = { base: 'https://calm-river.trycloudflare.com', guest: null };
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'joining', host }));
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', host }));
    expect(settings.setSetting).not.toHaveBeenCalled();
  });
});
