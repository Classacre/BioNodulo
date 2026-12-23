import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { getDefaultStore } from 'jotai';
import { createRef, forwardRef, useImperativeHandle, useRef, useState, type RefObject } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { clipboardText, resetClipboardMirror, serializeSelection } from '../components/canvas/clipboard';
import { settleFrames } from '../components/canvas/model/groups';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { addNodesToActiveWorkflow, createNodeFromMeta, requestNodeSelection } from '../features/canvasInput/createNode';
import { closeQuickAdd } from '../features/canvasInput/quickAdd';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { setLanguage } from '../i18n';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, Workflow, WorkflowNode } from '../types';
import { measureCanvasInTests, trimInfo, trimNode } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

// Every node is drawn 220 x 90.
measureCanvasInTests();

const SIZE = { width: 220, height: 90 };
const sizeOf = () => SIZE;

function frame(id: string, x: number, y: number, width: number, height: number): WorkflowNode {
  return { id, type: 'group', position: [x, y], params: {}, ui: { title: 'Frame', width, height } };
}
const at = (nodes: readonly WorkflowNode[], id: string) => nodes.find(node => node.id === id)!;
const moveTo = (nodes: readonly WorkflowNode[], id: string, x: number, y: number) =>
  nodes.map(node => (node.id === id ? { ...node, position: [x, y] as [number, number] } : node));
const parents = (nodes: readonly WorkflowNode[]) => Object.fromEntries(nodes.filter(node => node.type !== 'group').map(node => [node.id, node.parentId ?? null]));

// Quick Add's search loads on first use.
beforeAll(() => loadNodeSearches());

describe('the frame a moved or added node belongs to', () => {
  const g = frame('g', 0, 0, 600, 300);

  it('a node at least half on a frame joins it and the frame grows to hold it; less than half leaves it', () => {
    // 440..660 against the frame's 0..600: 160 of 220 px on it.
    const joined = settleFrames(moveTo([g, trimNode('x', 900, 0)], 'x', 440, 100), new Set(['x']), sizeOf);
    expect(at(joined, 'x').parentId).toBe('g');
    expect(at(joined, 'g').ui).toMatchObject({ width: 690, height: 300 });

    // 620..840 against the grown frame's 0..690: 70 of 220 px on it.
    const left = settleFrames(moveTo(joined, 'x', 620, 100), new Set(['x']), sizeOf);
    expect(at(left, 'x').parentId).toBeUndefined();
  });

  it('a node dragged out and back in is in the frame again, and one dragged from one frame to another changes frame', () => {
    const h = frame('h', 1000, 0, 600, 300);
    const start = [g, h, trimNode('x', 40, 60, { parentId: 'g' })];
    const out = settleFrames(moveTo(start, 'x', 700, 400), new Set(['x']), sizeOf);
    expect(at(out, 'x').parentId).toBeUndefined();
    const back = settleFrames(moveTo(out, 'x', 100, 100), new Set(['x']), sizeOf);
    expect(at(back, 'x').parentId).toBe('g');
    const across = settleFrames(moveTo(back, 'x', 1100, 100), new Set(['x']), sizeOf);
    expect(at(across, 'x').parentId).toBe('h');
  });

  it('of frames lying one in another the innermost takes the node; of two alike the one drawn on top', () => {
    const inner = frame('inner', 100, 50, 400, 200);
    const nested = settleFrames([g, inner, trimNode('x', 150, 100)], new Set(['x']), sizeOf);
    expect(at(nested, 'x').parentId).toBe('inner');

    const twin = frame('twin', 0, 0, 600, 300);
    expect(at(settleFrames([g, twin, trimNode('x', 150, 100)], new Set(['x']), sizeOf), 'x').parentId).toBe('twin');
  });

  it('a multi-selection moved across two frames: each node ends in the frame it lies in', () => {
    const h = frame('h', 1000, 0, 600, 300);
    const start = [g, h, trimNode('a', 40, 60, { parentId: 'g' }), trimNode('b', 1040, 60, { parentId: 'h' })];
    // Moved 500 px right together, each lies mostly beside its frame; moved 1,000 px, a lies in h.
    const halfway = settleFrames(moveTo(moveTo(start, 'a', 540, 60), 'b', 1540, 60), new Set(['a', 'b']), sizeOf);
    expect(parents(halfway)).toEqual({ a: null, b: null });
    const over = settleFrames(moveTo(moveTo(start, 'a', 1040, 60), 'b', 2040, 60), new Set(['a', 'b']), sizeOf);
    expect(parents(over)).toEqual({ a: 'h', b: null });
  });

  it('nodes carried along with their frame stay in it; a pinned one the frame left behind stays only while half of it is still on it', () => {
    const start = [g, trimNode('c', 40, 60, { parentId: 'g' }), trimNode('p', 300, 60, { parentId: 'g', ui: { pinned: true } })];
    // The frame and c moved 200 px right; p kept its place: 300..520 against 200..800.
    const near = settleFrames(moveTo(moveTo(start, 'g', 200, 0), 'c', 240, 60), new Set(['g', 'c']), sizeOf);
    expect(parents(near)).toEqual({ c: 'g', p: 'g' });
    // 500 px right: 300..520 against 500..1100, 20 of 220 px on it.
    const far = settleFrames(moveTo(moveTo(start, 'g', 500, 0), 'c', 540, 60), new Set(['g', 'c']), sizeOf);
    expect(parents(far)).toEqual({ c: 'g', p: null });
    expect(at(far, 'p').position).toEqual([300, 60]);
  });

  it('a frame joins no frame, nor does a subgraph boundary panel', () => {
    const inner = frame('inner', 100, 50, 300, 150);
    const panel: WorkflowNode = { id: 'sub.__subgraph_io_inputs__', type: '__subgraph_io_inputs__', position: [100, 100], params: {} };
    const settled = settleFrames([g, inner, panel], new Set(['inner', panel.id]), sizeOf);
    expect(settled.every(node => !node.parentId)).toBe(true);
  });

  it('there is no collapsed frame for a node to be dropped on: collapsing leaves a frame open', async () => {
    const harness = await mountCanvas([g, trimNode('c', 40, 60, { parentId: 'g' })]);
    await act(async () => { await executeCommand('canvas.collapse', { nodeId: 'g' }); });
    expect(at(harness.current.nodes(), 'g').ui?.collapsed).toBeUndefined();
  });
});

/** The canvas as the app has it: the workflow, its undo history and the commands. */
interface AppHandle {
  canvas: WorkflowCanvasRef | null;
  nodes: () => WorkflowNode[];
  undo: () => void;
}

const AppCanvas = forwardRef<AppHandle, { initial: Workflow }>(function AppCanvas({ initial }, ref) {
  const [workflow, setWorkflow] = useState(initial);
  const latest = useRef(workflow);
  const [owner] = useState(() => ({}));
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const history = useOwnedWorkflowHistory({
    owner, documentId: initial.id!, workflow, getViewport: () => undefined,
    apply: snapshot => {
      latest.current = { ...latest.current, nodes: snapshot.nodes, edges: snapshot.edges };
      setWorkflow(latest.current);
    },
  });
  const change = (patch: Partial<Workflow>) => {
    if (!history.queuePatch(patch)) return;
    latest.current = { ...latest.current, ...patch };
    setWorkflow(latest.current);
  };
  useImperativeHandle(ref, () => ({
    get canvas() { return canvasRef.current; },
    nodes: () => latest.current.nodes,
    undo: history.undo,
  }), [history.undo]);
  return (
    <WorkflowCanvas
      ref={canvasRef} nodes={workflow.nodes} edges={workflow.edges} objectInfo={trimInfo}
      workflowId={initial.id} workflowName="Frames"
      onNodesChange={nodes => change({ nodes })} onEdgesChange={edges => change({ edges })}
      onPushHistory={history.pushHistory} onBeginHistory={history.begin} onEndHistory={history.end}
      snapToGrid={false} showMinimap={false}
    />
  );
});

let workflowCount = 0;
const workflowOf = (nodes: WorkflowNode[]): Workflow => ({
  id: `frames-${(workflowCount += 1)}`, name: 'Frames', app: 'bionodulo', version: '2.0', outputs: {}, nodes, edges: [],
});

async function mountCanvas(nodes: WorkflowNode[]): Promise<RefObject<AppHandle>> {
  const app = createRef<AppHandle>();
  const commands = installTestCommands({
    get canvas() { return app.current?.canvas ?? null; },
    get hasSelection() { return (app.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
  });
  onTestFinished(commands.dispose);
  const view = render(<AppCanvas ref={app} initial={workflowOf(nodes)} />);
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  // At 100 % from the origin, a screen pixel is a flow unit.
  act(() => app.current!.canvas!.setViewport({ x: 0, y: 0, scale: 1 }));
  return app as RefObject<AppHandle>;
}

const nodeEl = (id: string) => document.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!;

/** A mouse event as d3-drag (React Flow's node drag) needs it. */
function mouse(type: 'mousedown' | 'mousemove' | 'mouseup', target: EventTarget, init: MouseEventInit) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, ...init });
  Object.defineProperty(event, 'view', { value: window });
  act(() => { target.dispatchEvent(event); });
}

/**
 * Drags a node by (dx, dy) screen pixels (the camera is at 100 %). The
 * alignment helper lines may snap the drop a few pixels to another node's edge.
 */
function drag(id: string, dx: number, dy: number, { altKey = false } = {}) {
  mouse('mousedown', nodeEl(id), { buttons: 1, clientX: 10, clientY: 10 });
  mouse('mousemove', window, { buttons: 1, altKey, clientX: 12, clientY: 10 });
  mouse('mousemove', window, { buttons: 1, altKey, clientX: 10 + dx, clientY: 10 + dy });
  mouse('mouseup', window, { clientX: 10 + dx, clientY: 10 + dy });
}

async function select(wanted: string[]) {
  act(() => requestNodeSelection(wanted));
  await waitFor(() => expect([...document.querySelectorAll<HTMLElement>('.react-flow__node.selected')].map(el => el.dataset.id).sort())
    .toEqual([...wanted].sort()));
}

describe('on the canvas', () => {
  beforeEach(async () => {
    await setLanguage('en');
    getDefaultStore().set(resetSubgraphNavAtom);
    resetClipboardMirror();
  });
  afterEach(() => { act(() => closeQuickAdd()); });

  it('a node dragged into a frame joins it, the frame grows, and Undo takes both back', async () => {
    const app = await mountCanvas([frame('g', -40, -60, 700, 300), trimNode('x', 900, 0)]);
    await select(['x']);

    drag('x', -460, 40);
    await waitFor(() => expect(at(app.current.nodes(), 'x').parentId).toBe('g'));
    const x = at(app.current.nodes(), 'x');
    expect(x.position[0]).toBeCloseTo(440, -1);
    // It sticks out on the right: the frame grows to it and 30 px of padding, from -40.
    expect(at(app.current.nodes(), 'g').ui!.width).toBe(Math.round(x.position[0] + 220 + 30 + 40));

    act(() => app.current.undo());
    expect(at(app.current.nodes(), 'x')).toMatchObject({ position: [900, 0] });
    expect(at(app.current.nodes(), 'x').parentId).toBeUndefined();
    expect(at(app.current.nodes(), 'g').ui).toMatchObject({ width: 700 });
  });

  it('a node dragged out of its frame leaves it, and Undo puts it back in', async () => {
    const app = await mountCanvas([frame('g', -40, -60, 700, 300), trimNode('c', 0, 0, { parentId: 'g' })]);
    await select(['c']);

    drag('c', 900, 0);
    await waitFor(() => expect(at(app.current.nodes(), 'c').parentId).toBeUndefined());
    act(() => app.current.undo());
    expect(at(app.current.nodes(), 'c')).toMatchObject({ parentId: 'g', position: [0, 0] });
  });

  it('a paste at a point inside a frame and a duplicate of a node in it join the frame', async () => {
    const app = await mountCanvas([frame('g', -40, -60, 1200, 700), trimNode('c', 0, 0, { parentId: 'g' })]);
    const payload = serializeSelection([trimNode('p', 0, 0)], [], ['p'])!;
    await act(async () => {
      const event = new Event('paste') as ClipboardEvent;
      Object.defineProperty(event, 'clipboardData', { value: { files: [], items: [], getData: () => clipboardText(payload) } });
      await executeCommand('canvas.paste', { at: { x: 600, y: 300 }, clipboardEvent: event });
    });
    await waitFor(() => expect(app.current.nodes()).toHaveLength(3));
    expect(app.current.nodes()[2]).toMatchObject({ position: [600, 300], parentId: 'g' });

    await select(['c']);
    await act(async () => { await executeCommand('canvas.duplicate'); });
    await waitFor(() => expect(app.current.nodes()).toHaveLength(4));
    expect(app.current.nodes()[3].parentId).toBe('g');
  });

  it('the copy an Alt+drag leaves where a node of a frame was is in that frame', async () => {
    const app = await mountCanvas([frame('g', -40, -60, 700, 300), trimNode('c', 0, 0, { parentId: 'g' })]);
    await select(['c']);

    drag('c', 900, 0, { altKey: true });

    await waitFor(() => expect(app.current.nodes()).toHaveLength(3));
    const [, moved, copy] = app.current.nodes();
    expect(moved.id).toBe('c');
    expect(moved.position[0]).toBeCloseTo(900, -1);
    expect(moved.parentId).toBeUndefined();
    expect(copy).toMatchObject({ position: [0, 0], parentId: 'g' });
  });

  it('a node added with Quick Add from a double-click on a frame\'s body is in the frame', async () => {
    const app = await mountCanvas([frame('g', -40, -60, 700, 300)]);
    fireEvent.doubleClick(nodeEl('g').querySelector('.bio-group-node')!, { clientX: 100, clientY: 40 });
    await userEvent.type(screen.getByRole('combobox', { name: 'Search for a node to add' }), 'trim');
    await userEvent.keyboard('{Enter}');

    await waitFor(() => expect(app.current.nodes()).toHaveLength(2));
    expect(app.current.nodes()[1]).toMatchObject({ type: 'trim', parentId: 'g' });
  });

  it('a pinned node keeps its place when Align moves its frame, and leaves the frame once it is no longer on it', async () => {
    const app = await mountCanvas([
      frame('g', -40, -60, 700, 300), trimNode('c', 0, 0, { parentId: 'g', ui: { pinned: true } }), trimNode('e', -600, 400),
    ]);
    await select(['g', 'c', 'e']);
    await act(async () => { await executeCommand('canvas.align.left'); });

    expect(at(app.current.nodes(), 'g').position).toEqual([-600, -60]);
    expect(at(app.current.nodes(), 'c')).toMatchObject({ position: [0, 0] });
    expect(at(app.current.nodes(), 'c').parentId).toBeUndefined();
  });

  it('a pinned node stays put while its frame is dragged; the other nodes go along', async () => {
    const app = await mountCanvas([
      frame('g', -40, -60, 700, 300), trimNode('c', 0, 0, { parentId: 'g' }), trimNode('p', 400, 0, { parentId: 'g', ui: { pinned: true } }),
    ]);
    await select(['g']);

    drag('g', 100, 0);

    await waitFor(() => expect(at(app.current.nodes(), 'g').position[0]).toBeCloseTo(60, -1));
    const moved = at(app.current.nodes(), 'g').position[0] + 40;
    expect(at(app.current.nodes(), 'c').position).toEqual([moved, 0]);
    // Still more than half on the frame, so still in it.
    expect(at(app.current.nodes(), 'p')).toMatchObject({ position: [400, 0], parentId: 'g' });
    // And drawn where it is.
    const [, x, y] = /translate\(([-\d.]+)px, ?([-\d.]+)px\)/.exec(nodeEl('p').style.transform)!.map(Number);
    expect([x, y]).toEqual([400, 0]);
  });

  it('Arrange leaves a pinned node in a frame where it is', async () => {
    const app = await mountCanvas([
      frame('g', -40, -60, 700, 300), trimNode('p', 0, 0, { parentId: 'g', ui: { pinned: true } }), trimNode('a', 900, 900), trimNode('b', 1500, 200),
    ]);
    await act(async () => { app.current.canvas!.autoLayout(); });
    expect(at(app.current.nodes(), 'p')).toMatchObject({ position: [0, 0], parentId: 'g' });
  });
});

describe('a node added from outside the canvas (the Nodes panel, a drop, a pasted file)', () => {
  const trim = trimInfo.trim as NodeMetadata;

  it('is in the frame it lands in, and Undo takes it out with the frame as it was', () => {
    const { result } = renderHook(() => {
      const [workflow, setWorkflow] = useState(() => workflowOf([frame('g', 0, 0, 400, 300), trimNode('loose', 900, 0)]));
      const [owner] = useState(() => ({}));
      const history = useOwnedWorkflowHistory({
        owner, documentId: workflow.id!, workflow, getViewport: () => undefined,
        apply: patch => setWorkflow(current => ({ ...current, ...patch })),
      });
      return { workflow, history };
    });
    const dropped = createNodeFromMeta(trim, { position: { x: 200, y: 100 } });
    act(() => {
      addNodesToActiveWorkflow({ activeWorkflowRef: { current: result.current.workflow }, commitHistoryPatch: result.current.history.commitPatch }, [dropped]);
    });
    expect(at(result.current.workflow.nodes, dropped.id).parentId).toBe('g');
    expect(at(result.current.workflow.nodes, 'g').ui!.width).toBeGreaterThan(400);
    expect(at(result.current.workflow.nodes, 'loose').parentId).toBeUndefined();

    act(() => result.current.history.undo());
    expect(result.current.workflow.nodes.map(node => node.id)).toEqual(['g', 'loose']);
    expect(at(result.current.workflow.nodes, 'g').ui).toMatchObject({ width: 400, height: 300 });
  });

  it('outside every frame is in none', () => {
    let committed: WorkflowNode[] = [];
    const dropped = createNodeFromMeta(trim, { position: { x: 900, y: 600 } });
    addNodesToActiveWorkflow({
      activeWorkflowRef: { current: workflowOf([frame('g', 0, 0, 400, 300)]) },
      commitHistoryPatch: patch => { committed = patch.nodes!; return true; },
    }, [dropped]);
    expect(at(committed, dropped.id).parentId).toBeUndefined();
  });
});
