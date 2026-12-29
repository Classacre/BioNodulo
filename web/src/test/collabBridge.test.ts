// Two participants of one room, each with a tab, a room document and the
// binding between them (RoomSync and its bridge). The documents are joined the
// way a server joins them: updates of one are applied to the other, at once or
// when the test delivers them.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { RoomSync, type RoomHost } from '../collab/roomSync';
import { createWorkflowDoc, docToWorkflow, roomContentId, workflowToDoc } from '../collab/yjsDoc';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { roomHost } from './helpers/roomHost';

const ROOM = 'wf-shared';

function node(id: string, extra: Partial<WorkflowNode> = {}): WorkflowNode {
  return { id, type: 'string_primitive', position: [0, 0], params: {}, ...extra };
}

function workflow(nodes: WorkflowNode[] = [], extra: Partial<Workflow> = {}): Workflow {
  return {
    id: ROOM, version: '2.0', app: 'bionodulo', name: 'Shared', description: '',
    nodes, edges: [], outputs: {}, ...extra,
  };
}

/**
 * A participant: a tab that follows what its room hands it, and the edits it
 * makes. `known` says what the first sync is decided from where the case is
 * about that; without it the participant hosts the room alone.
 */
function participant(tab: Workflow, known: Partial<RoomHost> = {}) {
  const doc = createWorkflowDoc(Y.Doc);
  const state = { tab, fills: 0 };
  const sync = new RoomSync(doc, ROOM, roomHost({ current: tab }, {
    getWorkflow: () => state.tab,
    applyRemote: change => { state.tab = { ...state.tab, ...change(state.tab) }; },
    onRemoteFill: () => { state.fills += 1; },
    ...known,
  }));
  return {
    doc, sync, state,
    get tab() { return state.tab; },
    ids: () => state.tab.nodes.map(n => n.id).sort(),
    /** An edit on the canvas: the tab changes and the change is handed to the room. */
    setNodes(nodes: WorkflowNode[]) {
      sync.bridge?.onNodesChanged(nodes);
      state.tab = { ...state.tab, nodes };
    },
    setEdges(edges: WorkflowEdge[]) {
      sync.bridge?.onEdgesChanged(edges);
      state.tab = { ...state.tab, edges };
    },
  };
}

/** Delivers what each document has that the other lacks, as a server relays it. */
function exchange(a: Y.Doc, b: Y.Doc): void {
  const toB = Y.encodeStateAsUpdate(a, Y.encodeStateVector(b));
  const toA = Y.encodeStateAsUpdate(b, Y.encodeStateVector(a));
  Y.applyUpdate(b, toB, 'remote');
  Y.applyUpdate(a, toA, 'remote');
}

/** Relays every update between two documents as it is made. Returns the function that cuts the line. */
function connect(a: Y.Doc, b: Y.Doc): () => void {
  exchange(a, b);
  const relay = (target: Y.Doc) => (update: Uint8Array, origin: unknown) => {
    if (origin !== 'remote') Y.applyUpdate(target, update, 'remote');
  };
  const toB = relay(b);
  const toA = relay(a);
  a.on('update', toB);
  b.on('update', toA);
  return () => { a.off('update', toB); b.off('update', toA); };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe('who fills a room', () => {
  it('fills an empty room from the tab once the room has answered', () => {
    const host = participant(workflow([node('a'), node('b')]));
    host.sync.start(false);
    // The socket is open but the room has not answered: nothing is written yet.
    expect(host.doc.getMap('nodes').size).toBe(0);
    expect(host.sync.bridge).toBeNull();

    host.sync.markSynced();
    expect([...host.doc.getMap('nodes').keys()].sort()).toEqual(['a', 'b']);
    expect(host.doc.getMap('meta').get('name')).toBe('Shared');
    expect(host.sync.bridge).not.toBeNull();
  });

  it('adopts a room that moved on while the tab stayed as it last shared it, instead of writing the tab over it', () => {
    const host = participant(workflow([node('a'), node('b')], { name: 'Hosted' }));
    host.sync.start(true);

    // The joiner still shows the copy it left the room with, with a node the room no longer has.
    const copy = workflow([node('a'), node('stale')], { name: 'Old copy' });
    const guest = participant(copy, { role: () => 'localGuest', countOthers: () => 1, matched: () => roomContentId(copy) });
    guest.sync.start(false);
    expect(guest.doc.getMap('nodes').size).toBe(0);
    connect(host.doc, guest.doc);
    guest.sync.markSynced();

    expect(guest.ids()).toEqual(['a', 'b']);
    expect(guest.tab.name).toBe('Hosted');
    expect(host.ids()).toEqual(['a', 'b']);
    expect([...host.doc.getMap('nodes').keys()].sort()).toEqual(['a', 'b']);
  });

  it('does not bring back a node the room deleted while the joiner was away', () => {
    const host = participant(workflow([node('a'), node('gone')]));
    host.sync.start(true);
    host.setNodes([node('a')]);
    expect(host.doc.getMap('nodes').has('gone')).toBe(false);

    const copy = workflow([node('a'), node('gone')]);
    const guest = participant(copy, { role: () => 'localGuest', countOthers: () => 1, matched: () => roomContentId(copy) });
    guest.sync.start(false);
    connect(host.doc, guest.doc);
    guest.sync.markSynced();

    expect(guest.ids()).toEqual(['a']);
    expect(host.ids()).toEqual(['a']);
    expect(host.doc.getMap('nodes').has('gone')).toBe(false);
  });

  it('lets a first participant who cannot reach the room work on the tab, and fills the room with it when the room answers', () => {
    const host = participant(workflow([node('a')]));
    host.sync.start(false);
    vi.advanceTimersByTime(60_000);
    // However long it takes, nothing is written into a room that was not seen.
    expect(host.sync.bridge).toBeNull();
    expect(host.doc.getMap('nodes').size).toBe(0);

    host.setNodes([node('a'), node('offline-edit')]);
    const other = participant(workflow());
    other.sync.start(false);
    connect(host.doc, other.doc);
    host.sync.markSynced();
    other.sync.markSynced();
    expect([...host.doc.getMap('nodes').keys()].sort()).toEqual(['a', 'offline-edit']);
    expect(other.ids()).toEqual(['a', 'offline-edit']);
  });

  it('decides once: a later sync neither fills nor adopts again', () => {
    const host = participant(workflow([node('a')]));
    host.sync.start(true);
    const bridge = host.sync.bridge;
    host.setNodes([node('a'), node('b')]);
    // The connection dropped and came back.
    host.sync.markSynced();
    expect(host.sync.bridge).toBe(bridge);
    expect(host.ids()).toEqual(['a', 'b']);
  });

  it('writes nothing into a room before its content has arrived', () => {
    const doc = createWorkflowDoc(Y.Doc);
    expect(Y.encodeStateAsUpdate(doc).length).toBeLessThanOrEqual(2);
  });
});

describe('edits between two participants', () => {
  function pair(hostTab: Workflow) {
    const host = participant(hostTab);
    host.sync.start(true);
    const guest = participant(workflow());
    guest.sync.start(false);
    const cut = connect(host.doc, guest.doc);
    guest.sync.markSynced();
    return { host, guest, cut };
  }

  it('carries a node in its frame to a joiner and to a participant who sees it added', () => {
    const framed = node('child', { parentId: 'frame', ui: { pinned: true, muted: true } });
    const { host, guest } = pair(workflow([node('frame', { type: 'group' }), framed]));
    expect(guest.tab.nodes.find(n => n.id === 'child')).toMatchObject({ parentId: 'frame', ui: { pinned: true, muted: true } });

    host.setNodes([...host.tab.nodes, node('late', { parentId: 'frame' })]);
    expect(guest.tab.nodes.find(n => n.id === 'late')?.parentId).toBe('frame');
  });

  it('takes a node out of its frame for everyone when one participant ungroups it', () => {
    const { host, guest } = pair(workflow([node('frame', { type: 'group' }), node('child', { parentId: 'frame' })]));
    expect(guest.tab.nodes.find(n => n.id === 'child')?.parentId).toBe('frame');

    host.setNodes(host.tab.nodes.map(n => (n.id === 'child' ? node('child') : n)));
    const child = guest.tab.nodes.find(n => n.id === 'child')!;
    expect(child.parentId).toBeUndefined();
    expect('parentId' in child).toBe(false);

    // And into a frame, for a node the other participant already had.
    guest.setNodes(guest.tab.nodes.map(n => (n.id === 'child' ? node('child', { parentId: 'frame' }) : n)));
    expect(host.tab.nodes.find(n => n.id === 'child')?.parentId).toBe('frame');
  });

  it('keeps what only this participant knows about a node: its catalogue entry', () => {
    const { host, guest } = pair(workflow([node('a')]));
    const info = { display_name: 'String' } as WorkflowNode['node_info'];
    guest.state.tab = { ...guest.tab, nodes: guest.tab.nodes.map(n => ({ ...n, node_info: info })) };
    host.setNodes([node('a', { position: [40, 50] })]);
    expect(guest.tab.nodes[0]).toMatchObject({ position: [40, 50], node_info: info });
    expect(host.doc.getMap('nodes').get('a')).not.toHaveProperty('node_info');
  });

  it('hands a node back in the order of fields it was stored with', () => {
    const stored = { params: { k: 1 }, id: 'a', ui: { title: 'T' }, type: 'string_primitive', position: [1, 2] } as unknown as WorkflowNode;
    const { guest } = pair(workflow([stored]));
    expect(JSON.stringify(guest.tab.nodes[0])).toBe(JSON.stringify(stored));
  });

  it('hands a link back in the order of fields it was stored with', () => {
    const stored = { from: { node: 'a', output: 'out' }, id: 'e1', to: { node: 'b', input: 'in' } } as WorkflowEdge;
    const { guest } = pair(workflow([node('a'), node('b')], { edges: [stored] }));
    expect(JSON.stringify(guest.tab.edges[0])).toBe(JSON.stringify(stored));
  });

  it('stores a link without an id under its endpoints and does not choke on one without endpoints', () => {
    const { host, guest } = pair(workflow([node('a'), node('b')]));
    const link = { from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } } as WorkflowEdge;
    const broken = { id: undefined, from: undefined, to: undefined } as unknown as WorkflowEdge;
    expect(() => host.setEdges([link, broken])).not.toThrow();
    expect([...host.doc.getMap('edges').keys()]).toEqual(['a:out->b:in']);
    expect(guest.tab.edges).toEqual([{ ...link, id: 'a:out->b:in' }]);

    // Handing over the same list again changes nothing, and removing the link removes it.
    host.setEdges([link]);
    expect(guest.tab.edges).toHaveLength(1);
    host.setEdges([]);
    expect(guest.tab.edges).toEqual([]);
  });

  it('keeps both nodes when two participants add one at the same moment', () => {
    const { host, guest, cut } = pair(workflow([node('a')]));
    cut();
    host.setNodes([...host.tab.nodes, node('from-host')]);
    guest.setNodes([...guest.tab.nodes, node('from-guest')]);
    exchange(host.doc, guest.doc);
    expect(host.ids()).toEqual(['a', 'from-guest', 'from-host']);
    expect(guest.ids()).toEqual(['a', 'from-guest', 'from-host']);
  });

  it('does not delete a node another participant just added when a list built without it is handed over', () => {
    const { host, guest } = pair(workflow([node('a')]));
    const before = guest.tab.nodes;
    host.setNodes([...host.tab.nodes, node('new')]);
    // The canvas has not drawn the new node yet and reports a move of its own node.
    const drawn = guest.state.tab;
    guest.state.tab = { ...drawn, nodes: before };
    guest.sync.bridge!.onNodesChanged([node('a', { position: [9, 9] })]);
    guest.state.tab = drawn;

    expect(host.ids()).toEqual(['a', 'new']);
    expect(host.tab.nodes.find(n => n.id === 'a')?.position).toEqual([9, 9]);

    // Once it is on the canvas, deleting it deletes it for everyone.
    guest.setNodes(guest.tab.nodes.filter(n => n.id !== 'new'));
    expect(host.ids()).toEqual(['a']);
  });

  it('takes an edit as what it changed in the list drawn: a node added here a moment before stays, and goes once removed from the canvas', () => {
    const { host, guest } = pair(workflow([node('a')]));
    const bridge = guest.sync.bridge!;
    // Two edits before the canvas is drawn again, both made from the list it shows.
    bridge.onNodesChanged([node('a'), node('brief')]);
    bridge.onNodesChanged([node('a', { position: [5, 5] })]);
    expect(host.ids()).toEqual(['a', 'brief']);
    expect(host.tab.nodes.find(n => n.id === 'a')?.position).toEqual([5, 5]);

    // Drawn, and then removed.
    guest.state.tab = { ...guest.tab, nodes: [node('a', { position: [5, 5] }), node('brief')] };
    bridge.onNodesChanged([node('a', { position: [5, 5] })]);
    expect(host.ids()).toEqual(['a']);
  });
});

describe('a room an older editor kept its frames in as groups', () => {
  const group = (id: string, name: string, at: [number, number]) => ({
    id, name, position: at, width: 300, height: 200, color: '#f59e0b', collapsed: false,
  });

  /** The room as an older editor left it: two nodes, and a group around one of them. */
  function olderRoom(): Y.Doc {
    const room = new Y.Doc();
    room.transact(() => {
      room.getMap('meta').set('name', 'Shared');
      room.getMap('nodes').set('a', node('a', { position: [20, 60] }));
      room.getMap('nodes').set('far', node('far', { position: [900, 60] }));
      room.getMap('groups').set('g', group('g', 'QC', [0, 0]));
    });
    return room;
  }

  const frameIds = (nodes: WorkflowNode[]) => nodes.filter(n => n.type === 'group').map(n => n.id);

  it('opens with a frame in place of the group, once, for everyone who joins and on every reconnect', () => {
    const room = olderRoom();
    const first = participant(workflow());
    first.sync.start(false);
    const cutFirst = connect(room, first.doc);
    first.sync.markSynced();

    expect(frameIds(first.tab.nodes)).toEqual(['g']);
    expect(first.tab.nodes.find(n => n.id === 'g')?.ui).toMatchObject({ title: 'QC', color: '#f59e0b' });
    expect(first.tab.nodes.find(n => n.id === 'a')?.parentId).toBe('g');
    expect(first.tab.nodes.find(n => n.id === 'far')?.parentId).toBeUndefined();
    // The room holds the frame among its nodes and no group any more.
    expect(room.getMap('groups').size).toBe(0);
    expect([...room.getMap('nodes').keys()].sort()).toEqual(['a', 'far', 'g']);

    const second = participant(workflow(), { role: () => 'localGuest', countOthers: () => 1 });
    second.sync.start(false);
    connect(room, second.doc);
    second.sync.markSynced();
    expect(second.ids()).toEqual(['a', 'far', 'g']);
    expect(frameIds(second.tab.nodes)).toEqual(['g']);

    cutFirst();
    connect(room, first.doc);
    first.sync.markSynced();
    expect(first.ids()).toEqual(['a', 'far', 'g']);
    expect(room.getMap('nodes').size).toBe(3);
  });

  it('makes one frame when two editors take the groups at the same moment', () => {
    const room = olderRoom();
    const one = participant(workflow());
    const two = participant(workflow(), { countOthers: () => 1 });
    // Both read the room before either has heard of the other's write.
    for (const editor of [one, two]) {
      editor.sync.start(false);
      exchange(room, editor.doc);
      editor.sync.markSynced();
      expect(editor.doc.getMap('groups').size).toBe(0);
    }
    exchange(room, one.doc);
    exchange(room, two.doc);
    exchange(room, one.doc);
    for (const doc of [room, one.doc, two.doc]) {
      expect([...doc.getMap('nodes').keys()].sort()).toEqual(['a', 'far', 'g']);
      expect(doc.getMap('groups').size).toBe(0);
    }
    expect(frameIds(one.tab.nodes)).toEqual(['g']);
    expect(frameIds(two.tab.nodes)).toEqual(['g']);
  });

  it('turns a group an older editor writes into the room later into a frame for everyone', () => {
    const room = olderRoom();
    const editor = participant(workflow());
    editor.sync.start(false);
    connect(room, editor.doc);
    editor.sync.markSynced();

    room.transact(() => {
      room.getMap('nodes').set('late', node('late', { position: [920, 460] }));
      room.getMap('groups').set('h', group('h', 'Late', [900, 400]));
    });
    expect(frameIds(editor.tab.nodes).sort()).toEqual(['g', 'h']);
    expect(editor.tab.nodes.find(n => n.id === 'late')?.parentId).toBe('h');
    expect(room.getMap('groups').size).toBe(0);
    expect(frameIds([...room.getMap('nodes').values()] as WorkflowNode[]).sort()).toEqual(['g', 'h']);
  });

  it('shows a viewer the frames without writing into the room', () => {
    const room = olderRoom();
    const viewer = participant(workflow(), { role: () => 'cloudGuest', canWrite: () => false, countOthers: () => 1 });
    viewer.sync.start(false);
    connect(room, viewer.doc);
    viewer.sync.markSynced();
    expect(frameIds(viewer.tab.nodes)).toEqual(['g']);
    expect(viewer.tab.nodes.find(n => n.id === 'a')?.parentId).toBe('g');
    expect(room.getMap('groups').size).toBe(1);
    expect(room.getMap('nodes').has('g')).toBe(false);

    // A group the older editor adds later reaches the viewer's canvas too.
    room.getMap('groups').set('h', group('h', 'Late', [900, 400]));
    expect(frameIds(viewer.tab.nodes).sort()).toEqual(['g', 'h']);
  });

  it('has a viewer\'s frame follow its group when the older editor renames, recolours, moves or resizes it', () => {
    const room = olderRoom();
    const viewer = participant(workflow(), { role: () => 'cloudGuest', canWrite: () => false, countOthers: () => 1 });
    viewer.sync.start(false);
    connect(room, viewer.doc);
    viewer.sync.markSynced();
    const frame = () => viewer.tab.nodes.find(n => n.id === 'g');
    const parentOf = (id: string) => viewer.tab.nodes.find(n => n.id === id)?.parentId;
    expect(frame()?.ui).toMatchObject({ title: 'QC', color: '#f59e0b' });
    expect(parentOf('a')).toBe('g');

    // Renamed and recoloured where it lies.
    room.getMap('groups').set('g', { ...group('g', 'Trimming', [0, 0]), color: '#3b82f6' });
    expect(frameIds(viewer.tab.nodes)).toEqual(['g']);
    expect(frame()?.ui).toMatchObject({ title: 'Trimming', color: '#3b82f6' });
    expect(parentOf('a')).toBe('g');

    // Moved off the node it lay around, onto the other one, and made larger.
    const shown = viewer.tab.nodes;
    room.getMap('groups').set('g', { ...group('g', 'Trimming', [860, 0]), color: '#3b82f6', width: 640, height: 480 });
    expect(frame()?.position).toEqual([860, 0]);
    expect(frame()?.ui).toMatchObject({ title: 'Trimming', width: 640, height: 480 });
    expect(parentOf('a')).toBeUndefined();
    expect(parentOf('far')).toBe('g');
    expect(viewer.ids()).toEqual(['a', 'far', 'g']);

    // A change of the groups that leaves this one as it is draws nothing anew.
    const settled = viewer.tab.nodes;
    expect(settled).not.toBe(shown);
    room.getMap('groups').set('g', { ...group('g', 'Trimming', [860, 0]), color: '#3b82f6', width: 640, height: 480 });
    expect(viewer.tab.nodes).toBe(settled);

    // The viewer still writes nothing: the room holds the group, and no frame among its nodes.
    expect(room.getMap('groups').size).toBe(1);
    expect(room.getMap('nodes').has('g')).toBe(false);
    expect(viewer.doc.getMap('nodes').has('g')).toBe(false);
  });
});

describe('the name of a shared workflow', () => {
  it('reaches the other participants when one renames it', () => {
    const host = participant(workflow([node('a')], { name: 'First' }));
    host.sync.start(true);
    const guest = participant(workflow());
    guest.sync.start(false);
    connect(host.doc, guest.doc);
    guest.sync.markSynced();
    expect(guest.tab.name).toBe('First');

    host.state.tab = { ...host.tab, name: 'Renamed' };
    host.sync.bridge!.onNameChanged('Renamed');
    expect(guest.tab.name).toBe('Renamed');
    expect(docToWorkflow(guest.doc).name).toBe('Renamed');
  });

  it('is not undone by a room that still holds the old name, where the tab was loaded from the saved workflow', () => {
    // The room kept the name it was filled with; the workflow was renamed and saved while nobody was in it.
    const room = workflowToDoc(workflow([node('a')], { name: 'Old name' }), createWorkflowDoc(Y.Doc));
    const renamed = workflow([node('a')], { name: 'New name' });
    const tab = participant(renamed, {
      role: () => 'cloudMember',
      savedBase: () => ({ content: renamed, revision: '2026-11-24T09:00:00.000Z', dirty: false }),
    });
    tab.sync.start(false);
    connect(room, tab.doc);
    tab.sync.markSynced();

    expect(tab.tab.name).toBe('New name');
    expect(room.getMap('meta').get('name')).toBe('New name');
  });
});

describe('framing a shared workflow when it arrives', () => {
  it('frames once for the workflow that was in the room on arrival', () => {
    const host = participant(workflow([node('a'), node('b')]));
    host.sync.start(true);
    const guest = participant(workflow());
    guest.sync.start(false);
    connect(host.doc, guest.doc);
    guest.sync.markSynced();
    expect(guest.state.fills).toBe(1);

    host.setNodes([...host.tab.nodes, node('c')]);
    expect(guest.state.fills).toBe(1);
  });

  it('leaves the camera alone when a participant adds the first node to a room that was empty on arrival', () => {
    const host = participant(workflow());
    host.sync.start(true);
    const guest = participant(workflow());
    guest.sync.start(false);
    connect(host.doc, guest.doc);
    guest.sync.markSynced();

    host.setNodes([node('first')]);
    expect(guest.ids()).toEqual(['first']);
    expect(guest.state.fills).toBe(0);
    // Nor for a tab that had nodes of its own, or a room with only a comment.
    expect(host.state.fills).toBe(0);
  });

  it('frames when the room answers late with a workflow for a tab that waited empty', () => {
    const host = participant(workflow([node('a')]));
    host.sync.start(true);
    const guest = participant(workflow());
    guest.sync.start(false);
    vi.advanceTimersByTime(60_000);
    connect(host.doc, guest.doc);
    // The tab waits for the room's first sync.
    expect(guest.ids()).toEqual([]);
    guest.sync.markSynced();
    expect(guest.ids()).toEqual(['a']);
    expect(guest.state.fills).toBe(1);
    host.setNodes([...host.tab.nodes, node('b')]);
    expect(guest.state.fills).toBe(1);
  });
});

describe('leaving a room', () => {
  it('stops following it and stops writing to it', () => {
    const host = participant(workflow([node('a')]));
    host.sync.start(true);
    const guest = participant(workflow());
    guest.sync.start(false);
    connect(host.doc, guest.doc);
    guest.sync.markSynced();

    guest.sync.stop();
    host.setNodes([node('a'), node('b')]);
    expect(guest.ids()).toEqual(['a']);
    guest.setNodes([]);
    expect(host.ids()).toEqual(['a', 'b']);
    // A room that was stopped before it answered never binds.
    const late = participant(workflow([node('x')]));
    late.sync.start(false);
    late.sync.stop();
    late.sync.markSynced();
    expect(late.sync.bridge).toBeNull();
    expect(late.doc.getMap('nodes').size).toBe(0);
  });
});
