// What joining a collaboration room does to the open tabs: the room's
// workflow gets a tab under the room's id, and no tab that holds work changes
// its id or its content. A join that is refused changes nothing.

import { act, render, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import type { RoomDocs } from '../collab/roomDocs';
import { openRoomTab, type JoinedRoom } from '../collab/roomTab';
import type { CollabRoomState } from '../collab/useCollab';
import { roomContentId, workflowToDoc } from '../collab/yjsDoc';
import { foreignContent } from '../features/runs/foreignContent';
import { workflowDocuments } from '../features/workflow/documents';
import { workflowSaveKey } from '../features/workflow/openWorkflow';
import { deepLinkToJoin } from '../hooks/collab/useDeepLinkJoin';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabRequestsAtom, collabRoom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION, requestCollab,
} from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import { node, roomAnswers, syncFrom, tabNodes, workflow } from './helpers/roomHost';
import '../i18n';

const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'local' as 'local' | 'cloud', CLOUD_COLLAB_HOST: 'rooms.example' }));
vi.mock('../collab/config', () => transport);

// The room's connection, driven by the test: what useCollab reports.
const connection = vi.hoisted(() => {
  const closed = {
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  };
  return {
    closed, state: closed as unknown, listeners: new Set<() => void>(), asked: [] as Array<string | null>,
    docs: null as unknown,
  };
});
function report(next: Partial<CollabRoomState>) {
  connection.state = { ...(connection.state as CollabRoomState), ...next };
  connection.listeners.forEach(listener => listener());
}
vi.mock('../collab/useCollab', () => ({
  useCollab: (workflowId: string | null, _user: unknown, docs: unknown) => {
    connection.asked.push(workflowId);
    connection.docs = docs;
    return useSyncExternalStore(
      listener => { connection.listeners.add(listener); return () => { connection.listeners.delete(listener); }; },
      () => connection.state,
    );
  },
}));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));

// The app's own backend as far as a join uses it.
const backend = vi.hoisted(() => ({
  joins: [] as Array<{ workflow_id: string; invite_token: string | null }>,
  join: (async () => ({ role: 'editor' })) as (body: { workflow_id: string }) => Promise<{ role: string }>,
  presence: [] as Array<{ workflow_id: string; session_id: string }>,
}));
vi.mock('../api/client', () => {
  class ApiError extends Error {
    constructor(message: string, readonly status: number, readonly statusText: string, readonly body: unknown) { super(message); }
  }
  return {
    ApiError,
    apiPost: vi.fn(async (path: string, body: { workflow_id: string; invite_token: string | null }) => {
      if (!path.endsWith('/rooms/join')) return {};
      backend.joins.push(body);
      return { workflow_id: body.workflow_id, ...await backend.join(body) };
    }),
    apiGet: vi.fn(async (path: string) => (path === '/api/collab/presence' ? { users: backend.presence } : {})),
    apiDelete: vi.fn(async () => ({})),
  };
});

// Who is signed in to the app's backend, changed by a test that signs in late.
const signIn = vi.hoisted(() => ({
  user: { id: 'user-1', name: 'Ada', color: '#123456' } as { id: string; name: string; color: string } | null,
  listeners: new Set<() => void>(),
}));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: useSyncExternalStore(
      listener => { signIn.listeners.add(listener); return () => { signIn.listeners.delete(listener); }; },
      () => signIn.user,
    ),
    authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));

// The collaboration link the page was opened with, and the invitation it redeems in the hosted editor.
const page = vi.hoisted(() => ({ link: null as { workflowId: string; inviteToken: string | null } | null }));
vi.mock('../state/collabSession', async importOriginal => {
  const actual = await importOriginal<typeof import('../state/collabSession')>();
  return { ...actual, get initialCollabLink() { return page.link; } };
});
const invitation = vi.hoisted(() => ({ joinCloudInvite: vi.fn() }));
vi.mock('../collab/cloudInvite', async importOriginal => ({
  ...(await importOriginal<typeof import('../collab/cloudInvite')>()), ...invitation,
}));
vi.mock('../auth/inviteSession', async importOriginal => ({
  ...(await importOriginal<typeof import('../auth/inviteSession')>()), storedGuestName: () => 'Grace',
}));

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const store = getDefaultStore();
const localEditor = { editorMode: false, user: null } as unknown as CloudConfig;
const hostedEditor = { editorMode: true, user: null, team: null } as unknown as CloudConfig;
const ROOM = { workflowId: 'room-1', inviteToken: 'tok' };
const mine = () => workflow('mine', 'My analysis', [node('m1'), node('m2'), node('m3')]);
const hostWorkflow = () => workflow('room-1', 'Host workflow', [node('h1')]);

const tabs = (editor: Editor) => editor.workflows.map(open => [open.id, open.name, open.nodes.map(item => item.id)]);

function editorWith(open: Workflow[], activeIndex = 0) {
  localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: open, activeIndex }));
  const api: { current: Editor | null } = { current: null };
  const view = render(<EditorWithRoom api={api} />);
  return { api: api as { current: Editor }, view };
}

/** The joined room's content arrives in the tab's document. */
function roomArrives(content: Workflow) {
  const server = new Y.Doc();
  workflowToDoc(content, server);
  const doc = (connection.docs as RoomDocs).entry(content.id!, () => new Y.Doc()).doc;
  act(() => report({ room: { doc, workflowId: content.id! }, connected: true }));
  syncFrom(server, doc);
  act(() => report({ synced: true }));
  return doc;
}

const joined = () => waitFor(() => expect(store.get(collabSessionAtom).status).toBe('active'));

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  dismissAllNotifications();
  workflowDocuments.reset();
  transport.COLLAB_TRANSPORT = 'local';
  connection.state = connection.closed;
  connection.asked = [];
  backend.joins = [];
  backend.join = async () => ({ role: 'editor' });
  backend.presence = [];
  signIn.user = { id: 'user-1', name: 'Ada', color: '#123456' };
  page.link = null;
  store.set(cloudConfigAtom, localEditor);
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, signIn.user);
  store.set(cloudInviteSessionAtom, null);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
});
afterEach(() => {
  act(() => dismissCollab());
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
  store.set(cloudConfigAtom, null);
});

describe('a tab for a joined room', () => {
  function editor(open: Workflow[]) {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: open, activeIndex: 0 }));
    const hook = renderHook(() => useWorkflow());
    /** The join, as the collaboration unit makes it on the editor's tabs. */
    const join = (id: string, room: Partial<JoinedRoom> = {}) => act(() => {
      const now = hook.result.current;
      openRoomTab({
        getTabs: () => ({ workflows: now.workflows, activeIndex: now.activeIndex, unsaved: now.dirtyIds }),
        updateTab: now.updateWorkflow, addTab: now.addTab, showTab: now.setActiveIndex,
      }, id, { isRoomsTab: () => true, othersWithTabOnScreen: false, ...room });
    });
    return { ...hook, join };
  }

  it("is a new tab with exactly the room's id when the tab on screen holds work", () => {
    const { result, join } = editor([mine()]);
    join('room-1');
    expect(tabs(result.current as Editor)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Untitled', []]]);
    expect(result.current.activeWorkflow.id).toBe('room-1');
  });

  it('is the tab on screen when that one is blank and untouched', () => {
    const { result, join } = editor([workflow('blank', 'Untitled', [])]);
    join('room-1');
    expect(tabs(result.current as Editor)).toEqual([['room-1', 'Untitled', []]]);
  });

  it('is not a blank tab that other people share: their room keeps its tab', () => {
    const { result, join } = editor([workflow('blank', 'Untitled', [])]);
    join('room-1', { othersWithTabOnScreen: true });
    expect(tabs(result.current as Editor)).toEqual([['blank', 'Untitled', []], ['room-1', 'Untitled', []]]);
    expect(result.current.activeWorkflow.id).toBe('room-1');
  });

  it('is the open tab of that id, as it is', () => {
    const { result, join } = editor([mine(), workflow('room-1', 'Their workflow', [node('h1')])]);
    join('room-1');
    expect(tabs(result.current as Editor)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Their workflow', ['h1']]]);
    expect(result.current.activeIndex).toBe(1);
  });

  it('leaves an open tab of that id that holds something else under a new id, with its saved state', () => {
    const { result, join } = editor([workflow('room-1', 'My own', [node('own')]), mine()]);
    const savedKey = workflowSaveKey(result.current.workflows[0]);
    expect(workflowDocuments.savedKey('room-1')).toBe(savedKey);
    join('room-1', { isRoomsTab: () => false });

    const now = result.current.workflows;
    expect(now.map(open => [open.name, open.nodes.map(item => item.id)])).toEqual([
      ['My own', ['own']], ['My analysis', ['m1', 'm2', 'm3']], ['Untitled', []],
    ]);
    expect(new Set(now.map(open => open.id)).size).toBe(3);
    expect(now[2].id).toBe('room-1');
    expect(now[0].id).not.toBe('room-1');
    expect(result.current.activeWorkflow.id).toBe('room-1');
    // The copy is still the stored workflow it was, under its new id.
    expect(workflowDocuments.savedKey(now[0].id)).toBe(savedKey);
    expect(workflowDocuments.currentId('room-1')).toBe(now[0].id);
  });

  it('starts with what an invitation handed over, which no queue mode runs before the person has', () => {
    const { result, join } = editor([mine()]);
    join('room-1', { content: hostWorkflow() });
    expect(tabs(result.current as Editor)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Host workflow', ['h1']]]);
    expect(foreignContent.has('room-1')).toBe(true);
    expect(foreignContent.has('mine')).toBe(false);
  });

  it("fills a blank open tab of that id with what the invitation handed over, under the room's id whatever the content says", () => {
    const { result, join } = editor([mine(), workflow('room-1', 'Untitled', [])]);
    join('room-1', { content: { ...hostWorkflow(), id: 'another-id' } });
    expect(tabs(result.current as Editor)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Host workflow', ['h1']]]);
    expect(result.current.activeIndex).toBe(1);
  });
});

describe('joining a room on the app\'s own backend', () => {
  it('opens the room in a tab of its own: the workflow on screen keeps its id and its content', async () => {
    const { api, view } = editorWith([mine()]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();

    expect(backend.joins).toEqual([{ workflow_id: 'room-1', invite_token: 'tok' }]);
    expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Untitled', []]]);
    await waitFor(() => expect(connection.asked.at(-1)).toBe('room-1'));
    expect(store.get(collabSessionAtom).joined).toEqual({ workflowId: 'room-1', role: 'editor' });

    roomArrives(hostWorkflow());
    await waitFor(() => expect(tabs(api.current)).toEqual([
      ['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Host workflow', ['h1']],
    ]));
    expect(getDialogSnapshot()).toEqual([]);
    view.unmount();
  });

  it('fills the tab on screen when that is blank and untouched', async () => {
    const { api, view } = editorWith([workflow('blank', 'Untitled', [])]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();
    expect(tabs(api.current)).toEqual([['room-1', 'Untitled', []]]);

    roomArrives(hostWorkflow());
    await waitFor(() => expect(tabs(api.current)).toEqual([['room-1', 'Host workflow', ['h1']]]));
    view.unmount();
  });

  it('changes nothing when the backend refuses: no tab is renamed, none is added, no room is waited for', async () => {
    backend.join = async () => { throw new Error('Invalid or expired collaboration invite'); };
    const { api, view } = editorWith([mine()]);
    act(() => requestCollab({ type: 'join', target: { workflowId: 'room-1', inviteToken: 'bad' } }));
    await waitFor(() => expect(getNotificationsSnapshot().some(toast => toast.tone === 'error')).toBe(true));

    expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
    expect(store.get(requestedWorkflowIdAtom)).toBeNull();
    expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']]]);
    expect(api.current.activeWorkflow.id).toBe('mine');
    view.unmount();
  });

  it('leaves a session that is open as it is when another room refuses the person', async () => {
    const { api, view } = editorWith([mine()]);
    // The person hosts a room of their own workflow.
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', invite: { workflowId: 'mine', inviteToken: 'own' } }));
    await waitFor(() => expect(connection.asked.at(-1)).toBe('mine'));
    backend.join = async () => { throw new Error('Invalid or expired collaboration invite'); };
    act(() => requestCollab({ type: 'join', target: { workflowId: 'room-1', inviteToken: 'bad' } }));
    await waitFor(() => expect(getNotificationsSnapshot().some(toast => toast.tone === 'error')).toBe(true));

    expect(store.get(collabSessionAtom)).toMatchObject({ status: 'active', invite: { workflowId: 'mine' } });
    expect(store.get(requestedWorkflowIdAtom)).toBeNull();
    expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']]]);
    // Their own room is still the one that is open.
    expect(connection.asked.at(-1)).toBe('mine');
    view.unmount();
  });

  it('keeps an open tab of the room\'s id that holds something else, under a new id: no two tabs share one', async () => {
    const { api, view } = editorWith([workflow('room-1', 'Host workflow (open before)', [node('old')]), mine()], 1);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();

    const now = api.current.workflows;
    expect(now.map(open => [open.name, open.nodes.map(item => item.id)])).toEqual([
      ['Host workflow (open before)', ['old']], ['My analysis', ['m1', 'm2', 'm3']], ['Untitled', []],
    ]);
    expect(new Set(now.map(open => open.id)).size).toBe(3);
    expect(api.current.activeWorkflow.id).toBe('room-1');
    expect(api.current.activeIndex).toBe(2);

    roomArrives(hostWorkflow());
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['h1', {}]]));
    expect(api.current.workflows[0].nodes.map(item => item.id)).toEqual(['old']);
    expect(api.current.workflows[1].nodes.map(item => item.id)).toEqual(['m1', 'm2', 'm3']);
    view.unmount();
  });

  it('uses the open tab of the room\'s id when the person is that workflow\'s owner following their own link', async () => {
    backend.join = async () => ({ role: 'owner' });
    const { api, view } = editorWith([mine(), workflow('room-1', 'My shared workflow', [node('own')])]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();

    expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'My shared workflow', ['own']]]);
    expect(api.current.activeWorkflow.id).toBe('room-1');
    expect(store.get(collabSessionAtom).joined).toBeNull();
    view.unmount();
  });

  it('uses the tab of a room joined before when it still holds what the room held', async () => {
    const { api, view } = editorWith([mine()]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();
    roomArrives(hostWorkflow());
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['h1', {}]]));
    act(() => requestCollab({ type: 'leave' }));
    await waitFor(() => expect(store.get(collabSessionAtom).status).toBe('idle'));
    expect((connection.docs as RoomDocs).matchedContent('room-1')).toBe(roomContentId(api.current.activeWorkflow));

    act(() => { connection.state = connection.closed; requestCollab({ type: 'join', target: ROOM }); });
    await joined();
    expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Host workflow', ['h1']]]);
    view.unmount();
  });

  it.each([
    ['an editor, whose edit the room confirmed, goes on in that tab', 'editor', [['room-1', ['h1', 'mine']]]],
    ['a viewer, whose edit the room refused, keeps it in a tab of their own', 'viewer', [[null, ['h1', 'mine']], ['room-1', []]]],
  ])('after an edit in the room\'s tab and a second join: %s', async (_case, role, expected) => {
    backend.join = async () => ({ role });
    const { api, view } = editorWith([mine()]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();
    roomArrives(hostWorkflow());
    await waitFor(() => expect(tabNodes(api.current.activeWorkflow)).toEqual([['h1', {}]]));
    const edited = [...api.current.activeWorkflow.nodes, node('mine')];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.updateWorkflow(api.current.activeIndex, { nodes: edited });
    });
    // The room's server answers a viewer's state requests as well.
    roomAnswers(connection.docs as RoomDocs, 'room-1');
    act(() => requestCollab({ type: 'leave' }));
    await waitFor(() => expect(store.get(collabSessionAtom).status).toBe('idle'));

    act(() => { connection.state = connection.closed; requestCollab({ type: 'join', target: ROOM }); });
    await joined();
    const [, ...roomTabs] = api.current.workflows;
    expect(roomTabs.map(open => [open.id === 'room-1' ? open.id : null, open.nodes.map(item => item.id)])).toEqual(expected);
    view.unmount();
  });

  it("gives a guest who reloads the page and follows the link again the room's tab back, not a copy of it", async () => {
    const first = editorWith([mine()]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();
    roomArrives(hostWorkflow());
    await waitFor(() => expect(tabNodes(first.api.current.activeWorkflow)).toEqual([['h1', {}]]));
    // The page goes away: the tabs are stored, and what the room's tab shared with its room is remembered.
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    first.view.unmount();
    act(() => dismissCollab());
    connection.state = connection.closed;

    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    expect(tabs(api.current!)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Host workflow', ['h1']]]);
    act(() => requestCollab({ type: 'join', target: ROOM }));
    await joined();
    expect(tabs(api.current!)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Host workflow', ['h1']]]);
    expect(api.current!.activeWorkflow.id).toBe('room-1');

    // The room moved on meanwhile: the tab, unchanged since, takes it without a question.
    backend.presence = [{ workflow_id: 'room-1', session_id: 'session-host' }];
    roomArrives(workflow('room-1', 'Host workflow', [node('h1'), node('h2')]));
    await waitFor(() => expect(tabNodes(api.current!.activeWorkflow)).toEqual([['h1', {}], ['h2', {}]]));
    expect(getDialogSnapshot()).toEqual([]);
    view.unmount();
  });

  describe('however the join starts', () => {
    const expectOwnTab = async (api: { current: Editor }) => {
      await joined();
      expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']], ['room-1', 'Untitled', []]]);
      expect(api.current.activeWorkflow.id).toBe('room-1');
    };

    it('from a link pasted into the prompt of the badge or of Settings', async () => {
      const { api, view } = editorWith([mine()]);
      act(() => requestCollab({ type: 'join' }));
      await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
      act(() => resolveDialog(getDialogSnapshot()[0].id, 'http://127.0.0.1:8188/?workflow=room-1&invite=tok'));
      await expectOwnTab(api);
      view.unmount();
    });

    it('resumed after the person has signed in', async () => {
      signIn.user = null;
      store.set(authUserAtom, null);
      const { api, view } = editorWith([mine()]);
      act(() => requestCollab({ type: 'join', target: ROOM }));
      await waitFor(() => expect(store.get(collabSessionAtom).status).toBe('authPending'));
      expect(backend.joins).toEqual([]);
      expect(tabs(api.current)).toEqual([['mine', 'My analysis', ['m1', 'm2', 'm3']]]);

      act(() => {
        signIn.user = { id: 'user-1', name: 'Ada', color: '#123456' };
        store.set(authUserAtom, signIn.user);
        signIn.listeners.forEach(listener => listener());
      });
      await expectOwnTab(api);
      view.unmount();
    });

    it('from a bionodulo://open link the desktop app was opened with', async () => {
      expect(deepLinkToJoin({ host: 'open', path: '', params: { h: 'https://x.trycloudflare.com', w: 'room-1', i: 'tok' } }))
        .toEqual({ remoteBase: 'https://x.trycloudflare.com', target: ROOM });
      let deliver: ((event: { payload: unknown }) => void) | null = null;
      (window as unknown as { __TAURI__?: unknown }).__TAURI__ = {
        event: { listen: async (_name: string, handler: (event: { payload: unknown }) => void) => { deliver = handler; return () => undefined; } },
      };
      try {
        const { api, view } = editorWith([mine()]);
        await waitFor(() => expect(deliver).not.toBeNull());
        act(() => deliver!({ payload: { host: 'open', path: '', params: { h: '', w: 'room-1', i: 'tok' } } }));
        await expectOwnTab(api);
        view.unmount();
      } finally {
        delete (window as unknown as { __TAURI__?: unknown }).__TAURI__;
      }
    });

    it('from a page opened with ?workflow=<id>&invite=<token>, over the tabs this browser restored', async () => {
      page.link = ROOM;
      const { api, view } = editorWith([mine()]);
      await expectOwnTab(api);
      view.unmount();
    });
  });
});

describe('following a share link in the hosted editor as a guest', () => {
  const shared = { id: 'room-1', name: 'Team workflow', definition: { ...hostWorkflow(), id: 'other-id', name: 'Definition name' } };
  const guestSession = {
    workflowId: 'room-1', member: false, role: 'editor', identity: { name: 'Grace', kind: 'guest' },
    room: 'team_room-1', roomToken: 'room-token', roomHost: 'rooms.example', roomExpiresAt: Date.now() + 3_600_000,
    renewalToken: 'bns_renewal', name: 'Grace',
  };

  beforeEach(() => {
    transport.COLLAB_TRANSPORT = 'cloud';
    signIn.user = null;
    store.set(authUserAtom, null);
    store.set(cloudConfigAtom, hostedEditor);
    page.link = ROOM;
  });

  function hostedGuest() {
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    return { api: api as { current: Editor }, view };
  }

  it('opens the shared workflow in a tab of its own, under the room\'s id, beside what the guest was working on', async () => {
    let redeem!: (value: unknown) => void;
    invitation.joinCloudInvite.mockReturnValue(new Promise(resolve => { redeem = resolve; }));
    const { api, view } = hostedGuest();
    // The guest's own work, in this browser, while the invitation is being redeemed.
    await waitFor(() => expect(invitation.joinCloudInvite).toHaveBeenCalledWith('tok', 'Grace'));
    const own = [node('own-1'), node('own-2')];
    act(() => api.current.updateWorkflow(0, { name: 'My draft', nodes: own }));
    const ownId = api.current.activeWorkflow.id;

    await act(async () => { redeem({ session: guestSession, workflow: shared }); });
    await joined();
    expect(tabs(api.current)).toEqual([[ownId, 'My draft', ['own-1', 'own-2']], ['room-1', 'Team workflow', ['h1']]]);
    expect(api.current.activeWorkflow.id).toBe('room-1');
    expect(foreignContent.has('room-1')).toBe(true);
    view.unmount();
  });

  it('fills the blank tab the page opened with', async () => {
    invitation.joinCloudInvite.mockResolvedValue({ session: guestSession, workflow: shared });
    const { api, view } = hostedGuest();
    await joined();
    expect(tabs(api.current)).toEqual([['room-1', 'Team workflow', ['h1']]]);
    view.unmount();
  });

  it('changes nothing when the invitation is refused', async () => {
    invitation.joinCloudInvite.mockRejectedValue(new Error('This invitation has expired'));
    const { api, view } = hostedGuest();
    const before = tabs(api.current);
    await waitFor(() => expect(getNotificationsSnapshot().some(toast => toast.tone === 'error')).toBe(true));

    expect(tabs(api.current)).toEqual(before);
    expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
    expect(store.get(cloudInviteSessionAtom)).toBeNull();
    view.unmount();
  });
});
