// A subgraph node is ONE entry of a shared room, its whole inner workflow with
// it, so two people editing the inside of the same subgraph at the same moment
// overwrite each other entry against entry and the later write stands for
// everybody. That is unchanged here; what is new is that the person whose
// change was replaced is told, and that nobody else is.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { RoomSync, type RoomHost } from '../collab/roomSync';
import { createWorkflowDoc, docToWorkflow, workflowToDoc } from '../collab/yjsDoc';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { joinInput } from '../utils/inputLinks';
import { deriveView, writeViewBack } from '../utils/subgraphView';
import { roomHost, workflow } from './helpers/roomHost';

const ROOM = 'wf-shared';

const node = (id: string, params: Record<string, unknown> = {}): WorkflowNode => ({
  id, type: 'string_primitive', position: [0, 0], params,
});
const INNER_NODES = ['a', 'b', 'd', 'm', 'report'].map(id => node(id));
const link = (from: string, id = from): WorkflowEdge => ({
  id, from: { node: from, output: 'file' }, to: { node: 'report', input: 'tables' },
});

/** The subgraph node of the room, with these links inside it. */
function host(innerEdges: WorkflowEdge[]): WorkflowNode {
  const sub = node('sub', {
    workflow: { nodes: INNER_NODES, edges: innerEdges }, input_ports: [], output_ports: [],
  });
  sub.type = 'subgraph';
  sub.ui = { title: 'Trim and align' };
  return sub;
}

const sheet = (nodes: WorkflowNode[]): Workflow => workflow(ROOM, 'Report', nodes, { edges: [] });

/** A person in the room: the tab the editor keeps, the edits they make, and what they were told. */
function person(clientId: number, tab: Workflow, known: Partial<RoomHost> = {}) {
  const doc = createWorkflowDoc(Y.Doc);
  doc.clientID = clientId;
  const state = { tab: normalizeWorkflow(tab) as Workflow, told: [] as string[] };
  const sync = new RoomSync(doc, ROOM, roomHost({ current: tab }, {
    getWorkflow: () => state.tab,
    applyRemote: change => { state.tab = normalizeWorkflow({ ...state.tab, ...change(state.tab) }); },
    countOthers: () => 1,
    onSubgraphReplaced: nodeId => { state.told.push(nodeId); },
    ...known,
  }));
  return {
    doc, sync, state,
    get told() { return state.told; },
    /** Draws a link inside the subgraph and hands the nodes up, as the canvas does. */
    drawInside(from: string) {
      const view = deriveView(state.tab.nodes, [], ['sub'])!;
      const drawn = { ...link(from), id: `sub.${from}` };
      const inView = {
        ...drawn,
        from: { ...drawn.from, node: `sub.${drawn.from.node}` },
        to: { ...drawn.to, node: 'sub.report' },
      };
      const { nodes } = writeViewBack(state.tab.nodes, [], ['sub'], view.nodes, joinInput(view.edges, inView));
      sync.bridge!.onNodesChanged(nodes);
      state.tab = normalizeWorkflow({ ...state.tab, nodes });
    },
    /** Moves or renames the subgraph node itself, which touches nothing inside it. */
    editOutside(change: Partial<WorkflowNode>) {
      const nodes = state.tab.nodes.map(item => (item.id === 'sub' ? { ...item, ...change } : item));
      sync.bridge!.onNodesChanged(nodes);
      state.tab = normalizeWorkflow({ ...state.tab, nodes });
    },
    /** Changes a value of one step inside the subgraph and hands the nodes up. */
    editInside(stepId: string, params: Record<string, unknown>) {
      const nodes = state.tab.nodes.map(item => {
        if (item.id !== 'sub') return item;
        const inner = item.params.workflow as Workflow;
        return {
          ...item,
          params: {
            ...item.params,
            workflow: {
              ...inner,
              nodes: inner.nodes.map(step => (
                step.id === stepId ? { ...step, params: { ...step.params, ...params } } : step
              )),
            },
          },
        };
      });
      sync.bridge!.onNodesChanged(nodes);
      state.tab = normalizeWorkflow({ ...state.tab, nodes });
    },
    /** Removes a link from inside the subgraph and hands the nodes up. */
    eraseInside(linkId: string) {
      const nodes = state.tab.nodes.map(item => {
        if (item.id !== 'sub') return item;
        const inner = item.params.workflow as Workflow;
        return {
          ...item,
          params: {
            ...item.params,
            workflow: { ...inner, edges: inner.edges.filter(edge => edge.id !== linkId) },
          },
        };
      });
      sync.bridge!.onNodesChanged(nodes);
      state.tab = normalizeWorkflow({ ...state.tab, nodes });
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

/** Only what `from` has and `to` lacks, as one update: a change on its way. */
function send(from: Y.Doc, to: Y.Doc): void {
  Y.applyUpdate(to, Y.encodeStateAsUpdate(from, Y.encodeStateVector(to)), 'remote');
}

/** The room as somebody finds it who joins now. */
function late(doc: Y.Doc): Workflow {
  const joined = new Y.Doc();
  Y.applyUpdate(joined, Y.encodeStateAsUpdate(doc));
  return docToWorkflow(joined);
}

/** The links inside the subgraph of a tab, by id. */
const inside = (tab: Workflow): string => {
  const sub = tab.nodes.find(item => item.id === 'sub')!;
  return (sub.params.workflow as Workflow).edges.map(edge => edge.id).join(' ');
};

/** One step inside the subgraph of a tab. */
const step = (tab: Workflow, id: string): WorkflowNode => {
  const sub = tab.nodes.find(item => item.id === 'sub')!;
  return (sub.params.workflow as Workflow).nodes.find(item => item.id === id)!;
};

/** Two people in one room that holds this subgraph, each with the same workflow in their tab. */
function together(first: number, second: number, room: Y.Doc): [Person, Person] {
  return [first, second].map(clientId => {
    const one = person(clientId, late(room));
    Y.applyUpdate(one.doc, Y.encodeStateAsUpdate(room), 'remote');
    one.sync.start(true);
    expect(one.sync.bound).toBe(true);
    return one;
  }) as [Person, Person];
}

function room(innerEdges: WorkflowEdge[], clientId = 7): Y.Doc {
  const doc = new Y.Doc();
  doc.clientID = clientId;
  workflowToDoc(normalizeWorkflow(sheet([host(innerEdges)])), doc);
  return doc;
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe.each([[1, 2], [2, 1], [8, 9]])('two people with the documents %i and %i', (first, second) => {
  it('who change the inside of one subgraph at once: the one whose change went is told, nobody else', () => {
    const [one, two] = together(first, second, room([link('m')]));
    one.drawInside('d');
    two.drawInside('b');

    exchange(one.doc, two.doc);

    // Which of the two writes Yjs keeps is its own choice; both tabs and a late
    // joiner show the same, exactly as before this change.
    expect(inside(two.state.tab)).toBe(inside(one.state.tab));
    expect(inside(late(one.doc))).toBe(inside(one.state.tab));
    const kept = inside(one.state.tab);
    expect(['m d', 'm b']).toContain(kept);
    const [winner, loser] = kept === 'm d' ? [one, two] : [two, one];
    expect(loser.told).toEqual(['sub']);
    expect(winner.told).toEqual([]);

    // Somebody who joins now has nothing to lose and is told nothing.
    const joiner = person(99, late(one.doc));
    Y.applyUpdate(joiner.doc, Y.encodeStateAsUpdate(one.doc), 'remote');
    joiner.sync.start(true);
    expect(joiner.told).toEqual([]);
  });
});

describe('a change that loses nobody anything', () => {
  it('says nothing when a colleague builds on what this tab put inside the subgraph', () => {
    const [one, two] = together(1, 2, room([link('m')]));

    one.drawInside('d');
    send(one.doc, two.doc);
    expect(inside(two.state.tab)).toBe('m d');
    expect(two.told).toEqual([]);

    two.drawInside('b');
    send(two.doc, one.doc);

    expect(inside(one.state.tab)).toBe('m d b');
    expect(one.told).toEqual([]);
    expect(two.told).toEqual([]);
  });

  it('says nothing to a tab that only moved the subgraph when a colleague edits a step inside it', () => {
    const [one, two] = together(1, 2, room([link('m')]));
    // An edit anywhere on the sheet hands every subgraph node up again; this
    // one leaves the inside exactly as the room holds it.
    one.editOutside({ position: [120, 40] });
    send(one.doc, two.doc);

    two.editInside('d', { text: 'ACGT' });
    send(two.doc, one.doc);

    expect(one.told).toEqual([]);
    expect(two.told).toEqual([]);
    expect(step(one.state.tab, 'd').params.text).toBe('ACGT');
  });

  it('says nothing to a tab that only moved the subgraph when a colleague deletes a link inside it', () => {
    const [one, two] = together(1, 2, room([link('m'), link('b')]));
    one.editOutside({ ui: { title: 'Trimming' } });
    send(one.doc, two.doc);

    two.eraseInside('b');
    send(two.doc, one.doc);

    expect(inside(one.state.tab)).toBe('m');
    expect(one.told).toEqual([]);
    expect(two.told).toEqual([]);
  });

  it('says nothing when the remote change does not touch the inside', () => {
    const [one, two] = together(1, 2, room([link('m')]));
    one.drawInside('d');
    send(one.doc, two.doc);

    two.editOutside({ position: [120, 40], ui: { title: 'Trimming' } });
    send(two.doc, one.doc);

    expect(inside(one.state.tab)).toBe('m d');
    expect(one.state.tab.nodes.find(item => item.id === 'sub')!.ui?.title).toBe('Trimming');
    expect(one.told).toEqual([]);
  });
});
