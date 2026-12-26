// Convert to subgraph, Unpack subgraph and Duplicate as the canvas makes them,
// on a real tab with its real undo history and random workflows: the engine
// gets the same, one Undo gives the exact workflow back, and Redo the edited one.
import { act, renderHook } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { useMemo, useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useCanvasEditing } from '../app/useCanvasEditing';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import '../components/canvas/hooks/regroup';
import { useSelectionEdits, type DeleteRequest } from '../components/canvas/hooks/useSelectionEdits';
import { useSubgraphView } from '../components/canvas/hooks/useSubgraphView';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { resetSubgraphNavAtom, subgraphNavAtom } from '../state/subgraphNav';
import type { Workflow, WorkflowNode } from '../types';
import { idsInUse } from '../utils/stepIds';
import { getSubgraphPorts, viewPrefix } from '../utils/subgraphView';
import { RANDOM_CATALOGUE, dice, engineView, everyLevel, everyStep, randomWorkflow, type Flow } from './helpers/randomWorkflow';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const store = getDefaultStore();
const nothing = () => {};

function useBench() {
  const editor = useWorkflow();
  const owner = useMemo(() => ({}), []);
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const { canvasProps, history } = useCanvasEditing({
    owner, workflow: editor.activeWorkflow, objectInfo: RANDOM_CATALOGUE, canvasRef,
    edit: partial => editor.editWorkflow(editor.activeIndex, partial),
  });
  const view = useSubgraphView({ ...canvasProps, objectInfo: RANDOM_CATALOGUE });
  const deleteRequestRef = useRef<DeleteRequest | null>(null);
  const edits = useSelectionEdits({
    view, objectInfo: RANDOM_CATALOGUE, setRfNodes: nothing, onPushHistory: canvasProps.onPushHistory,
    onBeginHistory: canvasProps.onBeginHistory, onEndHistory: canvasProps.onEndHistory,
    pastePoint: () => ({ point: { x: 0, y: 0 }, centred: false }), deleteRequestRef, revealBox: nothing,
  });
  return { editor, history, view, edits };
}

function openBench() {
  const { result } = renderHook(() => useBench(), { wrapper: ReactFlowProvider });
  const tab = () => result.current.editor.activeWorkflow;
  return {
    get now() { return result.current; },
    tab,
    open: (id: string, flow: Partial<Workflow>) => act(() => {
      result.current.editor.addWorkflow({ id, version: '2.0', app: 'bionodulo', name: id, description: '', nodes: [], edges: [], outputs: {}, ...flow });
    }),
    enter: (path: string[]) => act(() => store.set(subgraphNavAtom, { owner: tab().id, stack: path.map(nodeId => ({ nodeId, title: nodeId })) })),
    /** Convert and Unpack load on first use. */
    act: (action: () => void) => act(async () => {
      action();
      await import('../components/canvas/hooks/regroup');
    }),
    undo: () => act(() => { result.current.history.undo(); }),
    redo: () => act(() => { result.current.history.redo(); }),
  };
}

const content = ({ nodes, edges }: Flow) => JSON.stringify([nodes, edges]);

beforeEach(async () => {
  localStorage.clear();
  await setLanguage('en');
  store.set(resetSubgraphNavAtom);
});
afterEach(() => act(() => dismissAllNotifications()));

describe('on the canvas', () => {
  it('each action is one step that Undo and Redo take back and make again exactly', async () => {
    const bench = openBench();
    const did = { group: 0, unpack: 0, duplicate: 0 };
    for (let seed = 1; seed <= 300; seed += 1) {
      const roll = dice(seed);
      const flow = randomWorkflow(roll);
      bench.open(`wf-${seed}`, flow);
      const before = content(bench.tab());
      const steps = engineView(bench.tab());
      const level = roll.pick(everyLevel(bench.tab()).filter(candidate => candidate.nodes.length > 1));
      bench.enter(level.path);
      const prefix = viewPrefix(level.path);
      const hosts = level.nodes.filter(node => node.type === 'subgraph');
      const kind = hosts.length && roll.chance(0.5) ? 'unpack' : roll.chance(0.6) ? 'group' : 'duplicate';
      const picked = level.nodes.slice(0, 2 + roll.below(3)).map(node => `${prefix}${node.id}`);
      await bench.act(() => {
        if (kind === 'unpack') bench.now.view.unpackSubgraphNode(`${prefix}${roll.pick(hosts).id}`);
        else if (kind === 'group') bench.now.view.convertSelection(picked);
        else bench.now.edits.duplicate(picked);
      });
      did[kind] += 1;
      const after = content(bench.tab());
      expect(after, `seed ${seed}: ${kind} did nothing`).not.toBe(before);
      expect(idsInUse(bench.tab().nodes).size, `seed ${seed}: ${kind}`).toBe(everyStep(bench.tab().nodes).length);
      if (kind === 'unpack') expect([...engineView(bench.tab()).keys()].sort()).toEqual([...steps.keys()].sort());
      bench.undo();
      expect(content(bench.tab()), `seed ${seed}: Undo of ${kind}`).toBe(before);
      expect(bench.now.history.canUndo(), `seed ${seed}: ${kind} is one step`).toBe(false);
      bench.redo();
      expect(content(bench.tab()), `seed ${seed}: Redo of ${kind}`).toBe(after);
    }
    for (const count of Object.values(did)) expect(count).toBeGreaterThan(50);
  }, 60_000); // Three hundred workflows opened as tabs.

  const node = (id: string, type = 'tool', params: Record<string, unknown> = {}): WorkflowNode => ({ id, type, position: [0, 0], params });
  const link = (from: string, to: string, input = 'reads', output = 'out') => ({ id: `${from}-${to}`, from: { node: from, output }, to: { node: to, input } });
  const chain = { nodes: ['src', 'a', 'b', 'c', 'end'].map(id => node(id)), edges: [link('src', 'a'), link('a', 'b'), link('b', 'c'), link('c', 'end')] };
  const outer = (flow: Flow, id: string) => flow.edges.filter(edge => edge.from.node === id || edge.to.node === id)
    .map(edge => (edge.to.node === id ? `${edge.from.node}->${edge.to.input}` : `${edge.from.output}->${edge.to.node}`));

  it('grouping steps inside a subgraph, and unpacking that group there, keeps the subgraph wired to the rest', async () => {
    const bench = openBench();
    bench.open('wf', chain);
    await bench.act(() => bench.now.view.convertSelection(['a', 'b', 'c']));
    const host = bench.tab().nodes.find(found => found.type === 'subgraph')!;
    const wired = outer(bench.tab(), host.id);
    expect(wired).toEqual(['src->in__a__reads', 'out__c__out->end']);
    const steps = engineView(bench.tab());

    bench.enter([host.id]);
    await bench.act(() => bench.now.view.convertSelection([`${host.id}.a`, `${host.id}.b`]));
    const now = bench.tab().nodes.find(found => found.id === host.id)!;
    const inner = (now.params.workflow as Flow).nodes.find(found => found.type === 'subgraph')!;
    expect(outer(bench.tab(), host.id)).toEqual(wired);
    expect(getSubgraphPorts(now, 'input_ports')).toMatchObject([{ name: 'in__a__reads', innerNodeId: inner.id, innerSlot: 'in__a__reads' }]);
    expect(engineView(bench.tab())).toEqual(steps);
    expect(bench.now.view.path).toEqual([host.id]);

    await bench.act(() => bench.now.view.unpackSubgraphNode(`${host.id}.${inner.id}`));
    const back = bench.tab().nodes.find(found => found.id === host.id)!;
    expect(outer(bench.tab(), host.id)).toEqual(wired);
    expect(getSubgraphPorts(back, 'input_ports')).toMatchObject([{ innerNodeId: 'a', innerSlot: 'reads' }]);
    expect(getNotificationsSnapshot().map(item => item.tone)).toEqual(['success', 'success', 'success']);
  });

  it('a link that cannot be kept is told: one from the folder of the subgraph', async () => {
    const bench = openBench();
    bench.open('wf', chain);
    await bench.act(() => bench.now.view.convertSelection(['a', 'b']));
    const host = bench.tab().nodes.find(found => found.type === 'subgraph')!;
    act(() => bench.now.view.emitEdges([...bench.now.view.edges, link(host.id, 'end', 'extra', 'subgraph_dir')]));
    act(() => dismissAllNotifications());
    await bench.act(() => bench.now.view.unpackSubgraphNode(host.id));
    expect(getNotificationsSnapshot().map(item => [item.tone, item.title, item.message])).toEqual([[
      'warning', 'Subgraph unpacked',
      '1 link of the subgraph could not be kept: no step inside stood behind it. It came from the folder of the subgraph, or its port led nowhere.',
    ]]);
  });

  it('a copied subgraph and its original can both be unpacked: every step is there, with its own settings', async () => {
    const bench = openBench();
    bench.open('wf', { nodes: [node('src', 'source'), node('a', 'tool', { q: 20 }), node('b')], edges: [link('src', 'a'), link('a', 'b')] });
    await bench.act(() => bench.now.view.convertSelection(['a', 'b']));
    const original = bench.tab().nodes.find(found => found.type === 'subgraph')!.id;
    act(() => bench.now.edits.duplicate([original]));
    const copy = bench.tab().nodes.find(found => found.type === 'subgraph' && found.id !== original)!.id;
    await bench.act(() => bench.now.view.unpackSubgraphNode(original));
    await bench.act(() => bench.now.view.unpackSubgraphNode(copy));
    const { nodes } = bench.tab();
    expect(nodes).toHaveLength(5);
    expect(idsInUse(nodes).size).toBe(5);
    expect(nodes.filter(found => found.params.q === 20)).toHaveLength(2);
    // None lies exactly on another, where only one of the two could be seen.
    const [first, second] = nodes.filter(found => found.params.q === 20).map(found => found.position);
    expect(second).not.toEqual(first);
  });
});
