import { act, render, renderHook, waitFor } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import type { ComponentProps } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import BioNode from '../components/canvas/BioNode';
import { useSubgraphView } from '../components/canvas/hooks/useSubgraphView';
import { makeRoom, placesToWrite, type StepSize } from '../components/canvas/model/resultRoom';
import { resultSizeKey, resultSizesAtom, type ResultSize } from '../features/runFeedback/resultSizes';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import type { RunRecord, Workflow, WorkflowNode } from '../types';

const step = (id: string, x: number, y: number, more: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type: 'table_preview', position: [x, y], params: {}, ...more });
const frame = (id: string, x: number, y: number, height: number, more: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type: 'group', position: [x, y], params: {}, ui: { width: 280, height }, ...more });

/** Steps 220 wide and 100 tall; `grown` says how much the results add. */
const sizes = (grown: Record<string, number>) => (node: WorkflowNode): StepSize => (
  { width: 220, rest: 100, height: 100 + (grown[node.id] ?? 0) });
const ys = (nodes: WorkflowNode[]) => Object.fromEntries(nodes.map(node => [node.id, node.position[1]]));

describe('room for the results of a step', () => {
  it('moves the steps below it down, one after the other, and leaves those beside it', () => {
    const nodes = [step('a', 0, 0), step('b', 0, 110), step('c', 50, 230), step('beside', 300, 110), step('above', 0, -120)];
    expect(ys(makeRoom(nodes, sizes({ a: 80 })))).toEqual({ a: 0, b: 196, c: 312, beside: 110, above: -120 });
  });

  it('moves nothing while no step has results, or where there is room enough', () => {
    const nodes = [step('a', 0, 0), step('b', 0, 110), step('c', 0, 400)];
    expect(makeRoom(nodes, sizes({}))).toBe(nodes);
    const spaced = [step('a', 0, 0), step('c', 0, 400)];
    expect(makeRoom(spaced, sizes({ a: 80 }))).toBe(spaced);
  });

  it('leaves two steps that a person laid on each other, and a pinned one', () => {
    const nodes = [step('a', 0, 0), step('onIt', 10, 30), step('pinned', 0, 120, { ui: { pinned: true } }), step('below', 0, 240)];
    expect(ys(makeRoom(nodes, sizes({ a: 200 })))).toEqual({ a: 0, onIt: 30, pinned: 120, below: 316 });
  });

  it('takes a step that starts a little above the end of the other one for one below it', () => {
    expect(ys(makeRoom([step('a', 0, 0), step('b', 0, 80)], sizes({ a: 50 })))).toEqual({ a: 0, b: 166 });
  });

  it('makes a frame as tall as its steps need and moves what is below the frame, steps of another frame included', () => {
    const nodes = [
      frame('f', 0, 0, 280), step('a', 30, 40, { parentId: 'f' }), step('b', 30, 150, { parentId: 'f' }),
      frame('g', 0, 300, 200), step('c', 30, 340, { parentId: 'g' }), step('d', 0, 520),
    ];
    const shown = makeRoom(nodes, sizes({ a: 100 }));
    expect(ys(shown)).toEqual({ f: 0, a: 40, b: 256, g: 402, c: 442, d: 618 });
    expect(shown[0].ui?.height).toBe(386);
    expect(shown[3].ui?.height).toBe(200);
  });

  it('moves nothing more once the places on screen are written', () => {
    const nodes = [
      step('a', 0, 0), step('b', 0, 104), step('c', 0, 230),
      frame('f', 300, 0, 260), step('x', 330, 40, { parentId: 'f' }), step('y', 330, 150, { parentId: 'f' }), step('z', 300, 262),
    ];
    const grown = sizes({ a: 90, b: 33, x: 71, y: 12 });
    const written = makeRoom(nodes, grown);
    expect(written).not.toBe(nodes);
    expect(makeRoom(written, grown)).toBe(written);
  });

  it('gives the same nodes again as long as they are drawn in the same place', () => {
    const nodes = [step('a', 0, 0), step('b', 0, 110)];
    expect(makeRoom(nodes, sizes({ a: 80 }))[1]).toBe(makeRoom(nodes, sizes({ a: 80 }))[1]);
  });
});

describe('what an edit writes of the places on screen', () => {
  const stored = [step('a', 0, 0), step('b', 0, 110), frame('f', 300, 0, 200), step('x', 330, 40, { parentId: 'f' })];
  const shown = makeRoom(stored, sizes({ a: 80, x: 150 }));

  it('nothing for a value, a name or a colour', () => {
    const edited = shown.map(node => (node.id === 'b' ? { ...node, params: { rows: 3 } }
      : node.id === 'f' ? { ...node, ui: { ...node.ui, title: 'Mine' } } : node));
    const written = placesToWrite(edited, shown, stored);
    expect(written[0]).toBe(stored[0]);
    expect(written[1]).toEqual({ ...stored[1], params: { rows: 3 } });
    expect(written[2]).toEqual({ ...stored[2], ui: { ...stored[2].ui, title: 'Mine' } });
    expect(written[3]).toBe(stored[3]);
  });

  it('all of them once a step moves, comes or goes', () => {
    const moved = shown.map(node => (node.id === 'a' ? { ...node, position: [5, 0] as [number, number] } : node));
    expect(placesToWrite(moved, shown, stored)).toBe(moved);
    const fewer = shown.slice(1);
    expect(placesToWrite(fewer, shown, stored)).toBe(fewer);
    const more = [...shown, step('new', 0, 900)];
    expect(placesToWrite(more, shown, stored)).toBe(more);
  });
});

describe('the canvas with results on it', () => {
  const store = getDefaultStore();
  const nodes = [step('a', 0, 0), step('b', 0, 110)];
  const workflow = { id: 'wf', nodes, edges: [] } as unknown as Workflow;
  const run = (status: RunRecord['status']): RunRecord => ({
    run_id: 'r', workflow_id: 'wf', status, workflow_name: '', node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {},
  });

  const sizes = (size: ResultSize, workflowId = 'wf') => store.set(resultSizesAtom, new Map([[resultSizeKey(workflowId, 'a'), size]]));
  const open = (id: string) => store.set(canvasRunScopeAtom, { workflow: { ...workflow, id }, editorMode: false, cloudSources: new Map() });

  afterEach(() => {
    vi.unstubAllGlobals();
    store.set(resultSizesAtom, new Map());
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
    setRuns([]);
  });

  it('draws the step below lower without an edit, writes only what is edited, and waits for the results of a new run', async () => {
    const onNodesChange = vi.fn();
    const onEdgesChange = vi.fn();
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    const { result } = renderHook(() => useSubgraphView({
      nodes, edges: workflow.edges, workflowId: 'wf', objectInfo: {}, onNodesChange, onEdgesChange, onPushHistory: vi.fn(),
    }), { wrapper: ReactFlowProvider });
    const top = () => result.current.nodes[1].position[1];
    expect(result.current.nodes).toBe(nodes);

    // The code for it arrives with the first results.
    await act(async () => sizes({ rest: 100, height: 250 }));
    expect(top()).toBe(266);
    expect(onNodesChange).not.toHaveBeenCalled();

    act(() => result.current.emitNodes(result.current.nodes.map(node => (node.id === 'b' ? { ...node, params: { rows: 2 } } : node))));
    expect(onNodesChange).toHaveBeenLastCalledWith([nodes[0], { ...nodes[1], params: { rows: 2 } }]);
    act(() => result.current.emitNodes(result.current.nodes.map(node => (node.id === 'a' ? { ...node, position: [9, 0] } : node))));
    expect(onNodesChange.mock.lastCall![0].map((node: WorkflowNode) => node.position)).toEqual([[9, 0], [0, 266]]);

    // The run goes again: the step has no results for a moment.
    act(() => setRuns([run('running')]));
    act(() => sizes({ rest: 100, height: 100 }));
    expect(top()).toBe(266);
    act(() => setRuns([run('completed')]));
    expect(top()).toBe(110);
  });

  it('makes no room in a copy of the workflow, whose steps have the same ids', async () => {
    const props = { nodes, edges: workflow.edges, objectInfo: {}, onNodesChange: vi.fn(), onEdgesChange: vi.fn(), onPushHistory: vi.fn() };
    const { result, rerender } = renderHook(({ workflowId }) => useSubgraphView({ ...props, workflowId }), {
      wrapper: ReactFlowProvider, initialProps: { workflowId: 'wf' },
    });
    const top = () => result.current.nodes[1].position[1];
    await act(async () => sizes({ rest: 100, height: 300 }));
    expect(top()).toBe(316);
    rerender({ workflowId: 'copy' });
    expect(top()).toBe(110);
    rerender({ workflowId: 'wf' });
    expect(top()).toBe(316);
  });

  it('measures a step again when another workflow with the same ids is opened', async () => {
    const observers: Array<{ on: Set<Element>; measure: () => void }> = [];
    vi.stubGlobal('ResizeObserver', class {
      private readonly entry: { on: Set<Element>; measure: () => void };
      constructor(measure: () => void) { observers.push(this.entry = { on: new Set(), measure }); }
      observe(target: Element) { this.entry.on.add(target); }
      unobserve(target: Element) { this.entry.on.delete(target); }
      disconnect() { this.entry.on.clear(); }
    });
    const data = { categoryLabel: '', missingDependency: false, g: {
      id: 'a', type: 'x', category: '', width: 220, height: 0, inputs: [], outputs: [], params: {}, linkedParams: [], meta: null, color: '#64748b',
      muted: false, bypassed: false, collapsed: false, pinned: false, shape: 'card', title: 'A', visualOnly: false, isSubgraph: false,
    } };
    open('wf');
    const { container } = render(
      <ReactFlowProvider><BioNode {...{ id: 'a', selected: false, data } as unknown as ComponentProps<typeof BioNode>} /></ReactFlowProvider>,
    );
    // What shows results loads with the first run, and stays for a workflow without one.
    expect(container.querySelector('.bio-node-results')).toBeNull();
    act(() => setRuns([run('completed')]));
    await waitFor(() => expect(container.querySelector('.bio-node-results')).not.toBeNull());
    // jsdom lays nothing out: a step of 100, with results of the height given.
    const drawn = async (results: number) => {
      const part = container.querySelector<HTMLElement>('.bio-node-results')!;
      const step = container.querySelector<HTMLElement>('.bio-node')!;
      const set = (element: HTMLElement, name: string, value: number) => Object.defineProperty(element, name, { value, configurable: true });
      set(step, 'offsetHeight', 100 + results);
      set(part, 'offsetHeight', results);
      set(part, 'offsetTop', 100);
      const watching = observers.filter(({ on }) => on.has(part));
      expect(watching).toHaveLength(1);
      await act(async () => watching[0].measure());
    };
    await drawn(200);
    act(() => open('copy'));
    await drawn(50);
    expect(Object.fromEntries(store.get(resultSizesAtom))).toEqual({
      [resultSizeKey('wf', 'a')]: { height: 300, rest: 100 }, [resultSizeKey('copy', 'a')]: { height: 150, rest: 100 },
    });
  });
});
