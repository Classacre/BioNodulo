// A room and its tab exchange changes entry by entry. Changes from the room
// are applied to the tab as it is when they land, and a local edit writes into
// the room only what it changed in the tab as last drawn. So two changes from
// the room that arrive before the editor draws again both stand, and a local
// edit made from a tab that does not show a room change yet neither drops
// that change here nor writes the old value back over the room.
//
// The first block runs without act(): React renders when its scheduler gets to
// it, as in a browser, so changes can arrive between a render and the next.

import { act, render, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import type { RoomDocs } from '../collab/roomDocs';
import { RoomSync, type RoomHost } from '../collab/roomSync';
import type { CollabRoomState } from '../collab/useCollab';
import { roomContentId, workflowToDoc } from '../collab/yjsDoc';
import { foreignContent, noteForeignContent, runContentKey } from '../features/runs/foreignContent';
import { workflowDocuments } from '../features/workflow/documents';
import { LOCAL_WORKFLOWS_KEY, LocalWorkflowWriter, readStoredLocalWorkflows } from '../features/workflow/localWorkflowStore';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { rebaseEdit, rebaseList } from '../hooks/workflow/rebaseEdit';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabRequestsAtom, collabRoom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION,
} from '../state/collabSession';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { EditorWithRoom, type Editor } from './helpers/editorWithRoom';
import { roomHost, syncFrom, syncTo, workflow } from './helpers/roomHost';
import type { Comment } from '../collab/types';
import '../i18n';

const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'local' as 'local' | 'cloud', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/config', () => transport);

// The room's connection for the editor with its collaboration unit: what
// useCollab reports, with the document the session keeps for a workflow.
const connection = vi.hoisted(() => {
  const closed = {
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  };
  return { closed, state: closed as unknown, listeners: new Set<() => void>(), docs: null as unknown };
});
function report(next: Partial<CollabRoomState>) {
  connection.state = { ...(connection.state as CollabRoomState), ...next };
  connection.listeners.forEach(listener => listener());
}
vi.mock('../collab/useCollab', () => ({
  useCollab: (_workflowId: string | null, _user: unknown, docs: unknown) => {
    connection.docs = docs;
    return useSyncExternalStore(
      listener => { connection.listeners.add(listener); return () => { connection.listeners.delete(listener); }; },
      () => connection.state,
    );
  },
}));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})),
  apiGet: vi.fn(async (path: string) => (path === '/api/collab/presence' ? { users: [] } : {})),
  apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: { id: 'user-1', name: 'Ada', color: '#123456' }, authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));
const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), listCloudWorkflows: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));

const store = getDefaultStore();
const localEditor = { editorMode: false, user: null } as unknown as CloudConfig;

function step(id: string, x: number, params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type: 'fastqc', position: [x, 0], params };
}

/**
 * Waits until what a test expects has been drawn: the room's messages and the
 * edits are handed over in timers of their own, and React draws after them,
 * as soon as a loaded machine gets to it.
 */
const drawnWhen = (check: () => void) => waitFor(check, { timeout: 5000 });

/** Waits until no render is pending: one task passed without the editor drawing again. */
async function settled(drawn: { renders: number }): Promise<void> {
  let seen: number;
  do {
    seen = drawn.renders;
    await new Promise(resolve => setTimeout(resolve, 0));
  } while (seen !== drawn.renders);
}

type Placed = Array<[string, [number, number]]>;
const placed = (nodes: readonly WorkflowNode[]): Placed => nodes
  .map((item): [string, [number, number]] => [item.id, item.position])
  .sort(([a], [b]) => (a < b ? -1 : 1));
const roomPlaced = (doc: Y.Doc): Placed => Array.from(doc.getMap('nodes').entries())
  .map(([id, stored]): [string, [number, number]] => [id, (stored as WorkflowNode).position])
  .sort(([a], [b]) => (a < b ? -1 : 1));
const where = (nodes: readonly WorkflowNode[], id: string) => nodes.find(item => item.id === id)?.position;

/**
 * The editor's tabs (the real useWorkflow, one tab) bound to a room the way
 * the collaboration unit binds them: the room finds its tab as last drawn,
 * and hands its changes to updateWorkflowFromRoom. `server` is the room as
 * another participant holds it; `change` makes an edit there and returns the
 * message that carries it.
 */
function editorInRoom(start: Workflow, known: Partial<RoomHost> = {}) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [start] }));
  const drawn = { workflows: [] as Workflow[], renders: 0, each: [] as Workflow[][] };
  const hook = renderHook(() => {
    const editor = useWorkflow();
    // App keeps the tabs as drawn in a ref during its render.
    drawn.workflows = editor.workflows;
    drawn.renders += 1;
    drawn.each.push(editor.workflows);
    return editor;
  });
  const doc = new Y.Doc();
  const sync = new RoomSync(doc, start.id!, roomHost({ current: null }, {
    getWorkflow: () => drawn.workflows.find(tab => tab.id === start.id) ?? null,
    applyRemote: change => hook.result.current.updateWorkflowFromRoom(start.id!, change),
    ...known,
  }));
  act(() => sync.start(true));
  const server = new Y.Doc();
  syncFrom(doc, server);
  const change = (edit: (server: Y.Doc) => void) => {
    const before = Y.encodeStateVector(server);
    server.transact(() => edit(server));
    return Y.encodeStateAsUpdate(server, before);
  };
  const move = (id: string, to: [number, number]) => change(room => {
    room.getMap('nodes').set(id, { ...(room.getMap('nodes').get(id) as object), position: to });
  });
  const receive = (update: Uint8Array) => Y.applyUpdate(doc, update, 'remote');
  // What this editor writes into its room, entry by entry, for its own edits.
  const written: string[] = [];
  for (const kind of ['nodes', 'edges', 'comments', 'meta']) {
    doc.getMap(kind).observe(event => {
      if (event.transaction.origin === 'local') written.push(...Array.from(event.changes.keys.keys()).map(key => `${kind}:${key}`));
    });
  }
  // The tab as last drawn (renderHook hands its result over only after the commit).
  const tab = () => drawn.workflows.find(item => item.id === start.id)!;
  /** An edit of the canvas as App hands it over: made from the tab as drawn, to the room and then to the tab. */
  const editNodes = (edit: (nodes: WorkflowNode[]) => WorkflowNode[]) => {
    const nodes = edit(tab().nodes);
    sync.bridge!.onNodesChanged(nodes);
    hook.result.current.editWorkflow(drawn.workflows.indexOf(tab()), { nodes });
  };
  return { hook, drawn, doc, server, sync, change, move, receive, written, editNodes, tab };
}

const actEnvironment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
let actBefore: boolean | undefined;

describe('changes that arrive between two renders, without act()', () => {
  beforeEach(() => {
    localStorage.clear();
    workflowDocuments.reset();
    store.set(cloudConfigAtom, null);
    actBefore = actEnvironment.IS_REACT_ACT_ENVIRONMENT;
    actEnvironment.IS_REACT_ACT_ENVIRONMENT = false;
  });
  afterEach(() => {
    actEnvironment.IS_REACT_ACT_ENVIRONMENT = actBefore;
  });

  const three = () => workflow('wf', 'Shared', [step('x', 0), step('y', 300), step('z', 600)]);

  it('keeps both of two room changes that arrive in two tasks before the editor draws again', async () => {
    const room = editorInRoom(three());
    const first = room.move('x', [0, 500]);
    const second = room.move('y', [300, 500]);
    const rendersBefore = room.drawn.renders;
    let rendersBetween = -1;
    // Two socket messages, both waiting when the first is handled: React's
    // render, scheduled by the first, comes after the second.
    setTimeout(() => room.receive(first), 0);
    setTimeout(() => { rendersBetween = room.drawn.renders - rendersBefore; room.receive(second); }, 0);
    await drawnWhen(() => {
      expect(where(room.tab().nodes, 'x')).toEqual([0, 500]);
      expect(where(room.tab().nodes, 'y')).toEqual([300, 500]);
    });
    expect(rendersBetween).toBe(0);

    // The next local edit, of another node, leaves both changes in the room.
    room.editNodes(nodes => nodes.map(item => (item.id === 'z' ? { ...item, position: [600, 200] as [number, number] } : item)));
    await drawnWhen(() => expect(where(room.tab().nodes, 'z')).toEqual([600, 200]));
    syncTo(room.doc, room.server);
    expect(roomPlaced(room.server)).toEqual([['x', [0, 500]], ['y', [300, 500]], ['z', [600, 200]]]);
    expect(placed(room.tab().nodes)).toEqual(roomPlaced(room.server));
    expect(room.written).toEqual(['nodes:z']);
    room.sync.stop();
    room.hook.unmount();
  });

  it('keeps both when the two are handled back to back in one chain of microtasks', async () => {
    const room = editorInRoom(three());
    const first = room.move('x', [0, 500]);
    const second = room.move('y', [300, 500]);
    const rendersBefore = room.drawn.renders;
    await Promise.resolve().then(() => room.receive(first)).then(() => room.receive(second));
    expect(room.drawn.renders - rendersBefore).toBe(0);
    await drawnWhen(() => expect(placed(room.tab().nodes)).toEqual([['x', [0, 500]], ['y', [300, 500]], ['z', [600, 0]]]));
    room.sync.stop();
    room.hook.unmount();
  });

  it('is right as before for one message that carries both changes', async () => {
    const room = editorInRoom(three());
    const both = room.change(server => {
      const nodes = server.getMap('nodes');
      nodes.set('x', { ...(nodes.get('x') as object), position: [0, 500] });
      nodes.set('y', { ...(nodes.get('y') as object), position: [300, 500] });
    });
    setTimeout(() => room.receive(both), 0);
    await drawnWhen(() => expect(placed(room.tab().nodes)).toEqual([['x', [0, 500]], ['y', [300, 500]], ['z', [600, 0]]]));
    room.sync.stop();
    room.hook.unmount();
  });

  it('keeps a room change that a local edit made before the next render did not see, here and in the room', async () => {
    const room = editorInRoom(three());
    const first = room.move('x', [0, 500]);
    setTimeout(() => room.receive(first), 0);
    // The local edit (a keystroke in z) is handled in the next task, from the tab as drawn: x still at [0, 0].
    setTimeout(() => {
      expect(where(room.tab().nodes, 'x')).toEqual([0, 0]);
      room.editNodes(nodes => nodes.map(item => (item.id === 'z' ? { ...item, params: { threads: 4 } } : item)));
    }, 0);
    await drawnWhen(() => {
      expect(where(room.tab().nodes, 'x')).toEqual([0, 500]);
      expect(room.tab().nodes.find(item => item.id === 'z')?.params).toEqual({ threads: 4 });
    });
    syncTo(room.doc, room.server);

    expect(roomPlaced(room.server)).toEqual(placed(room.tab().nodes));
    expect((room.server.getMap('nodes').get('z') as WorkflowNode).params).toEqual({ threads: 4 });
    expect(room.written).toEqual(['nodes:z']);
    room.sync.stop();
    room.hook.unmount();
  });

  it('applies links, comments and parameters the same way', async () => {
    const link = (id: string, from: string, to: string): WorkflowEdge => ({ id, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } });
    const note = (id: string, content: string): Comment => ({
      id, workflow_id: 'wf', node_id: null, parent_id: null, user_id: 'u', user_name: 'U', user_color: '#123456',
      content, resolved: false, created_at: '2026-11-28T09:00:00.000Z', updated_at: '2026-11-28T09:00:00.000Z', replies: [],
    });
    const room = editorInRoom(workflow('wf', 'Shared', [step('x', 0), step('y', 300), step('z', 600)], {
      comments: [note('c1', 'first')], parameters: [{ name: 'threads', type: 'INT', value: 4 }],
    }));
    const linkXY = room.change(server => server.getMap('edges').set('xy', link('xy', 'x', 'y')));
    const linkYZ = room.change(server => server.getMap('edges').set('yz', link('yz', 'y', 'z')));
    const theirNote = room.change(server => server.getMap('comments').set('c2', { ...note('c2', 'theirs'), replies: undefined }));
    const theirThreads = room.change(server => server.getMap('meta').set('parameters', [{ name: 'threads', type: 'INT', value: 16 }]));
    for (const update of [linkXY, linkYZ, theirNote, theirThreads]) setTimeout(() => room.receive(update), 0);
    // Before the render: this person resolves the first comment, and undoes a
    // move, which hands over the parameters as the tab drew them.
    setTimeout(() => {
      const shown = room.tab();
      const comments = (shown.comments ?? []).map(item => (item.id === 'c1' ? { ...item, resolved: true } : item));
      room.sync.bridge!.onCommentsChanged(comments);
      room.sync.bridge!.onParametersChanged(shown.parameters);
      room.hook.result.current.editWorkflow(0, { comments, parameters: shown.parameters });
    }, 0);
    await drawnWhen(() => {
      const tab = room.tab();
      expect(tab.edges.map(item => item.id).sort()).toEqual(['xy', 'yz']);
      expect(tab.comments?.map(item => [item.id, item.resolved])).toEqual([['c1', true], ['c2', false]]);
      expect(tab.parameters).toEqual([{ name: 'threads', type: 'INT', value: 16 }]);
    });
    syncTo(room.doc, room.server);

    expect(room.server.getMap('meta').get('parameters')).toEqual([{ name: 'threads', type: 'INT', value: 16 }]);
    expect((room.server.getMap('comments').get('c1') as Comment).resolved).toBe(true);
    expect(room.written).toEqual(['comments:c1']);
    room.sync.stop();
    room.hook.unmount();
  });

  it('still marks the tab as holding content from elsewhere, for every change', async () => {
    const room = editorInRoom(three());
    foreignContent.clear('wf');
    expect(foreignContent.has('wf')).toBe(false);
    const theirs = room.change(server => {
      server.getMap('nodes').set('y', { ...(server.getMap('nodes').get('y') as object), params: { command: 'echo from-the-room' } });
    });
    setTimeout(() => room.receive(room.move('x', [0, 500])), 0);
    setTimeout(() => room.receive(theirs), 0);
    await drawnWhen(() => {
      expect(where(room.tab().nodes, 'x')).toEqual([0, 500]);
      expect(room.tab().nodes.find(item => item.id === 'y')?.params).toEqual({ command: 'echo from-the-room' });
    });
    expect(foreignContent.has('wf')).toBe(true);
    room.sync.stop();
    room.hook.unmount();
  });

  it('applies a room change that arrives before the content the tab just adopted is drawn on top of it', async () => {
    // The tab is the room's tab, unchanged since it last matched; the room moved on meanwhile.
    const sharedStart = workflow('wf', 'Shared', [step('x', 0), step('y', 300)]);
    const server = workflowToDoc(sharedStart, new Y.Doc());
    server.getMap('nodes').set('new', step('new', 900));
    server.getMap('nodes').set('x', { ...step('x', 0), position: [0, 250] });
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [sharedStart] }));
    const drawn = { workflows: [] as Workflow[], renders: 0 };
    const hook = renderHook(() => {
      const editor = useWorkflow();
      drawn.workflows = editor.workflows;
      drawn.renders += 1;
      return editor;
    });
    const doc = new Y.Doc();
    const sync = new RoomSync(doc, 'wf', roomHost({ current: null }, {
      getWorkflow: () => drawn.workflows.find(tab => tab.id === 'wf') ?? null,
      applyRemote: change => hook.result.current.updateWorkflowFromRoom('wf', change),
      role: () => 'localGuest',
      matched: () => roomContentId(sharedStart),
    }));
    sync.start(false);
    const content = Y.encodeStateAsUpdate(server);
    const before = Y.encodeStateVector(server);
    server.getMap('nodes').set('y', { ...step('y', 300), position: [300, 250] });
    const later = Y.encodeStateAsUpdate(server, before);
    // The room's content arrives and the tab takes it; a move follows before the render.
    let rendersBetween = -1;
    const rendersBefore = drawn.renders;
    setTimeout(() => {
      Y.applyUpdate(doc, content, 'remote');
      sync.markSynced();
      Y.applyUpdate(doc, later, 'remote');
      rendersBetween = drawn.renders - rendersBefore;
    }, 0);
    await drawnWhen(() => expect(placed(drawn.workflows[0].nodes)).toEqual([['new', [900, 0]], ['x', [0, 250]], ['y', [300, 250]]]));
    expect(rendersBetween).toBe(0);
    expect(sync.bound).toBe(true);
    sync.stop();
    hook.unmount();
  });

  it('draws once and writes one entry when another participant moves 200 nodes while this one drags', async () => {
    const many = Array.from({ length: 200 }, (_, i) => step(`n${i}`, i * 10));
    const room = editorInRoom(workflow('wf', 'Large', [...many, step('mine', -100)]));
    await settled(room.drawn);
    const before = room.tab().nodes;
    const rendersBefore = room.drawn.renders;
    let rendersBetween = -1;
    // The other participant's 200 moves arrive as 200 messages, handled back
    // to back; this person's drag of their own node ends right after them,
    // before the editor draws again, from the nodes as drawn before the moves.
    const updates = Array.from({ length: 200 }, (_, i) => room.move(`n${i}`, [i * 10, 700]));
    setTimeout(() => {
      for (const update of updates) room.receive(update);
      rendersBetween = room.drawn.renders - rendersBefore;
      room.editNodes(nodes => nodes.map(item => (item.id === 'mine' ? { ...item, position: [-100, 40] as [number, number] } : item)));
    }, 0);
    await drawnWhen(() => {
      expect(where(room.tab().nodes, 'n199')).toEqual([1990, 700]);
      expect(where(room.tab().nodes, 'mine')).toEqual([-100, 40]);
    });
    syncTo(room.doc, room.server);

    const after = room.tab().nodes;
    expect(rendersBetween).toBe(0);
    // The first render after them draws the 200 changes and the drop together:
    // 201 nodes changed, the rest of the list is as it was.
    const firstRender = room.drawn.each[rendersBefore][0].nodes;
    expect(firstRender).toBe(after);
    expect(after.filter(item => !before.includes(item))).toHaveLength(201);
    // The drop writes its own node, and nothing of what the other participant moved.
    expect(room.written).toEqual(['nodes:mine']);
    expect(placed(after)).toEqual(roomPlaced(room.server));
    expect(where(after, 'n199')).toEqual([1990, 700]);
    expect(where(after, 'mine')).toEqual([-100, 40]);
    room.sync.stop();
    room.hook.unmount();
  });
});

describe('a joined tab edited before its room answers', () => {
  it('keeps the edits: they were made from what the invitation handed over, and the room gets them', () => {
    const handed = workflow('wf', 'Shared', [step('a', 0)]);
    const server = new Y.Doc();
    const seed = new Y.Doc();
    const seeded = new RoomSync(seed, 'wf', roomHost({ current: handed }));
    seeded.start(true);
    syncTo(seed, server);
    seeded.stop();
    // The tab opened with the invitation's workflow; the person added a node
    // before the room's code and token were there.
    const tab = { current: { ...handed, nodes: [...handed.nodes, step('mine', 300)] } as Workflow | null };
    const doc = new Y.Doc();
    const sync = new RoomSync(doc, 'wf', roomHost(tab, { role: () => 'cloudGuest', openedWith: () => handed }));
    sync.start(false);
    syncFrom(server, doc);
    sync.markSynced();

    expect(sync.bound).toBe(true);
    expect(placed(tab.current!.nodes)).toEqual([['a', [0, 0]], ['mine', [300, 0]]]);
    expect(roomPlaced(doc)).toEqual([['a', [0, 0]], ['mine', [300, 0]]]);
    sync.stop();
  });
});

describe('an edit made from a list that does not show the newest changes yet', () => {
  const a = step('a', 0);
  const b = step('b', 100);
  it('takes what the edit changed and keeps what changed meanwhile', () => {
    const movedB = { ...b, position: [100, 50] as [number, number] };
    const c = step('c', 200);
    // Drawn: [a, b]. Meanwhile b moved and c arrived. The edit changed a and removed nothing.
    const editedA = { ...a, params: { k: 1 } };
    expect(rebaseList([editedA, b], [a, b], [a, movedB, c])).toEqual([editedA, movedB, c]);
    // An edit that removes b removes it; one that adds d adds it.
    expect(rebaseList([a, step('d', 300)], [a, b], [a, movedB, c])).toEqual([a, step('d', 300), c]);
    // A node removed meanwhile stays removed unless the edit changed it.
    expect(rebaseList([a, b], [a, b], [a])).toEqual([a]);
    // Nothing newer: the edit as it is.
    const drawn = [a, b];
    const edited = [editedA, b];
    expect(rebaseList(edited, drawn, drawn)).toBe(edited);
  });

  it('takes the other values of an edit only where it changed them', () => {
    const drawn = workflow('wf', 'Name', [a]);
    const now = { ...drawn, name: 'Renamed meanwhile', parameters: [{ name: 'p', type: 'INT', value: 2 }] };
    expect(rebaseEdit({ ...drawn, nodes: [a, b] }, drawn, now)).toEqual({ nodes: [a, b] });
    expect(rebaseEdit({ name: 'Mine' }, drawn, now)).toEqual({ name: 'Mine' });
  });
});

describe('undo of an assistant Apply inside a room', () => {
  beforeEach(() => {
    transport.COLLAB_TRANSPORT = 'local';
    localStorage.clear();
    workflowDocuments.reset();
    connection.state = connection.closed;
    store.set(cloudConfigAtom, localEditor);
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    store.set(collabRequestsAtom, []);
    store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
    store.set(showAuthDialogAtom, false);
    store.set(requestedWorkflowIdAtom, null);
  });
  afterEach(() => {
    act(() => dismissCollab());
    store.set(cloudConfigAtom, null);
  });

  it('goes to the room like any edit, and redo brings the draft back there', async () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [workflow('wf', 'Shared', [step('qc', 0)])], activeIndex: 0 }));
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    const docs = connection.docs as RoomDocs;
    const doc = docs.entry('wf', () => new Y.Doc()).doc;
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    await waitFor(() => expect(docs.get('wf')?.sync?.bound).toBe(true));
    const roomIds = () => Array.from(doc.getMap('nodes').keys()).sort();
    expect(roomIds()).toEqual(['qc']);

    // App.handleApplyWorkflow with the assistant's draft.
    const editor = api.current!;
    const draft = workflow('wf', 'Shared', [step('qc', 0), step('trim', 300)]);
    act(() => {
      noteForeignContent(editor.activeWorkflow, draft);
      workflowDocuments.contentReplaced('wf');
      editor.setWorkflow(editor.activeIndex, () => draft);
      collabRoom.current?.replaceWorkflow(draft);
    });
    expect(roomIds()).toEqual(['qc', 'trim']);

    act(() => api.current!.history.undo());
    expect(api.current!.activeWorkflow.nodes.map(item => item.id)).toEqual(['qc']);
    expect(roomIds()).toEqual(['qc']);
    act(() => api.current!.history.redo());
    expect(api.current!.activeWorkflow.nodes.map(item => item.id)).toEqual(['qc', 'trim']);
    expect(roomIds()).toEqual(['qc', 'trim']);
    view.unmount();
  });
});

describe('a viewer of a room', () => {
  beforeEach(() => {
    transport.COLLAB_TRANSPORT = 'local';
    localStorage.clear();
    workflowDocuments.reset();
    connection.state = connection.closed;
    store.set(cloudConfigAtom, localEditor);
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', joined: { workflowId: 'wf', role: 'viewer' } });
    store.set(collabRequestsAtom, []);
    store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
    store.set(showAuthDialogAtom, false);
    store.set(requestedWorkflowIdAtom, null);
  });
  afterEach(() => {
    act(() => dismissCollab());
    store.set(cloudConfigAtom, null);
  });

  it('writes no whole new content into the room: the room keeps what it holds', async () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [workflow('wf', 'Shared', [step('qc', 0)])], activeIndex: 0 }));
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    const docs = connection.docs as RoomDocs;
    const doc = docs.entry('wf', () => new Y.Doc()).doc;
    workflowToDoc(workflow('wf', 'Shared', [step('qc', 0)]), doc);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    await waitFor(() => expect(docs.get('wf')?.sync?.bound).toBe(true));
    expect(collabRoom.current?.canWrite()).toBe(false);

    act(() => collabRoom.current?.replaceWorkflow(workflow('wf', 'Shared', [step('qc', 0), step('trim', 300)])));
    expect(Array.from(doc.getMap('nodes').keys())).toEqual(['qc']);
    view.unmount();
  });
});

describe('a room tab that loads another window\'s newer version', () => {
  beforeEach(() => {
    transport.COLLAB_TRANSPORT = 'local';
    localStorage.clear();
    workflowDocuments.reset();
    connection.state = connection.closed;
    store.set(cloudConfigAtom, localEditor);
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    store.set(collabRequestsAtom, []);
    store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
    store.set(showAuthDialogAtom, false);
    store.set(requestedWorkflowIdAtom, null);
  });
  afterEach(() => {
    act(() => dismissCollab());
    store.set(cloudConfigAtom, null);
  });

  it('hands the loaded content to the room: the loaded entries are set, the ones it lacks are deleted', async () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
      version: 1, activeIndex: 0, workflows: [workflow('wf', 'Shared', [step('x', 0), step('y', 300)])],
    }));
    const api: { current: Editor | null } = { current: null };
    const view = render(<EditorWithRoom api={api} />);
    const docs = connection.docs as RoomDocs;
    const doc = docs.entry('wf', () => new Y.Doc()).doc;
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    await waitFor(() => expect(docs.get('wf')?.sync?.bound).toBe(true));
    expect(roomPlaced(doc)).toEqual([['x', [0, 0]], ['y', [300, 0]]]);

    // Another window of the editor, loaded from the same record, stores its own version of the workflow.
    const other = new LocalWorkflowWriter(() => undefined, readStoredLocalWorkflows(), () => undefined);
    other.schedule([workflow('wf', 'Shared', [step('x', 0, { threads: 8 }), step('w', 900)])], 0);
    other.flush();
    act(() => { window.dispatchEvent(new StorageEvent('storage', { key: LOCAL_WORKFLOWS_KEY })); });
    await waitFor(() => expect(api.current!.saveStateOf('wf')).toBe('stale'));

    await act(async () => { await api.current!.loadLatest('wf'); });
    const tab = api.current!.activeWorkflow;
    expect(placed(tab.nodes)).toEqual([['w', [900, 0]], ['x', [0, 0]]]);
    expect(roomPlaced(doc)).toEqual(placed(tab.nodes));
    expect((doc.getMap('nodes').get('x') as WorkflowNode).params).toEqual({ threads: 8 });

    // A later edit of this person writes only its own change on top of the loaded content.
    act(() => {
      const nodes = api.current!.activeWorkflow.nodes.map(item => (item.id === 'w' ? { ...item, position: [900, 50] as [number, number] } : item));
      collabRoom.current?.onNodesChanged(nodes);
      api.current!.editWorkflow(api.current!.activeIndex, { nodes });
    });
    expect(roomPlaced(doc)).toEqual([['w', [900, 50]], ['x', [0, 0]]]);
    expect(placed(api.current!.activeWorkflow.nodes)).toEqual(roomPlaced(doc));
    view.unmount();
  });
});

// A room's content can hold a link the editor cannot read, inside a subgraph
// where nothing cleans it: reading it threw and the whole change was lost.
describe('a damaged link inside a subgraph that a room hands over', () => {
  const hosting = (edges: unknown[]): WorkflowNode => ({
    id: 'sub', type: 'subgraph', position: [0, 0],
    params: { workflow: { nodes: [step('qc', 0)], edges }, input_ports: [], output_ports: [] },
  } as unknown as WorkflowNode);

  afterEach(() => { foreignContent.clear('wf'); });

  it('is read without throwing, and still counts in what the tab holds', () => {
    const held = workflow('wf', 'Shared', [hosting([])]);
    const handed = workflow('wf', 'Shared', [hosting([{ id: 'e1', to: { node: 'qc', input: 'reads' } }])]);

    expect(() => noteForeignContent(held, handed)).not.toThrow();

    expect(runContentKey(handed)).not.toBe(runContentKey(held));
    expect(foreignContent.has('wf')).toBe(true);
  });
});
