// Undo and redo in a live room: a step holds only what this person did, and
// it is taken back in the tab as it is now, so what the others did stays, in
// the tab and in the room.

import { act, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import type { Graph } from '../features/workflow/documents';
import { applyStepOnto } from '../features/workflow/roomSteps';
import { getNotificationsSnapshot } from '../state/notifications';
import type { Workflow, WorkflowEdge, WorkflowNode, WorkflowParameter } from '../types';
import { endSession, openLiveRoom, startSession, stored, type LiveRoom } from './helpers/liveRoom';
import { sessionDocs } from './helpers/roomConnection';
import { node, roomAnswers, workflow } from './helpers/roomHost';
import '../i18n';

vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'local', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/useCollab', async () => ({ useCollab: (await import('./helpers/roomConnection')).useRoomConnection }));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
vi.mock('../hooks/collab/useAuth', () => ({
  useAuth: () => ({
    authUser: { id: 'user-1', name: 'Ada', color: '#123456' }, authReady: true, showAuthDialog: false,
    setShowAuthDialog: () => undefined, handleAuthLogin: () => undefined, handleAuthClose: () => undefined,
  }),
}));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})),
  apiGet: vi.fn(async (path: string) => (path === '/api/collab/presence' ? { users: [] } : {})),
  apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const link = (from: string, to: string): WorkflowEdge => (
  { id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } }
);
const linkIds = (list: Iterable<unknown>) => [...list].map(edge => (edge as WorkflowEdge).id).sort();
/** The node `id` with these values, every other node as it is. */
const withParams = (id: string, params: Record<string, unknown>) => (tab: Workflow): Partial<Workflow> => (
  { nodes: tab.nodes.map(item => (item.id === id ? { ...item, params } : item)) }
);
const set = (id: string, params: Record<string, unknown> = {}) => (room: Y.Doc) => {
  room.getMap('nodes').set(id, stored(id, params));
};
const notices = () => getNotificationsSnapshot().map(notice => notice.title);
const KEPT = 'Part of that step was kept';

let room: LiveRoom;
/** The tab and the room both hold these nodes, each with its values. */
const expectBoth = (nodes: Array<[string, unknown]>) => expect(room.nodes()).toEqual({ tab: nodes, room: nodes });

describe('a step taken in a graph that has moved on', () => {
  const graph = (nodes: WorkflowNode[], edges: WorkflowEdge[] = [], parameters: WorkflowParameter[] = []): Graph => ({ nodes, edges, parameters });
  const ids = (value: Graph) => value.nodes.map(item => item.id);

  it('is the whole graph it goes to where nothing has moved', () => {
    const from = graph([node('a'), node('b')]);
    const to = graph([node('b'), node('a')]);
    expect(applyStepOnto(from, to, { ...from })).toEqual({ graph: to, left: 0 });
    expect(applyStepOnto(from, to, { ...from }).graph).toBe(to);
  });

  it('puts an entry in at its place, or at the end of a list that has become shorter', () => {
    const before = graph([node('a'), node('b'), node('frame'), node('c')]);
    const after = graph([node('a'), node('b'), node('c')]);
    expect(ids(applyStepOnto(after, before, graph([node('a'), node('b'), node('c'), node('theirs')])).graph)).toEqual(['a', 'b', 'frame', 'c', 'theirs']);
    expect(ids(applyStepOnto(after, before, graph([node('theirs')])).graph)).toEqual(['theirs', 'frame']);
  });

  it('counts what someone else changed or deleted since, and not what is there already', () => {
    const before = graph([node('a'), node('b'), node('c'), node('d')]);
    const after = graph([node('a', { x: 1 }), node('b', { x: 1 }), node('c', { x: 1 }), node('d', { x: 1 })]);
    // a untouched, b changed, c deleted, d set back by someone else.
    const now = graph([node('a', { x: 1 }), node('b', { x: 2 }), node('d')]);
    const { graph: next, left } = applyStepOnto(after, before, now);
    expect(next.nodes.map(item => [item.id, item.params])).toEqual([['a', {}], ['b', { x: 2 }], ['d', {}]]);
    expect(left).toBe(2);
  });
});

describe('undo in a live room', () => {
  beforeEach(startSession);
  afterEach(() => {
    room.unmount();
    endSession();
  });

  it('a room taken at the join is no step: undo right after it does nothing, and after an own edit takes back only that edit', async () => {
    const session = workflow('wf', 'Shared', [node('a', { threads: 8 }), node('theirs')]);
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a')]), { holds: session });
    const taken: Array<[string, unknown]> = [['a', { threads: 8 }], ['theirs', {}]];
    await waitFor(() => expectBoth(taken));
    expect(room.api.current.history.canUndo()).toBe(false);
    await room.undo();
    expectBoth(taken);

    room.edit(tab => ({ nodes: [...tab.nodes, node('mine')] }));
    expectBoth([...taken.slice(0, 1), ['mine', {}], ...taken.slice(1)]);
    await room.undo();
    expectBoth(taken);
    expect(room.api.current.history.canUndo()).toBe(false);
    expect(notices()).toEqual([]);
  });

  it('takes back the person\'s own node and leaves the one a collaborator added after it; redo brings the own one back', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a')]));
    room.edit(tab => ({ nodes: [...tab.nodes, node('mine')] }));
    room.collaborator(set('theirs', { threads: 8 }));

    await room.undo();
    expectBoth([['a', {}], ['theirs', { threads: 8 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);

    await room.redo();
    expectBoth([['a', {}], ['mine', {}], ['theirs', { threads: 8 }]]);
    expect(notices()).toEqual([]);
  });

  it('takes back the person\'s own edit while a collaborator types into another node, not their last keystroke', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('theirs', { text: '' })]));
    room.edit(withParams('a', { x: 1 }));
    for (const text of ['h', 'he', 'hel']) room.collaborator(set('theirs', { text }));

    await room.undo();
    expectBoth([['a', {}], ['theirs', { text: 'hel' }]]);
  });

  it('keeps the person\'s own step undoable however many changes a collaborator makes', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('theirs', { n: 0 })]));
    room.edit(withParams('a', { x: 1 }));
    for (let n = 1; n <= 55; n += 1) room.collaborator(set('theirs', { n }));

    let undos = 0;
    for (; undos < 80 && room.api.current.history.canUndo(); undos += 1) await room.undo();
    expect(undos).toBe(1);
    expectBoth([['a', {}], ['theirs', { n: 55 }]]);
  });

  it('leaves a node a collaborator changed after the step as they left it, and says so once', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a')]));
    room.edit(withParams('a', { x: 1 }));
    room.collaborator(set('a', { x: 1, y: 2 }));

    await room.undo();
    expectBoth([['a', { x: 1, y: 2 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);
    await waitFor(() => expect(notices()).toEqual([KEPT]));
  });

  it('takes back the rest of a step when a collaborator changed one of its nodes', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    room.edit(tab => ({ nodes: tab.nodes.map(item => ({ ...item, params: { mine: true } })) }));
    room.collaborator(set('b', { mine: true, theirs: true }));

    await room.undo();
    expectBoth([['a', {}], ['b', { mine: true, theirs: true }]]);
    await waitFor(() => expect(notices()).toEqual([KEPT]));
  });

  it('takes back a group of the person\'s edits and leaves what a collaborator changed between them', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    act(() => room.api.current.history.begin());
    room.edit(withParams('a', { x: 1 }));
    room.collaborator(set('b', { theirs: 1 }));
    room.edit(tab => ({ nodes: [...tab.nodes, node('c')] }));
    act(() => { room.api.current.history.end(); });
    expect(room.api.current.history.canUndo()).toBe(true);

    await room.undo();
    expectBoth([['a', {}], ['b', { theirs: 1 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);
    await room.redo();
    expectBoth([['a', { x: 1 }], ['b', { theirs: 1 }], ['c', {}]]);
  });

  it('takes back a group whose last edit came before a collaborator\'s change of a node the group changed too', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    act(() => room.api.current.history.begin());
    room.edit(tab => ({ nodes: tab.nodes.map(item => ({ ...item, params: { mine: true } })) }));
    room.collaborator(set('b', { theirs: 1 }));
    act(() => { room.api.current.history.end(); });

    await room.undo();
    expectBoth([['a', {}], ['b', { theirs: 1 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);
    await room.redo();
    expectBoth([['a', { mine: true }], ['b', { theirs: 1 }]]);
  });

  it('takes back an edit that still waited for its step when a collaborator changed another node', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    room.edit(withParams('a', { x: 1 }), { step: false });
    room.collaborator(set('b', { theirs: 1 }));

    await room.undo();
    expectBoth([['a', {}], ['b', { theirs: 1 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);
  });

  it('keeps an edit that does not go through the history, such as a node dialog\'s, as a step of its own', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    room.edit(withParams('a', { x: 1 }));
    room.dialogEdit(nodes => nodes.map(item => (item.id === 'b' ? { ...item, params: { dialog: 1 } } : item)));

    await room.undo();
    expectBoth([['a', { x: 1 }], ['b', {}]]);
    await room.undo();
    expectBoth([['a', {}], ['b', {}]]);
  });

  it('keeps it a step also when it is drawn together with a collaborator\'s change, which is none', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b'), node('theirs')]));
    room.edit(withParams('a', { x: 1 }));
    act(() => {
      room.collaborator(set('theirs', { n: 1 }), { drawn: false });
      room.dialogEdit(nodes => nodes.map(item => (item.id === 'b' ? { ...item, params: { dialog: 1 } } : item)));
    });

    await room.undo();
    expectBoth([['a', { x: 1 }], ['b', {}], ['theirs', { n: 1 }]]);
    await room.undo();
    expectBoth([['a', {}], ['b', {}], ['theirs', { n: 1 }]]);
    expect(room.api.current.history.canUndo()).toBe(false);
  });

  it('keeps it a step after a change of the room that no step could hold (a new name)', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    room.edit(withParams('a', { x: 1 }));
    room.collaborator(server => server.getMap('meta').set('name', 'Renamed'));
    expect(room.tab().name).toBe('Renamed');
    room.dialogEdit(nodes => nodes.map(item => (item.id === 'b' ? { ...item, params: { dialog: 1 } } : item)));

    await room.undo();
    expectBoth([['a', { x: 1 }], ['b', {}]]);
  });

  it('works without a notice after the room handed the tab its own content back in other objects and another order of keys', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a', { k: 'v', x: 0 }), node('b')]));
    room.edit(withParams('a', { k: 'v', x: 1 }));
    room.collaborator(server => {
      server.getMap('nodes').set('a', { params: { x: 1, k: 'v' }, position: [0, 0], type: 'fastqc', id: 'a' });
    });

    await room.undo();
    expectBoth([['a', { k: 'v', x: 0 }], ['b', {}]]);
    expect(room.api.current.history.canUndo()).toBe(false);
    await new Promise(resolve => setTimeout(resolve, 50));
    expect(notices()).toEqual([]);
  });

  it('brings back a node the person deleted, with its links, and does not bring back one a collaborator deleted', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b'), node('c')], { edges: [link('a', 'b'), link('b', 'c')] }));
    room.edit(tab => ({ nodes: tab.nodes.filter(item => item.id !== 'b'), edges: [] }));
    room.collaborator(server => server.getMap('nodes').delete('c'));

    await room.undo();
    expectBoth([['a', {}], ['b', {}]]);
    // The link to the node that is gone has nothing to hold on to.
    expect(linkIds(room.tab().edges)).toEqual(['a-b']);
    expect(linkIds(room.server.getMap('edges').values())).toEqual(['a-b']);
    expect(room.api.current.history.canUndo()).toBe(false);
  });

  it('does not bring back a link a collaborator deleted that has the id of a node', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('1'), node('2')], { edges: [{ ...link('1', '2'), id: '1' }] }));
    room.edit(withParams('2', { x: 1 }));
    room.collaborator(server => server.getMap('edges').delete('1'));
    expect(room.tab().edges).toEqual([]);

    await room.undo();
    expectBoth([['1', {}], ['2', {}]]);
    expect(room.tab().edges).toEqual([]);
    expect(room.server.getMap('edges').size).toBe(0);
    expect(room.api.current.history.canUndo()).toBe(false);
  });

  it('takes a collaborator\'s link away with the person\'s node it leads to', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a')]));
    room.edit(tab => ({ nodes: [...tab.nodes, node('mine')] }));
    room.collaborator(server => server.getMap('edges').set('a-mine', link('a', 'mine')));
    expect(linkIds(room.tab().edges)).toEqual(['a-mine']);

    await room.undo();
    expectBoth([['a', {}]]);
    expect(room.tab().edges).toEqual([]);
    expect(room.server.getMap('edges').size).toBe(0);
  });

  it('puts nodes taken out of their frame back into it', async () => {
    const frame: WorkflowNode = { id: 'frame', type: 'group', position: [0, 0], params: {}, ui: { title: 'QC' } };
    room = await openLiveRoom(workflow('wf', 'Shared', [frame, { ...node('a'), parentId: 'frame' }, node('theirs')]));
    // Ungroup: the frame goes, its node stays where it is.
    room.edit(tab => ({
      nodes: tab.nodes.filter(item => item.id !== 'frame').map(item => {
        const { parentId: _parentId, ...rest } = item;
        return rest;
      }),
    }));
    room.collaborator(set('theirs', { n: 1 }));

    await room.undo();
    expectBoth([['a', {}], ['frame', {}], ['theirs', { n: 1 }]]);
    expect(room.tab().nodes.find(item => item.id === 'a')?.parentId).toBe('frame');
    expect((room.server.getMap('nodes').get('a') as WorkflowNode).parentId).toBe('frame');
    expect(room.tab().nodes[0].id).toBe('frame');
  });

  it('takes back an edit of the parameters, and leaves them once a collaborator changed them after it', async () => {
    const threads = (value: number): WorkflowParameter[] => [{ name: 'threads', type: 'INT', value }];
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a')], { parameters: threads(1) }));
    room.edit(() => ({ parameters: threads(2) }));
    room.collaborator(set('theirs'));
    await room.undo();
    room.nodes();
    expect(room.tab().parameters).toEqual(threads(1));
    expect(room.server.getMap('meta').get('parameters')).toEqual(threads(1));

    room.edit(() => ({ parameters: threads(3) }));
    room.collaborator(server => server.getMap('meta').set('parameters', threads(16)));
    await room.undo();
    room.nodes();
    expect(room.tab().parameters).toEqual([expect.objectContaining({ name: 'threads', value: 16 })]);
    expect(room.server.getMap('meta').get('parameters')).toEqual(threads(16));
    await waitFor(() => expect(notices()).toEqual([KEPT]));
  });

  it('leaves how far a node is opened as it is, also on a node it changes', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a'), node('b')]));
    room.edit(withParams('a', { x: 1 }));
    room.collaborator(set('theirs'));
    room.edit(tab => ({ nodes: tab.nodes.map(item => ({ ...item, ui: { paramsExpanded: 'more' as const } })) }));

    await room.undo();
    expectBoth([['a', {}], ['b', {}], ['theirs', {}]]);
    expect(room.tab().nodes.map(item => item.ui?.paramsExpanded)).toEqual(['more', 'more', 'more']);
    expect(room.api.current.history.canUndo()).toBe(false);
  });

  it('writes an undo into the room as an edit that counts as delivered only once the room has answered', async () => {
    room = await openLiveRoom(workflow('wf', 'Shared', [node('a')]));
    room.edit(tab => ({ nodes: [...tab.nodes, node('mine')] }));
    roomAnswers(sessionDocs(), 'wf');
    const { delivery } = sessionDocs().get('wf')!;
    expect(delivery.settled).toBe(true);

    await room.undo();
    expect(delivery.settled).toBe(false);
    roomAnswers(sessionDocs(), 'wf');
    expect(delivery.settled).toBe(true);
  });
});
