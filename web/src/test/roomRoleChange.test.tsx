// The host of a room changes a guest's role during a session on the app's own
// backend. The guest's editor asks for the role at every connection and goes
// by the answer: what may be written, what counts as confirmed, and what the
// first sync does with changes of their own.

import { act, render, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Awareness } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { setAuthSession } from '../auth/authStorage';
import { STATE_REQUEST_INTERVAL_MS, stateRequest } from '../collab/roomDelivery';
import { RoomDocs } from '../collab/roomDocs';
import { ROLE_WAIT_MS, useCollab, type AskRole, type RoomRoleNow } from '../collab/useCollab';
import { openCopyTab } from '../collab/roomTab';
import { workflowDocuments } from '../features/workflow/documents';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabConnectionAtom, collabRequestsAtom, collabRoom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION, requestCollab,
} from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { logError } from '../state/logging';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import { arrived, node, roomNodes, roomOf, syncTo, tabNodes, workflow } from './helpers/roomHost';
import '../i18n';

vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'local', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: { id: 'guest-1', name: 'Grace', color: '#123456' }, authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));

/** The backend: the role it gives without the invitation, and whether somebody else is in the room. */
const backend = vi.hoisted(() => ({
  asked: [] as string[],
  role: (async () => 'editor') as () => Promise<string>,
  others: [] as Array<{ workflow_id: string; session_id: string }>,
}));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async (path: string, body: { workflow_id: string; invite_token: string | null }) => {
    if (!path.endsWith('/rooms/join')) return {};
    if (body.invite_token) return { workflow_id: body.workflow_id, role: 'editor' };
    backend.asked.push(body.workflow_id);
    return { workflow_id: body.workflow_id, role: await backend.role() };
  }),
  apiGet: vi.fn(async () => ({ users: backend.others })),
  apiDelete: vi.fn(async () => ({})),
}));

/** The socket provider with the room behind it: `room` is what the backend holds, and it takes nothing a viewer sends. */
const sockets = vi.hoisted(() => {
  type Handler = (...args: never[]) => void;
  class FakeSocket {
    readyState = 0;
    send = vi.fn<(message: Uint8Array) => void>();
    listeners: Array<(event: { data: ArrayBuffer }) => void> = [];
    addEventListener(_type: string, listener: (event: { data: ArrayBuffer }) => void) { this.listeners.push(listener); }
    receive(...bytes: number[]) { this.listeners.forEach(listener => listener({ data: Uint8Array.from(bytes).buffer })); }
  }
  class FakeProvider {
    static opened: FakeProvider[] = [];
    shouldConnect = true;
    wsconnected = false;
    synced = false;
    ws: FakeSocket | null = new FakeSocket();
    wsUnsuccessfulReconnects = 0;
    params = {};
    private handlers = new Map<string, Set<Handler>>();
    disconnect = vi.fn(() => {
      this.shouldConnect = false;
      if (!this.ws) return;
      this.emit('connection-close', null);
      this.ws = null;
      if (this.wsconnected) {
        this.wsconnected = false;
        this.synced = false;
        this.emit('status', { status: 'disconnected' });
      }
    });
    destroy = vi.fn();
    constructor(_url: string, readonly name: string, readonly doc: Y.Doc, readonly options: { awareness: Awareness }) {
      FakeProvider.opened.push(this);
    }
    on(event: string, handler: Handler) {
      if (!this.handlers.has(event)) this.handlers.set(event, new Set());
      this.handlers.get(event)!.add(handler);
    }
    emit(event: string, ...args: unknown[]) {
      this.handlers.get(event)?.forEach(handler => (handler as (...a: unknown[]) => void)(...args));
    }
    open() {
      this.ws!.readyState = 1;
      this.wsconnected = true;
      this.wsUnsuccessfulReconnects = 0;
      this.emit('status', { status: 'connected' });
    }
    /** The room answers a state request. */
    answer() {
      if (!this.synced) {
        this.synced = true;
        this.emit('sync', true);
      }
      this.ws!.receive(0, 1, 2, 0, 0);
    }
    /** The line drops, or the backend closes the socket, and the provider is about to try again unless it was told not to. */
    fail(event: { code: number; reason: string } | null = null) {
      this.emit('connection-close', event);
      if (!this.shouldConnect) return;
      this.wsconnected = false;
      this.synced = false;
      this.ws = new FakeSocket();
      this.emit('status', { status: 'connecting' });
    }
  }
  return { FakeProvider };
});
vi.mock('y-websocket', () => ({ WebsocketProvider: sockets.FakeProvider }));
type Provider = InstanceType<typeof sockets.FakeProvider>;

/** Opens the socket: the room says what it holds, sends it, and takes what this person's document has beyond it if they may write. */
function connect(provider: Provider, room: Y.Doc = new Y.Doc(), takesWrites = true) {
  provider.open();
  provider.ws!.receive(...stateRequest(Y.encodeStateVector(room)));
  if (takesWrites) syncTo(provider.doc, room);
  Y.applyUpdate(provider.doc, Y.encodeStateAsUpdate(room, Y.encodeStateVector(provider.doc)), provider);
  provider.answer();
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

const store = getDefaultStore();
const passes = (milliseconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.mocked(logError).mockClear();
  localStorage.clear();
  sockets.FakeProvider.opened = [];
  setAuthSession({ token: 'token', user: { id: 'guest-1', name: 'Grace', color: '#123456', kind: 'guest' } });
});
afterEach(() => { vi.useRealTimers(); });

describe('a connection to a room and the role of this person', () => {
  const user = { id: 'guest-1', name: 'Grace', color: '#123456', role: 'editor' as const };
  let docs: RoomDocs;
  /** What the backend was asked for, connection by connection. */
  let questions: Array<ReturnType<typeof deferred<RoomRoleNow | null>>>;
  const ask: AskRole = () => {
    questions.push(deferred<RoomRoleNow | null>());
    return questions.at(-1)!.promise;
  };
  const EDITOR: RoomRoleNow = { canWrite: true, lowered: false };
  const VIEWER: RoomRoleNow = { canWrite: false, lowered: false };

  async function openRoom(askRole: AskRole | undefined = ask) {
    const seen: Array<{ connected: boolean; connecting: boolean }> = [];
    const hook = renderHook(() => {
      const state = useCollab('room-1', user, docs, 'guest-1', askRole);
      seen.push(state);
      return state;
    });
    await waitFor(() => expect(hook.result.current.room).not.toBeNull());
    return { ...hook, provider: sockets.FakeProvider.opened.at(-1)!, seen };
  }
  const answers = (role: RoomRoleNow | null, connection = questions.length - 1) => act(async () => { questions[connection].resolve(role); });
  const delivery = () => docs.get('room-1')!.delivery;
  const write = (doc: Y.Doc, id: string) => { doc.getMap('nodes').set(id, { id }); };
  /** The room answers every request it has been sent, and any it might have. */
  const roomAnswersAll = async (provider: Provider) => {
    for (let round = 0; round < 3; round += 1) {
      await passes(STATE_REQUEST_INTERVAL_MS);
      act(() => { provider.answer(); provider.answer(); });
    }
  };

  beforeEach(() => {
    docs = new RoomDocs();
    questions = [];
  });

  it('is asked at every connection, and the room is not synced before the answer', async () => {
    const { result, provider } = await openRoom();
    expect(questions).toHaveLength(0);
    act(() => connect(provider));
    expect(questions).toHaveLength(1);
    expect(result.current).toMatchObject({ connected: true, synced: false });
    await answers(EDITOR);
    expect(result.current.synced).toBe(true);

    act(() => provider.fail());
    act(() => connect(provider));
    expect(questions).toHaveLength(2);
    expect(result.current).toMatchObject({ connected: true, synced: false });
    await answers(EDITOR);
    expect(result.current.synced).toBe(true);
  });

  it('waits for the content also when the role is known first', async () => {
    const { result, provider } = await openRoom();
    act(() => provider.open());
    await answers(EDITOR);
    expect(result.current.synced).toBe(false);
    act(() => { provider.ws!.receive(0, 0, 1, 0); provider.answer(); });
    expect(result.current.synced).toBe(true);
    // What the connection before brought does not count for the next one.
    act(() => provider.fail());
    act(() => provider.open());
    await answers(EDITOR);
    expect(result.current.synced).toBe(false);
  });

  it('is synced at once where there is nothing to ask', async () => {
    const { result, provider } = await openRoom(() => null);
    act(() => connect(provider));
    expect(result.current.synced).toBe(true);
    write(provider.doc, 'a');
    await roomAnswersAll(provider);
    expect(delivery().settled).toBe(true);
  });

  it('confirms nothing that is written as a viewer, keeps what was confirmed, and confirms the edit once it is made again an editor', async () => {
    const { provider } = await openRoom();
    act(() => connect(provider));
    await answers(EDITOR);
    write(provider.doc, 'as-editor');
    await roomAnswersAll(provider);
    expect(delivery().settled).toBe(true);

    act(() => provider.fail());
    act(() => connect(provider));
    await answers(VIEWER);
    await roomAnswersAll(provider);
    expect(delivery().settled).toBe(true);
    write(provider.doc, 'as-viewer');
    await roomAnswersAll(provider);
    expect(delivery().settled).toBe(false);

    act(() => provider.fail());
    act(() => connect(provider));
    const before = provider.ws!.send.mock.calls.length;
    await answers(EDITOR);
    // The room is asked at once, not at the next round.
    expect(provider.ws!.send.mock.calls.length).toBe(before + 1);
    act(() => { provider.answer(); provider.answer(); });
    expect(delivery().settled).toBe(true);
  });

  it.each([
    ['cannot be told', async () => { await act(async () => { questions[0].reject(new Error('down')); }); }],
    ['takes longer than three seconds to come', async () => { await passes(ROLE_WAIT_MS); }],
  ])('goes on with the role known so far when it %s, and counts nothing as confirmed', async (_case, noAnswer) => {
    const { result, provider } = await openRoom();
    act(() => connect(provider));
    await passes(ROLE_WAIT_MS - 1000);
    expect(result.current.synced).toBe(false);
    await noAnswer();
    expect(result.current).toMatchObject({ connected: true, synced: true, error: null });
    write(provider.doc, 'a');
    await roomAnswersAll(provider);
    expect(delivery().settled).toBe(false);
  });

  it('counts an answer that comes later than that on the same connection', async () => {
    const { provider } = await openRoom();
    act(() => connect(provider));
    await passes(ROLE_WAIT_MS);
    write(provider.doc, 'a');
    await roomAnswersAll(provider);
    await answers(EDITOR);
    act(() => { provider.answer(); provider.answer(); });
    expect(delivery().settled).toBe(true);
  });

  it('ignores the answer to a connection that has closed', async () => {
    const { result, provider } = await openRoom();
    act(() => connect(provider));
    act(() => provider.fail());
    act(() => connect(provider));
    await answers(EDITOR, 0);
    expect(result.current.synced).toBe(false);
    await answers(VIEWER, 1);
    expect(result.current.synced).toBe(true);
    write(provider.doc, 'a');
    await roomAnswersAll(provider);
    expect(delivery().settled).toBe(false);
  });

  it.each([
    ['keeps the document when the room has everything in it', false],
    ['opens the room anew when the document holds something the room is not known to have', true],
  ])('that was lowered %s', async (_case, unsent) => {
    const { result, provider, seen } = await openRoom();
    act(() => connect(provider));
    await answers(EDITOR);
    act(() => provider.fail());
    if (unsent) write(provider.doc, 'offline');
    act(() => connect(provider, undefined, false));
    seen.length = 0;
    await answers({ canWrite: false, lowered: true });
    // In no render is the room neither open nor on its way, which the badge shows as an error.
    expect(seen.length).toBeGreaterThan(0);
    expect(seen.every(state => state.connected || state.connecting)).toBe(true);

    expect(provider.doc.isDestroyed).toBe(unsent);
    expect(result.current.error).toBeNull();
    if (!unsent) {
      expect(result.current.synced).toBe(true);
      expect(sockets.FakeProvider.opened).toHaveLength(1);
      return;
    }
    await waitFor(() => expect(sockets.FakeProvider.opened).toHaveLength(2));
    const next = sockets.FakeProvider.opened[1];
    expect(result.current).toMatchObject({ synced: false, connecting: true });
    act(() => connect(next, undefined, false));
    await answers(VIEWER);
    expect(result.current).toMatchObject({ connected: true, synced: true });
    expect(result.current.room?.doc).toBe(next.doc);
    expect(sockets.FakeProvider.opened).toHaveLength(2);
  });
});

describe('the copy of a tab that a first sync sets aside', () => {
  it('opens behind the tab on screen, also while the editor has another change to draw', () => {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [workflow('room-1', 'Shared', [node('a')])], activeIndex: 0 }));
    const { result } = renderHook(() => useWorkflow());
    act(() => {
      const now = result.current;
      now.updateWorkflow(0, { name: 'Renamed' });
      openCopyTab({
        getTabs: () => ({ workflows: now.workflows, activeIndex: now.activeIndex, unsaved: now.dirtyIds }),
        updateTab: now.updateWorkflow, addTab: now.addTab, showTab: now.setActiveIndex,
      }, { ...workflow('copy', 'Shared (my copy)', [node('mine')]), id: 'copy' });
    });
    expect(result.current.workflows.map(tab => [tab.id, tab.name])).toEqual([['room-1', 'Renamed'], ['copy', 'Shared (my copy)']]);
    expect(result.current.activeIndex).toBe(0);
  });
});

describe('a guest whose role the host changes', () => {
  const LOWERED = 'You can only view this workflow now';
  const RAISED = 'You can edit this workflow now';
  const KEPT = 'Your version was kept in a tab of its own';
  const FIRST = [LOWERED, RAISED, KEPT];
  let server: Y.Doc;

  beforeEach(() => {
    dismissAllNotifications();
    workflowDocuments.reset();
    backend.asked = [];
    backend.role = async () => 'editor';
    backend.others = [{ workflow_id: 'room-1', session_id: 'session-host' }];
    server = roomOf(workflow('room-1', 'Host workflow', [node('h1')]));
    store.set(cloudConfigAtom, { editorMode: false, user: null } as unknown as CloudConfig);
    store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
    store.set(collabRequestsAtom, []);
    store.set(authUserAtom, { id: 'guest-1', name: 'Grace', color: '#123456' });
    store.set(showAuthDialogAtom, false);
    store.set(requestedWorkflowIdAtom, null);
  });
  afterEach(() => {
    act(() => dismissCollab());
    for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
    store.set(cloudConfigAtom, null);
  });

  /** What the person was told about their role and their version, oldest first. */
  const told = () => getNotificationsSnapshot().filter(toast => FIRST.includes(String(toast.title)))
    .map(toast => [toast.title, toast.message]).reverse();
  const lowered = [LOWERED, 'What you change from here on stays on your screen; the others do not see it.'];
  const nodes = (tab: Workflow) => tabNodes(tab).map(([id]) => id);
  const inRoom = () => roomNodes(server).map(([id]) => id);
  const live = () => store.get(collabConnectionAtom).synced;

  function hostAdds(id: string) {
    const host = arrived(server);
    host.getMap('nodes').set(id, { id, type: 'fastqc', position: [0, 0], params: {} });
    syncTo(host, server);
  }
  /** The next provider of the shared tab, once the editor has made it. */
  async function nextProvider(count: number): Promise<Provider> {
    await waitFor(() => expect(sockets.FakeProvider.opened).toHaveLength(count));
    return sockets.FakeProvider.opened[count - 1];
  }
  /** An edit on the canvas of the shared tab. */
  function addNode(api: { current: Editor }, id: string) {
    const edited = [...api.current.workflows[1].nodes, node(id)];
    act(() => {
      collabRoom.current?.onNodesChanged(edited);
      api.current.editWorkflow(1, { nodes: edited });
    });
  }
  /** A guest with a workflow of their own has joined the host's room, in a tab of its own. */
  async function joined() {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [workflow('mine', 'My analysis', [node('m1')])], activeIndex: 0 }));
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    act(() => requestCollab({ type: 'join', target: { workflowId: 'room-1', inviteToken: 'tok' } }));
    const provider = await nextProvider(1);
    act(() => connect(provider, server));
    await waitFor(() => expect(live()).toBe(true));
    const editor = api as { current: Editor };
    await waitFor(() => expect(nodes(editor.current.workflows[1])).toEqual(['h1']));
    act(() => { provider.answer(); provider.answer(); });
    return { api: editor, view, provider };
  }
  const look = (api: { current: Editor }, index: number) => act(() => api.current.setActiveIndex(index));

  /** The host lowers the role on an app from before the code for that: its close reads as a removal, and the person is out until they come back to the tab. */
  function closedForRole(provider: Provider) {
    backend.role = async () => 'viewer';
    act(() => provider.emit('connection-close', { code: 4403, reason: 'Collaboration access changed' }));
  }

  it('from editor to viewer sees the session\'s version when they come back, and has their own in a second tab', async () => {
    const { api, view, provider } = await joined();
    expect(collabRoom.current?.canWrite()).toBe(true);
    closedForRole(provider);
    expect(store.get(collabConnectionAtom).error).toBe('Collaboration access changed');
    addNode(api, 'mine');
    hostAdds('h2');

    look(api, 0);
    look(api, 1);
    const back = await nextProvider(2);
    expect(back.name).toBe('room-1');
    act(() => connect(back, server, false));
    await waitFor(() => expect(live()).toBe(true));
    await passes(100);

    expect(store.get(collabSessionAtom).joined).toEqual({ workflowId: 'room-1', role: 'viewer' });
    expect(collabRoom.current?.canWrite()).toBe(false);
    expect(collabRoom.current?.viewerOfSession()).toBe(true);
    expect(api.current.workflows.map(tab => [tab.name, nodes(tab)])).toEqual([
      ['My analysis', ['m1']], ['Host workflow', ['h1', 'h2']], ['Host workflow (my copy)', ['h1', 'mine']],
    ]);
    expect(api.current.activeIndex).toBe(1);
    // Nothing of theirs is in the document, so nothing can go out later.
    expect(roomNodes(back.doc).map(([id]) => id)).toEqual(['h1', 'h2']);
    expect(getDialogSnapshot()).toEqual([]);
    expect(told()).toEqual([lowered, [KEPT, 'Host workflow (my copy)']]);
    view.unmount();
  });

  /** The host changes the role: the backend closes the open socket with the code for that, and the provider opens the next one. */
  function closedForNewRole(provider: Provider, role: 'viewer' | 'editor') {
    backend.role = async () => role;
    act(() => provider.fail({ code: 4411, reason: 'Your role in this session changed' }));
    expect(store.get(collabConnectionAtom)).toMatchObject({ error: null, connecting: true });
  }

  it('from editor to viewer is back by themselves, on the tab they look at, and what they had not sent stays as a copy', async () => {
    const { api, view, provider } = await joined();
    closedForNewRole(provider, 'viewer');
    addNode(api, 'mine');
    hostAdds('h2');
    act(() => connect(provider, server, false));
    // The room is met anew, because the document holds what the room will never take.
    const anew = await nextProvider(2);
    act(() => connect(anew, server, false));
    await waitFor(() => expect(live()).toBe(true));
    await passes(100);

    expect(api.current.activeIndex).toBe(1);
    expect(store.get(collabSessionAtom).joined).toEqual({ workflowId: 'room-1', role: 'viewer' });
    expect(collabRoom.current?.canWrite()).toBe(false);
    expect(api.current.workflows.slice(1).map(tab => tab.name)).toEqual(['Host workflow', 'Host workflow (my copy)']);
    expect(nodes(api.current.workflows[1])).toEqual(['h1', 'h2']);
    expect(nodes(api.current.workflows[2])).toContain('mine');
    expect(inRoom()).toEqual(['h1', 'h2']);
    expect(store.get(collabConnectionAtom).error).toBeNull();
    expect(getDialogSnapshot()).toEqual([]);
    expect(told()).toEqual([lowered, [KEPT, 'Host workflow (my copy)']]);
    view.unmount();
  });

  it('from viewer to editor is back by themselves, and what they write reaches the room', async () => {
    const { api, view, provider } = await joined();
    closedForNewRole(provider, 'viewer');
    act(() => connect(provider, server, false));
    await waitFor(() => expect(collabRoom.current?.canWrite()).toBe(false));
    closedForNewRole(provider, 'editor');
    act(() => connect(provider, server));
    await waitFor(() => expect(collabRoom.current?.canWrite()).toBe(true));
    await waitFor(() => expect(live()).toBe(true));
    addNode(api, 'mine');
    act(() => syncTo(provider.doc, server));
    expect(inRoom()).toEqual(['h1', 'mine']);
    expect(sockets.FakeProvider.opened).toHaveLength(1);
    expect(api.current.workflows).toHaveLength(2);
    expect(told()).toEqual([lowered, [RAISED, undefined]]);
    view.unmount();
  });

  it('is out for good when they are removed: nothing connects again', async () => {
    const { view, provider } = await joined();
    act(() => provider.fail({ code: 4403, reason: 'The host removed your access to this room' }));
    await passes(5000);
    expect(provider.shouldConnect).toBe(false);
    expect(store.get(collabConnectionAtom)).toMatchObject({
      connected: false, connecting: false, error: 'The host removed your access to this room',
    });
    expect(sockets.FakeProvider.opened).toHaveLength(1);
    view.unmount();
  });

  it('from editor to viewer without changes of their own gets no copy', async () => {
    const { api, view, provider } = await joined();
    closedForRole(provider);
    hostAdds('h2');
    look(api, 0);
    look(api, 1);
    const back = await waitFor(() => {
      const last = sockets.FakeProvider.opened.at(-1)!;
      expect(last).not.toBe(provider);
      expect(last.name).toBe('room-1');
      return last;
    });
    act(() => connect(back, server, false));
    await waitFor(() => expect(nodes(api.current.workflows[1])).toEqual(['h1', 'h2']));
    await passes(100);

    expect(api.current.workflows).toHaveLength(2);
    expect(getDialogSnapshot()).toEqual([]);
    expect(told()).toEqual([lowered]);
    view.unmount();
  });

  it('from viewer to editor may write from the next connection on, and is told so', async () => {
    const { view, provider } = await joined();
    backend.role = async () => 'viewer';
    act(() => provider.fail());
    act(() => connect(provider, server, false));
    await waitFor(() => expect(collabRoom.current?.canWrite()).toBe(false));
    backend.role = async () => 'editor';
    act(() => provider.fail());
    act(() => connect(provider, server));
    await waitFor(() => expect(collabRoom.current?.canWrite()).toBe(true));

    expect(told()).toEqual([lowered, [RAISED, undefined]]);
    // The same answer again says nothing.
    act(() => provider.fail());
    act(() => connect(provider, server));
    await waitFor(() => expect(live()).toBe(true));
    expect(told()).toHaveLength(2);
    view.unmount();
  });

  it('is asked for the joined room only, without the invitation, and a host is never asked', async () => {
    const { view, provider } = await joined();
    expect(backend.asked).toEqual(['room-1']);
    act(() => provider.fail());
    act(() => connect(provider, server));
    await waitFor(() => expect(live()).toBe(true));
    expect(backend.asked).toEqual(['room-1', 'room-1']);
    view.unmount();
    act(() => dismissCollab());

    backend.asked = [];
    backend.others = [];
    act(() => {
      store.set(requestedWorkflowIdAtom, null);
      store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    });
    const host = render(<EditorWithRoom api={{ current: null }} />);
    const own = await nextProvider(2);
    act(() => connect(own, roomOf(workflow(own.name, 'My analysis', [node('m1')]))));
    // At once: there is nothing to wait for.
    expect(live()).toBe(true);
    expect(collabRoom.current?.canWrite()).toBe(true);
    expect(backend.asked).toEqual([]);
    host.unmount();
  });

  it.each([
    ['with an edit the room never got: the tab takes the room and the edit stays in a copy', true],
    ['with nothing unsent: the document is kept and there is no copy', false],
  ])('while they look at another tab, where nothing is closed, %s', async (_case, unsent) => {
    const { api, view, provider } = await joined();
    // Into the document; no answer of the room comes any more, and it never got it.
    if (unsent) addNode(api, 'mine');
    look(api, 0);
    backend.role = async () => 'viewer';
    hostAdds('h2');

    look(api, 1);
    const back = await nextProvider(2);
    expect(back.doc).toBe(provider.doc);
    act(() => connect(back, server, false));
    if (unsent) {
      const anew = await nextProvider(3);
      expect(anew.doc).not.toBe(provider.doc);
      act(() => connect(anew, server, false));
    }
    await waitFor(() => expect(live()).toBe(true));
    await passes(100);

    expect(api.current.workflows.slice(1).map(tab => [tab.name, nodes(tab)])).toEqual([
      ['Host workflow', ['h1', 'h2']],
      ...(unsent ? [['Host workflow (my copy)', ['h1', 'h2', 'mine']]] : []),
    ]);
    expect(provider.doc.isDestroyed).toBe(unsent);
    expect(inRoom()).toEqual(['h1', 'h2']);
    expect(told()).toEqual([lowered, ...(unsent ? [[KEPT, 'Host workflow (my copy)']] : [])]);
    expect(store.get(collabConnectionAtom).error).toBeNull();
    expect(getDialogSnapshot()).toEqual([]);
    view.unmount();
  });

  it('keeps the newest role when an answer about the connection before comes late', async () => {
    const { view, provider } = await joined();
    const first = deferred<string>();
    backend.role = () => first.promise;
    act(() => provider.fail());
    act(() => connect(provider, server));
    backend.role = async () => 'viewer';
    act(() => provider.fail());
    act(() => connect(provider, server, false));
    await waitFor(() => expect(collabRoom.current?.canWrite()).toBe(false));
    await act(async () => { first.resolve('editor'); });
    await passes(100);

    expect(collabRoom.current?.canWrite()).toBe(false);
    expect(told()).toEqual([lowered]);
    view.unmount();
  });

  it.each([
    ['has written into the document', 'mine'],
    ['has a question open', null],
  ])('to viewer, told only after the first sync %s: the room is opened anew and their version is kept', async (_case, answer) => {
    const { api, view, provider } = await joined();
    closedForRole(provider);
    addNode(api, 'mine');
    hostAdds('h2');
    const late = deferred<string>();
    backend.role = () => late.promise;
    look(api, 0);
    look(api, 1);
    const back = await nextProvider(2);
    act(() => connect(back, server, false));
    await passes(ROLE_WAIT_MS);
    // Known as an editor so far, they are asked.
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    if (answer) {
      await act(async () => { resolveDialog(getDialogSnapshot()[0].id, answer); });
      expect(roomNodes(back.doc).map(([id]) => id)).toEqual(['h1', 'mine']);
    }

    backend.role = async () => 'viewer';
    await act(async () => { late.resolve('viewer'); });
    // A question that cannot be acted on any more does not stay on the screen.
    expect(getDialogSnapshot()).toEqual([]);
    const anew = await nextProvider(3);
    expect(back.doc.isDestroyed).toBe(true);
    act(() => connect(anew, server, false));
    await waitFor(() => expect(live()).toBe(true));
    await passes(100);

    expect(api.current.workflows.slice(1).map(tab => [tab.name, nodes(tab)])).toEqual([
      ['Host workflow', ['h1', 'h2']], ['Host workflow (my copy)', ['h1', 'mine']],
    ]);
    expect(inRoom()).toEqual(['h1', 'h2']);
    expect(getDialogSnapshot()).toEqual([]);
    expect(told()).toEqual([lowered, [KEPT, 'Host workflow (my copy)']]);
    view.unmount();
  });

  it('that cannot be told changes nothing about what they may do', async () => {
    const { view, provider } = await joined();
    backend.role = async () => { throw new Error('down'); };
    act(() => provider.fail());
    act(() => connect(provider, server));
    await waitFor(() => expect(live()).toBe(true));
    expect(collabRoom.current?.canWrite()).toBe(true);
    // An answer without a role is none.
    backend.role = async () => '';
    act(() => provider.fail());
    act(() => connect(provider, server));
    await waitFor(() => expect(live()).toBe(true));
    expect(collabRoom.current?.canWrite()).toBe(true);
    expect(told()).toEqual([]);
    expect(vi.mocked(logError).mock.calls.map(([where]) => where)).toEqual(['collab.room.role', 'collab.room.role']);
    view.unmount();
  });
});
