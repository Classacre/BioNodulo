// The links into one input that gathers values, in a shared session: every
// link stays, and everybody sees one order. Two people, each with a tab, a
// document and the binding between them, as the editor holds them: what a tab
// gets passes normalizeWorkflow, and an edit is handed to the room as the
// canvas hands it up. Somebody who joins late reads a document of their own.
// Yjs orders what two people wrote by the numbers of their documents, so every
// case runs with either of them first.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { mergeRoomContent } from '../collab/firstSync';
import { RoomSync, type RoomHost } from '../collab/roomSync';
import { createWorkflowDoc, docContentId, docToWorkflow, roomContentId, workflowToDoc } from '../collab/yjsDoc';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { joinInput } from '../utils/inputLinks';
import { deriveView, writeViewBack } from '../utils/subgraphView';
import { roomHost, workflow } from './helpers/roomHost';

const ROOM = 'wf-shared';
const SOURCES = ['a', 'b', 'c', 'd', 'e', 'k', 'g', 'm'];

const node = (id: string, params: Record<string, unknown> = {}): WorkflowNode => ({ id, type: 'string_primitive', position: [0, 0], params });
const NODES = [...SOURCES, 'report'].map(id => node(id));
const link = (from: string, order?: number, id = from): WorkflowEdge => ({
  id, from: { node: from, output: 'file' }, to: { node: 'report', input: 'tables' }, ...(order === undefined ? {} : { order }),
});
const report = (edges: WorkflowEdge[], nodes = NODES): Workflow => workflow(ROOM, 'Report', nodes, { edges });
const orderOf = (edges: readonly WorkflowEdge[]) => edges.map(edge => edge.id).join(' ');

/** A person in the room: the tab as the editor keeps it, and the edits they make. */
function person(clientId: number, tab: Workflow, known: Partial<RoomHost> = {}) {
  const doc = createWorkflowDoc(Y.Doc);
  doc.clientID = clientId;
  const state = { tab: normalizeWorkflow(tab) as Workflow, asked: 0 };
  const sync = new RoomSync(doc, ROOM, roomHost({ current: tab }, {
    getWorkflow: () => state.tab,
    applyRemote: change => { state.tab = normalizeWorkflow({ ...state.tab, ...change(state.tab) }); },
    ask: async () => { state.asked += 1; return null; },
    ...known,
  }));
  const edit = (edges: WorkflowEdge[]) => {
    sync.bridge!.onEdgesChanged(edges);
    state.tab = normalizeWorkflow({ ...state.tab, edges });
  };
  return {
    doc, sync, state, edit,
    get order() { return orderOf(state.tab.edges); },
    draw: (from: string) => edit(joinInput(state.tab.edges, link(from))),
    remove: (id: string) => edit(state.tab.edges.filter(edge => edge.id !== id)),
    /** The links in this order, as the Inspector asks for it: all of them get new places. */
    arrange: (ids: string) => {
      const above = Math.max(-1, ...state.tab.edges.map(edge => edge.order ?? -1)) + 1;
      edit(ids.split(' ').map((id, index) => ({ ...state.tab.edges.find(edge => edge.id === id)!, order: above + index })));
    },
  };
}
type Person = ReturnType<typeof person>;

/** Everything each has reaches the other, as a server relays it. */
function exchange(a: Y.Doc, b: Y.Doc): void {
  const toB = Y.encodeStateAsUpdate(a, Y.encodeStateVector(b));
  const toA = Y.encodeStateAsUpdate(b, Y.encodeStateVector(a));
  Y.applyUpdate(b, toB, 'remote');
  Y.applyUpdate(a, toA, 'remote');
}

/** The room as somebody finds it who joins now. */
function late(doc: Y.Doc): Workflow {
  const joined = new Y.Doc();
  Y.applyUpdate(joined, Y.encodeStateAsUpdate(doc));
  return docToWorkflow(joined);
}

/** Both tabs and somebody who joins late show `order`, and nobody would be asked about two versions. */
function expectOneOrder(a: Person, b: Person, order?: string): void {
  exchange(a.doc, b.doc);
  expect(b.order).toBe(a.order);
  expect(orderOf(late(a.doc).edges)).toBe(a.order);
  expect(orderOf(late(b.doc).edges)).toBe(a.order);
  if (order !== undefined) expect(a.order).toBe(order);
  expect(docContentId(a.doc, a.state.tab)).toBe(roomContentId(a.state.tab));
  expect(docContentId(b.doc, b.state.tab)).toBe(roomContentId(b.state.tab));
}

/** A room filled by an editor that gives links no place: its entries hold id, from and to. */
function olderRoom(edges: WorkflowEdge[], clientId = 7): Y.Doc {
  const doc = new Y.Doc();
  doc.clientID = clientId;
  workflowToDoc(report([]), doc);
  doc.transact(() => {
    for (const { id, from, to } of edges) doc.getMap('edges').set(id, { id, from, to });
  });
  return doc;
}

/** Two people in one room that holds these links, each with the same workflow in their tab. */
function together(first: number, second: number, room: Y.Doc): [Person, Person] {
  const people = [first, second].map(clientId => {
    const one = person(clientId, late(room), { countOthers: () => 1 });
    Y.applyUpdate(one.doc, Y.encodeStateAsUpdate(room), 'remote');
    one.sync.start(true);
    expect(one.sync.bound).toBe(true);
    return one;
  });
  return people as [Person, Person];
}

/** A room as this editor fills it. */
function roomWith(edges: WorkflowEdge[], clientId = 7): Y.Doc {
  const doc = new Y.Doc();
  doc.clientID = clientId;
  workflowToDoc(normalizeWorkflow(report(edges)), doc);
  return doc;
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe.each([[1, 2], [2, 1], [8, 9], [9, 8]])('two people with the documents %i and %i', (first, second) => {
  it('draw the first link at once, and more: all stay, in one order', () => {
    const [a, b] = together(first, second, roomWith([]));
    a.draw('d');
    b.draw('b');
    expectOneOrder(a, b, 'b d');
    a.draw('a');
    b.draw('e');
    expectOneOrder(a, b, 'b d a e');
    b.draw('c');
    expectOneOrder(a, b, 'b d a e c');
  });

  it('draw a second link each behind the one that was there', () => {
    const [a, b] = together(first, second, roomWith([link('m')]));
    a.draw('d');
    b.draw('b');
    expectOneOrder(a, b, 'm b d');
  });

  it('one moves a link while the other draws one', () => {
    const [a, b] = together(first, second, roomWith([link('a'), link('b'), link('c')]));
    a.arrange('c a b');
    b.draw('d');
    exchange(a.doc, b.doc);
    expect(a.order.split(' ').sort()).toEqual(['a', 'b', 'c', 'd']);
    expectOneOrder(a, b);
    // The three stand as the one who moved them left them.
    expect(a.order.replace(/ ?d ?/, ' ').trim()).toBe('c a b');
  });

  it('one deletes a link while the other draws one: it does not come back', () => {
    const [a, b] = together(first, second, roomWith([link('a'), link('b'), link('c')]));
    a.remove('b');
    b.draw('d');
    expectOneOrder(a, b, 'a c d');
    a.remove('a');
    a.remove('c');
    expectOneOrder(a, b, 'd');
  });

  it('a link an undo puts back without a place gets one that everybody knows', () => {
    const [a, b] = together(first, second, roomWith([link('b')]));
    a.remove('b');
    exchange(a.doc, b.doc);
    b.draw('m');
    exchange(a.doc, b.doc);
    a.edit([...a.state.tab.edges, link('b')]);
    expectOneOrder(a, b, 'm b');
  });

  describe('in a room from before links had places', () => {
    it('with one link: the old link stays first for everyone', () => {
      const [a, b] = together(first, second, olderRoom([link('m')]));
      a.draw('d');
      expectOneOrder(a, b, 'm d');
      const [c, d] = together(first, second, olderRoom([link('m')]));
      c.draw('d');
      d.draw('b');
      expectOneOrder(c, d, 'm b d');
    });

    it('with three: one order after a fourth link, a swap of the last two and of the first two', () => {
      const [a, b] = together(first, second, olderRoom([link('k'), link('g'), link('m')]));
      expectOneOrder(a, b, 'k g m');
      a.draw('a');
      // Only the new link was written: the old ones have no place in the room.
      const stored = a.doc.getMap('edges');
      expect(['k', 'g', 'm', 'a'].map(id => (stored.get(id) as WorkflowEdge).order)).toEqual([undefined, undefined, undefined, 3]);
      expectOneOrder(a, b, 'k g m a');
      b.remove('k');
      expectOneOrder(a, b, 'g m a');
      a.arrange('g a m');
      expectOneOrder(a, b, 'g a m');
      b.arrange('a g m');
      expectOneOrder(a, b, 'a g m');
    });

    it('a tab with the same workflow counts as equal: it is bound without a question or a write', () => {
      const room = olderRoom([link('k'), link('g'), link('m')]);
      const tab = report([link('k'), link('g'), link('m')]);
      expect(docContentId(room, tab)).toBe(roomContentId(tab));
      expect(docContentId(room, tab)).toBe(roomContentId(normalizeWorkflow(tab)));

      const joiner = person(first, tab, { countOthers: () => 1, matched: () => undefined });
      Y.applyUpdate(joiner.doc, Y.encodeStateAsUpdate(room), 'remote');
      const before = Y.encodeStateVector(joiner.doc);
      joiner.sync.start(true);
      expect(joiner.sync.bound).toBe(true);
      expect(joiner.state.asked).toBe(0);
      expect(Y.encodeStateVector(joiner.doc)).toEqual(before);
    });
  });

  it('an older editor writes links back without their place: nothing goes, the tabs keep their order, and a move settles it for a late joiner', () => {
    const [a, b] = together(first, second, roomWith([link('k'), link('g'), link('m')]));
    a.arrange('m k g');
    exchange(a.doc, b.doc);

    const older = new Y.Doc();
    older.clientID = 5;
    Y.applyUpdate(older, Y.encodeStateAsUpdate(a.doc), 'remote');
    older.transact(() => {
      for (const id of ['k', 'g', 'm']) {
        const { from, to } = older.getMap('edges').get(id) as WorkflowEdge;
        older.getMap('edges').set(id, { id, from, to });
      }
    });
    exchange(older, a.doc);
    exchange(older, b.doc);
    expect(a.order).toBe('m k g');
    expect(b.order).toBe('m k g');
    expect(late(a.doc).edges).toHaveLength(3);

    a.arrange('g m k');
    expectOneOrder(a, b, 'g m k');
  });
});

describe('two versions of the same links', () => {
  it('differ by the order they stand in, not by the numbers that keep it', () => {
    const one = roomContentId(report([link('a', 0), link('b', 1)]));
    expect(roomContentId(report([link('a', 4), link('b', 9)]))).toBe(one);
    expect(roomContentId(report([link('a'), link('b')]))).toBe(one);
    expect(roomContentId(report([link('a', 1), link('b', 0)]))).not.toBe(one);
    // A link alone in its input has nothing to be compared with.
    expect(roomContentId(report([link('a', 3)]))).toBe(roomContentId(report([link('a')])));
  });

  it('merge to the order the other side made, and to a link added on each side', () => {
    const base = report([link('a'), link('b'), link('c')]);
    const mine = normalizeWorkflow({ ...base, edges: joinInput(normalizeWorkflow(base).edges, link('d')) });
    const theirs = normalizeWorkflow(report([link('c', 3), link('a', 4), link('b', 5)]));
    const { merged, overlaps } = mergeRoomContent(base, mine, theirs);
    expect(overlaps).toBe(0);
    const tab = normalizeWorkflow({ ...mine, ...merged });
    expect(tab.edges.map(edge => edge.id).filter(id => id !== 'd')).toEqual(['c', 'a', 'b']);
    expect(tab.edges).toHaveLength(4);
  });
});

describe('two people who add a link inside the same subgraph at once', () => {
  // A subgraph is one entry of the room, its whole inner workflow with it, so
  // the later write stands. That is how rooms have always held subgraphs.
  it('keep one of the two, the same for everybody', () => {
    const host = node('sub', { workflow: { nodes: NODES, edges: [link('m')] }, input_ports: [], output_ports: [] });
    host.type = 'subgraph';
    const room = new Y.Doc();
    room.clientID = 7;
    workflowToDoc(normalizeWorkflow(report([], [host])), room);
    const people = together(1, 2, room);
    people.forEach((one, index) => {
      const view = deriveView(one.state.tab.nodes, [], ['sub'])!;
      const drawn = { ...link(index ? 'b' : 'd'), id: `sub.${index ? 'b' : 'd'}` };
      const inView = { ...drawn, from: { ...drawn.from, node: `sub.${drawn.from.node}` }, to: { ...drawn.to, node: 'sub.report' } };
      const { nodes } = writeViewBack(one.state.tab.nodes, [], ['sub'], view.nodes, joinInput(view.edges, inView));
      one.sync.bridge!.onNodesChanged(nodes);
      one.state.tab = normalizeWorkflow({ ...one.state.tab, nodes });
    });
    exchange(people[0].doc, people[1].doc);
    const inside = (tab: Workflow) => orderOf((tab.nodes[0].params.workflow as Workflow).edges);
    expect(inside(people[0].state.tab)).toBe(inside(people[1].state.tab));
    expect(inside(late(people[0].doc))).toBe(inside(people[0].state.tab));
    expect(['m d', 'm b']).toContain(inside(people[0].state.tab));
  });
});
