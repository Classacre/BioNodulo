import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, forwardRef, type ComponentProps, type RefObject } from 'react';
import { afterAll, beforeAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type { Edge as RFEdge, Node as RFNode } from '@xyflow/react';
import { setLanguage } from '../i18n';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { getHelperLines } from '../components/canvas/helperLineCalc';
import { canvasGesture } from '../components/canvas/hooks/canvasResizeWatch';
// The canvas loads the node log on first use. Under load that takes longer than the second a case waits for it.
import '../components/canvas/NodeLogsPopover';
import { workflowDocuments } from '../features/workflow/documents';
import { nodeDownloadKey, nodeDownloadProgressAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import { installTestCommands } from './helpers/commands';
import type { ObjectInfo, RunRecord, Workflow, WorkflowEdge, WorkflowNode } from '../types';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

// What the canvas hands React Flow on each render, so the tests can compare
// node and edge objects across edits.
const probe = vi.hoisted(() => ({ nodes: [] as RFNode[], edges: [] as RFEdge[] }));
// Renders of each node's body: NodeWidgets re-renders exactly when its BioNode
// does, so this counts node re-renders.
const widgetRenders = vi.hoisted(() => new Map<string, number>());

vi.mock('@xyflow/react', async importOriginal => {
  const actual = await importOriginal<typeof import('@xyflow/react')>();
  const Probe = forwardRef<HTMLDivElement, ComponentProps<typeof actual.ReactFlow>>(function Probe(props, ref) {
    probe.nodes = (props.nodes ?? []) as RFNode[];
    probe.edges = (props.edges ?? []) as RFEdge[];
    return <actual.ReactFlow {...props} ref={ref} />;
  });
  return { ...actual, ReactFlow: Probe };
});

vi.mock('../components/canvas/NodeWidgets', () => ({
  default: ({ nodeId }: { nodeId: string }) => {
    widgetRenders.set(nodeId, (widgetRenders.get(nodeId) ?? 0) + 1);
    return null;
  },
}));

const { default: WorkflowCanvas } = await import('../components/canvas/WorkflowCanvas');

const objectInfo: ObjectInfo = {
  trim: {
    id: 'trim', display_name: 'Trim', category: 'trimming',
    input_types: { required: { reads: { type: 'FASTQ' }, quality: { type: 'INT', default: 20 } } },
    return_names: ['trimmed'], return_types: ['FASTQ'],
  },
};

function node(id: string, x: number, y: number, params: Record<string, unknown> = { quality: 20 }): WorkflowNode {
  return { id, type: 'trim', position: [x, y], params };
}

// jsdom has no layout. React Flow measures its pane and each node through a
// ResizeObserver and the element's offset size; give the pane and every node a
// size and make the observer report as soon as it observes, so nodes get
// measurements and handle bounds the way they do in a browser.
function offsetSize(element: HTMLElement, node: number, pane: number): number {
  if (element.classList.contains('react-flow__node')) return node;
  return element.classList.contains('react-flow__renderer') ? pane : 0;
}
const offsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
const offsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
const ResizeObserverBefore = globalThis.ResizeObserver;

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
    configurable: true,
    get(this: HTMLElement) { return offsetSize(this, 220, 500); },
  });
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
    configurable: true,
    get(this: HTMLElement) { return offsetSize(this, 90, 500); },
  });
  globalThis.ResizeObserver = class {
    constructor(private readonly callback: ResizeObserverCallback) {}
    observe(target: Element) {
      queueMicrotask(() => act(() => this.callback([{ target } as ResizeObserverEntry], this as unknown as ResizeObserver)));
    }
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

afterAll(() => {
  if (offsetWidth) Object.defineProperty(HTMLElement.prototype, 'offsetWidth', offsetWidth);
  if (offsetHeight) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', offsetHeight);
  globalThis.ResizeObserver = ResizeObserverBefore;
});

beforeEach(() => {
  getDefaultStore().set(resetSubgraphNavAtom);
  getDefaultStore().set(nodeDownloadProgressAtom, {});
  setRuns([]);
  // The canvas shows runs of the open workflow; the runs below belong to it.
  const open = { id: 'wf-reconcile', version: '2.0', app: 'bionodulo', name: 'Reconcile', nodes: [], edges: [] } as unknown as Workflow;
  getDefaultStore().set(canvasRunScopeAtom, { workflow: open, editorMode: false, cloudSources: new Map() });
  widgetRenders.clear();
});

interface CanvasProps {
  nodes: WorkflowNode[];
  edges?: WorkflowEdge[];
  onNodesChange?: (nodes: WorkflowNode[]) => void;
  onEdgesChange?: (edges: WorkflowEdge[]) => void;
  onPushHistory?: () => void;
  canvasRef?: React.Ref<WorkflowCanvasRef>;
}

// Like the app's, the change handlers keep their identity across renders.
const stable = { onNodesChange: vi.fn(), onEdgesChange: vi.fn(), onPushHistory: vi.fn() };

function canvas({ nodes, edges = [], onNodesChange = stable.onNodesChange, onEdgesChange = stable.onEdgesChange, onPushHistory = stable.onPushHistory, canvasRef }: CanvasProps) {
  // The app rebuilds its run handler on every workflow edit; a fresh function
  // per render reproduces that.
  return <WorkflowCanvas ref={canvasRef} nodes={nodes} edges={edges} objectInfo={objectInfo}
    workflowId="reconcile" workflowName="Reconcile" onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
    onPushHistory={onPushHistory} onExecuteSelected={vi.fn()} snapToGrid={false} showMinimap={false} />;
}

// Context menu rows run commands, which act on the canvas the shell publishes.
function installCommandsFor(canvasRef: RefObject<WorkflowCanvasRef | null>) {
  const commands = installTestCommands({ get canvas() { return canvasRef.current; } });
  onTestFinished(commands.dispose);
}

const rfNode = (id: string) => probe.nodes.find(candidate => candidate.id === id);
const rfEdge = (id: string) => probe.edges.find(candidate => candidate.id === id);
const nodeElement = (container: HTMLElement, id: string) => container.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`);

async function measured(ids: string[]) {
  await waitFor(() => {
    for (const id of ids) expect(rfNode(id)?.measured?.height).toBe(90);
  });
}

describe('canvas reconcile', () => {
  const edge: WorkflowEdge = { id: 'a-b', from: { node: 'a', output: 'trimmed' }, to: { node: 'b', input: 'reads' } };

  it('rebuilds only the edited node and keeps its measurement', async () => {
    const a = node('a', 0, 0);
    const b = node('b', 300, 0);
    const view = render(canvas({ nodes: [a, b], edges: [edge] }));
    await screen.findAllByText('Trim');
    await measured(['a', 'b']);
    const before = { a: rfNode('a')!, b: rfNode('b')!, edge: rfEdge('a-b')! };
    const rendersOfB = widgetRenders.get('b');

    const edited = { ...a, params: { quality: 30 } };
    view.rerender(canvas({ nodes: [edited, b], edges: [edge] }));
    await waitFor(() => expect((rfNode('a')!.data as { g: { params: Record<string, unknown> } }).g.params.quality).toBe(30));

    expect(rfNode('b')).toBe(before.b);
    expect(rfEdge('a-b')).toBe(before.edge);
    expect(rfNode('a')).not.toBe(before.a);
    expect(rfNode('a')!.measured).toEqual(before.a.measured);
    expect(nodeElement(view.container, 'a')).toBeVisible();
    // A stable actions context and an unchanged node object: B does not render.
    expect(widgetRenders.get('b')).toBe(rendersOfB);
    expect(widgetRenders.get('a')).toBeGreaterThan(0);
  });

  it('paints a run status on its own node without rebuilding any node', async () => {
    const view = render(canvas({ nodes: [node('a', 0, 0), node('b', 300, 0)] }));
    await screen.findAllByText('Trim');
    await measured(['a', 'b']);
    const nodesBefore = probe.nodes;
    const rendersOfB = widgetRenders.get('b');

    act(() => setRuns([{
      run_id: 'r1', workflow_id: 'wf-reconcile', workflow_name: 'Reconcile', status: 'running', execution_plan: ['a', 'b'],
      node_statuses: [{ node_id: 'a', status: 'running' }], node_outputs: {}, previews: {}, artifacts: {},
    } as RunRecord]));

    await waitFor(() => expect(view.container.querySelector('.bio-node[data-node-id="a"]')).toHaveAttribute('data-status', 'running'));
    expect(view.container.querySelector('.bio-node[data-node-id="a"]')).toHaveClass('running');
    expect(view.container.querySelector('.bio-node[data-node-id="b"]')).toHaveAttribute('data-status', '');
    expect(probe.nodes).toBe(nodesBefore);
    expect(widgetRenders.get('b')).toBe(rendersOfB);
  });

  it('draws a download bar on the downloading node only', async () => {
    const view = render(canvas({ nodes: [node('a', 0, 0), node('b', 300, 0)] }));
    await screen.findAllByText('Trim');
    act(() => setRuns([{
      run_id: 'r1', workflow_id: 'wf-reconcile', workflow_name: 'Reconcile', status: 'running', execution_plan: ['a', 'b'],
      node_statuses: [{ node_id: 'a', status: 'running' }], node_outputs: {}, previews: {}, artifacts: {},
    } as RunRecord]));
    const rendersOfB = widgetRenders.get('b');

    act(() => getDefaultStore().set(nodeDownloadProgressAtom, { [nodeDownloadKey('r1', 'a')]: { downloaded: 50, total: 100 } }));

    const bar = await waitFor(() => {
      const found = view.container.querySelector('.bio-node[data-node-id="a"] [role="progressbar"]');
      expect(found).not.toBeNull();
      return found!;
    });
    expect(bar).toHaveAttribute('aria-valuenow', '50');
    expect(view.container.querySelector('.bio-node[data-node-id="b"] [role="progressbar"]')).toBeNull();
    expect(widgetRenders.get('b')).toBe(rendersOfB);
  });

  it('hands up only the half of the graph an edit changed', async () => {
    const onNodesChange = vi.fn();
    const onEdgesChange = vi.fn();
    const a = node('a', 0, 0);
    const b = node('b', 300, 0);
    const canvasRef = createRef<WorkflowCanvasRef>();
    installCommandsFor(canvasRef);
    const view = render(canvas({ nodes: [a, b], edges: [edge], onNodesChange, onEdgesChange, canvasRef }));
    await screen.findAllByText('Trim');

    fireEvent.contextMenu(view.container.querySelector('.react-flow__edge')!);
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Delete connection' }));

    expect(onEdgesChange).toHaveBeenCalledWith([]);
    expect(onNodesChange).not.toHaveBeenCalled();
  });

  it('saves an arrow-key nudge as one undoable step', async () => {
    const onNodesChange = vi.fn();
    const onPushHistory = vi.fn();
    const view = render(canvas({ nodes: [node('a', 0, 0)], onNodesChange, onPushHistory }));
    await screen.findByText('Trim');
    await measured(['a']);
    const element = nodeElement(view.container, 'a')!;

    fireEvent.keyDown(element, { key: 'Enter' });
    await waitFor(() => expect(rfNode('a')?.selected).toBe(true));
    fireEvent.keyDown(element, { key: 'ArrowRight' });
    fireEvent.keyDown(element, { key: 'ArrowRight' });

    await waitFor(() => expect(onNodesChange).toHaveBeenCalledTimes(1), { timeout: 2000 });
    expect(onNodesChange.mock.calls[0][0][0].position).toEqual([10, 0]);
    expect(onPushHistory).toHaveBeenCalledTimes(1);
  });

  it('saves a nudge that is still waiting when another tab is about to take the canvas', async () => {
    const onNodesChange = vi.fn();
    const onPushHistory = vi.fn();
    const view = render(canvas({ nodes: [node('a', 0, 0)], onNodesChange, onPushHistory }));
    await screen.findByText('Trim');
    await measured(['a']);
    const element = nodeElement(view.container, 'a')!;

    fireEvent.keyDown(element, { key: 'Enter' });
    await waitFor(() => expect(rfNode('a')?.selected).toBe(true));
    fireEvent.keyDown(element, { key: 'ArrowRight' });
    await waitFor(() => expect(rfNode('a')?.position.x).toBe(5));
    expect(onNodesChange).not.toHaveBeenCalled();
    // Until then a newer state of the workflow waits for it, as for a drag.
    expect(canvasGesture()).toBe(true);

    act(() => workflowDocuments.announceLeave());
    expect(canvasGesture()).toBe(false);
    expect(onNodesChange).toHaveBeenCalledTimes(1);
    expect(onNodesChange.mock.calls[0][0][0].position).toEqual([5, 0]);
    expect(onPushHistory).toHaveBeenCalledTimes(1);

    // It was saved once: the timer it would have been saved by is gone, and a
    // later change of tab finds nothing waiting.
    await new Promise(resolve => setTimeout(resolve, 400));
    act(() => workflowDocuments.announceLeave());
    expect(onNodesChange).toHaveBeenCalledTimes(1);
  });

  it('relabels node categories on a language switch', async () => {
    const view = render(canvas({ nodes: [node('a', 0, 0)] }));
    await screen.findByText('Trim');
    const element = () => view.container.querySelector('.bio-node[data-node-id="a"]');
    expect(element()).toHaveAttribute('data-category', 'Read Preprocessing');

    try {
      await act(() => setLanguage('es'));
      await waitFor(() => expect(element()).toHaveAttribute('data-category', 'Preprocesamiento de lecturas'));
    } finally {
      await act(() => setLanguage('en'));
    }
  });

  it('shows no run status on a muted or a bypassed node that a run reached, and tells them apart', async () => {
    const view = render(canvas({ nodes: [
      { ...node('m', 0, 0), ui: { muted: true } }, { ...node('b', 300, 0), ui: { bypassed: true } }, node('n', 600, 0),
    ] }));
    await screen.findAllByText('Trim');
    act(() => setRuns([{
      run_id: 'r2', workflow_id: 'wf-reconcile', workflow_name: 'Reconcile', status: 'completed', execution_plan: ['m', 'b', 'n'],
      node_statuses: ['m', 'b', 'n'].map(id => ({ node_id: id, status: 'completed' })), node_outputs: {}, previews: {}, artifacts: {},
    } as RunRecord]));

    const bio = (id: string) => view.container.querySelector<HTMLElement>(`.bio-node[data-node-id="${id}"]`)!;
    await waitFor(() => expect(bio('n')).toHaveAttribute('data-status', 'completed'));
    expect(bio('n').querySelector('.node-run-badge')).not.toBeNull();
    for (const id of ['m', 'b']) {
      expect(bio(id)).toHaveAttribute('data-status', '');
      expect(bio(id).querySelector('.node-run-badge')).toBeNull();
    }
    expect(bio('m')).toHaveClass('muted');
    expect(bio('m').querySelector('.bio-node-state-chip')).toHaveTextContent('Muted');
    expect(bio('b')).toHaveClass('bypassed');
    expect(bio('b').querySelector('.bio-node-state-chip')).toHaveTextContent('Bypassed');
  });

  it('gives a pinned node a lock instead of drag and resize', async () => {
    const view = render(canvas({ nodes: [{ ...node('p', 0, 0), ui: { pinned: true } }, node('f', 300, 0)] }));
    await screen.findAllByText('Trim');
    await measured(['p', 'f']);
    expect(rfNode('p')?.draggable).toBe(false);
    expect(rfNode('f')?.draggable).toBe(true);

    fireEvent.click(nodeElement(view.container, 'p')!);
    await waitFor(() => expect(nodeElement(view.container, 'p')).toHaveClass('selected'));
    expect(nodeElement(view.container, 'p')!.querySelector('.react-flow__resize-control')).toBeNull();
    expect(within(nodeElement(view.container, 'p')!).getByRole('img', { name: /^Pinned/ }).querySelector('svg')).not.toBeNull();

    fireEvent.click(nodeElement(view.container, 'f')!);
    await waitFor(() => expect(nodeElement(view.container, 'f')!.querySelector('.react-flow__resize-control')).not.toBeNull());
  });

  it('cannot delete a pinned node from its toolbar', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    installCommandsFor(canvasRef);
    const view = render(canvas({ nodes: [{ ...node('a', 0, 0), ui: { pinned: true } }], canvasRef }));
    await screen.findByText('Trim');
    await measured(['a']);

    fireEvent.keyDown(nodeElement(view.container, 'a')!, { key: 'Enter' });

    expect(await screen.findByRole('button', { name: 'Delete' })).toBeDisabled();
  });
});

describe('canvas culling', () => {
  // A 10 x 10 grid 400 px apart; React Flow's pane is 500 x 500 under jsdom.
  const grid = (count: number) => Array.from({ length: count }, (_, index) => node(`n${index}`, (index % 10) * 400, Math.floor(index / 10) * 400));

  async function mountAt100Percent(count: number) {
    const canvasRef = createRef<WorkflowCanvasRef>();
    // Start empty so the mount does not fit the view: the camera stays at the
    // origin at 100 %.
    const view = render(canvas({ nodes: [], canvasRef }));
    const nodes = grid(count);
    view.rerender(canvas({ nodes, canvasRef }));
    await measured(nodes.map(candidate => candidate.id));
    act(() => canvasRef.current?.setViewport({ x: 0, y: 0, scale: 1 }));
    return view;
  }

  it('mounts only the nodes in view when the level has more than 80 nodes', async () => {
    const view = await mountAt100Percent(100);

    await waitFor(() => expect(nodeElement(view.container, 'n99')).toBeNull());
    expect(nodeElement(view.container, 'n0')).not.toBeNull();
    expect(nodeElement(view.container, 'n11')).not.toBeNull();
    expect(view.container.querySelectorAll('.react-flow__node').length).toBeLessThan(10);
  });

  it('keeps every node mounted at 80 nodes or fewer', async () => {
    const view = await mountAt100Percent(80);

    expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(80);
    expect(nodeElement(view.container, 'n79')).not.toBeNull();
  });

  async function openLogsOfN0(count: number) {
    const canvasRef = createRef<WorkflowCanvasRef>();
    installCommandsFor(canvasRef);
    const view = render(canvas({ nodes: [], canvasRef }));
    const nodes = grid(count);
    view.rerender(canvas({ nodes, canvasRef }));
    await measured(nodes.map(candidate => candidate.id));
    act(() => canvasRef.current?.setViewport({ x: 0, y: 0, scale: 1 }));
    fireEvent.contextMenu(nodeElement(view.container, 'n0')!);
    fireEvent.click(await screen.findByRole('menuitem', { name: 'View logs' }));
    const popover = await screen.findByRole('dialog', { name: 'Node logs' });
    return { view, canvasRef, nodes, popover };
  }

  it('keeps the node log open beside its node when the node is panned out of view on a culled level', async () => {
    // The pane and the canvas host are 500 x 500 at the window's top left.
    const pane = new DOMRect(0, 0, 500, 500);
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.matches('.react-flow, .workflow-canvas-host') ? pane : new DOMRect();
    });
    try {
      const { view, canvasRef, popover } = await openLogsOfN0(100);
      // Too narrow beside n0, so the log opens under it: 10 px below its 90 px.
      expect(popover.style.top).toBe('100px');

      // n0 (0..220 x 0..90) ends up just off the top left of the pane.
      act(() => canvasRef.current?.setViewport({ x: -300, y: -100, scale: 1 }));
      await waitFor(() => expect(nodeElement(view.container, 'n0')).toBeNull());

      const after = screen.getByRole('dialog', { name: 'Node logs' });
      expect(after).toBe(popover);
      // Re-anchored: beside the node, held at the pane's top left corner.
      expect([after.style.left, after.style.top]).toEqual(['12px', '12px']);
    } finally {
      rect.mockRestore();
    }
  });

  it('closes the node log when its node is deleted', async () => {
    const { view, nodes } = await openLogsOfN0(100);

    view.rerender(canvas({ nodes: nodes.filter(candidate => candidate.id !== 'n0') }));

    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Node logs' })).toBeNull());
  });
});

describe('helper lines', () => {
  type Lookup = Parameters<typeof getHelperLines>[1];

  function internal(id: string, x: number, y: number, extra: { parentId?: string; offset?: [number, number] } = {}) {
    const [ox, oy] = extra.offset ?? [0, 0];
    return [id, {
      id, parentId: extra.parentId, position: { x: x - ox, y: y - oy }, data: {},
      measured: { width: 100, height: 50 }, internals: { positionAbsolute: { x, y }, z: 0, userNode: {} },
    }] as const;
  }

  it('aligns with a grouped child by its absolute position', () => {
    const lookup = new Map([
      internal('dragged', 0, 0),
      internal('group', 1000, 1000),
      internal('child', 1200, 1100, { parentId: 'group', offset: [1000, 1000] }),
    ]) as unknown as Lookup;

    const lines = getHelperLines({ id: 'dragged', type: 'position', position: { x: 1203, y: 400 } }, lookup);

    expect(lines.vertical).toBe(1200);
    expect(lines.snapPosition.x).toBe(1200);
  });

  it('snaps a grouped child in its parent frame and ignores the dragged node children', () => {
    const lookup = new Map([
      internal('group', 1000, 1000),
      internal('dragged', 1050, 1300, { parentId: 'group', offset: [1000, 1000] }),
      internal('other', 1500, 2000),
      internal('inner', 1053, 1600, { parentId: 'dragged', offset: [1050, 1300] }),
    ]) as unknown as Lookup;

    // Relative x 497 is absolute 1497, three pixels from `other`.
    const lines = getHelperLines({ id: 'dragged', type: 'position', position: { x: 497, y: 300 } }, lookup);

    expect(lines.vertical).toBe(1500);
    expect(lines.snapPosition.x).toBe(500);
  });
});
