import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef } from 'react';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, WorkflowNode } from '../types';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

vi.mock('../components/canvas/NodeWidgets', () => ({ default: () => null }));

const { default: WorkflowCanvas } = await import('../components/canvas/WorkflowCanvas');

const objectInfo: ObjectInfo = {
  trim: {
    id: 'trim', display_name: 'Trim', category: 'trimming',
    input_types: { required: { reads: { type: 'FASTQ' } } },
    return_names: ['trimmed'], return_types: ['FASTQ'],
  },
};

const NODE_W = 220;
const NODE_H = 90;
const PANE = 500;
const node = (id: string, x: number, y: number): WorkflowNode => ({ id, type: 'trim', position: [x, y], params: {} });

// jsdom has no layout. React Flow measures its pane and each node through a
// ResizeObserver and the element's offset size; give them sizes, and let the
// observer report as soon as it observes, as a browser does after layout.
// The observer can be held back to open a workflow whose nodes are not
// measured yet.
let measuring = true;
const heldBack: Array<() => void> = [];
function offsetSize(element: HTMLElement, nodeSize: number): number {
  if (element.classList.contains('react-flow__node')) return nodeSize;
  return element.classList.contains('react-flow__renderer') ? PANE : 0;
}
const offsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
const offsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
const ResizeObserverBefore = globalThis.ResizeObserver;

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
    configurable: true,
    get(this: HTMLElement) { return offsetSize(this, NODE_W); },
  });
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
    configurable: true,
    get(this: HTMLElement) { return offsetSize(this, NODE_H); },
  });
  globalThis.ResizeObserver = class {
    constructor(private readonly callback: ResizeObserverCallback) {}
    observe(target: Element) {
      const report = () => act(() => this.callback([{ target } as ResizeObserverEntry], this as unknown as ResizeObserver));
      if (measuring) queueMicrotask(report);
      else heldBack.push(report);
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
  measuring = true;
  heldBack.length = 0;
});

interface Tab { id: string; nodes: WorkflowNode[] }

const noop = () => {};
function canvas(tab: Tab, canvasRef: React.Ref<WorkflowCanvasRef>, extra: {
  savedViewport?: (id: string) => { x: number; y: number; scale: number } | null;
  onLeaveWorkflow?: (id: string, viewport: { x: number; y: number; scale: number }) => void;
} = {}) {
  return <WorkflowCanvas ref={canvasRef} nodes={tab.nodes} edges={[]} objectInfo={objectInfo}
    workflowId={tab.id} workflowName={tab.id} onNodesChange={noop} onEdgesChange={noop}
    onPushHistory={noop} snapToGrid={false} showMinimap={false} {...extra} />;
}

const camera = (canvasRef: React.RefObject<WorkflowCanvasRef | null>) => canvasRef.current!.getViewport();

/** Every node lies inside the pane, clear of `left` px on its left. */
function expectFramed(canvasRef: React.RefObject<WorkflowCanvasRef | null>, nodes: WorkflowNode[], left = 0) {
  const { x, y, scale } = camera(canvasRef);
  expect(scale).toBeLessThanOrEqual(1);
  for (const { position: [nx, ny] } of nodes) {
    expect(x + nx * scale).toBeGreaterThanOrEqual(left);
    expect(y + ny * scale).toBeGreaterThanOrEqual(0);
    expect(x + (nx + NODE_W) * scale).toBeLessThanOrEqual(PANE);
    expect(y + (ny + NODE_H) * scale).toBeLessThanOrEqual(PANE);
  }
}

const DEFAULT = { x: 0, y: 0, scale: 1 };
// Far from the origin and wider than the pane at 100 %: unframed, it is off screen.
const imported: Tab = { id: 'imported', nodes: [node('a', 2000, 1500), node('b', 2380, 1500), node('c', 2760, 1500)] };
const first: Tab = { id: 'first', nodes: [node('x', 0, 0)] };
const flush = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

describe('framing a workflow when it is opened', () => {
  it('frames the workflow the canvas opens with, once its nodes are measured', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    measuring = false;
    render(canvas(imported, canvasRef));
    await flush();
    // Not measured yet: nothing to frame, the camera waits.
    expect(camera(canvasRef)).toEqual(DEFAULT);

    measuring = true;
    heldBack.splice(0).forEach(report => report());
    await waitFor(() => expect(camera(canvasRef)).not.toEqual(DEFAULT));
    expectFramed(canvasRef, imported.nodes);
  });

  it('frames an import opened into a new tab, after its nodes are measured, and only that once', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas(first, canvasRef));
    await waitFor(() => expect(camera(canvasRef).scale).toBe(1));
    const before = camera(canvasRef);

    // What App does on import: ask for the frame, then show the new tab.
    measuring = false;
    act(() => canvasRef.current!.frameWorkflow(imported.id));
    expect(camera(canvasRef)).toEqual(before);
    view.rerender(canvas(imported, canvasRef));
    await flush();
    expect(camera(canvasRef)).toEqual(before);

    measuring = true;
    heldBack.splice(0).forEach(report => report());
    await waitFor(() => expectFramed(canvasRef, imported.nodes));

    // Done: the user's own camera is not taken back by a later render.
    act(() => canvasRef.current!.setViewport({ x: 10, y: 20, scale: 0.5 }));
    view.rerender(canvas({ ...imported, nodes: [...imported.nodes] }, canvasRef));
    await flush();
    expect(camera(canvasRef)).toEqual({ x: 10, y: 20, scale: 0.5 });
  });

  it('frames the replaced content of the same tab, not the content it replaced', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas({ id: 'shared', nodes: first.nodes }, canvasRef));
    await flush();
    act(() => canvasRef.current!.setViewport(DEFAULT));

    act(() => canvasRef.current!.frameWorkflow('shared'));
    await flush();
    // The old content is measured, but it is not what was opened.
    expect(camera(canvasRef)).toEqual(DEFAULT);

    view.rerender(canvas({ id: 'shared', nodes: imported.nodes }, canvasRef));
    await waitFor(() => expectFramed(canvasRef, imported.nodes));
  });

  it('frames the replaced content also when it is asked for after the canvas shows it', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas(first, canvasRef));
    await flush();
    const before = camera(canvasRef);
    view.rerender(canvas({ ...first, nodes: imported.nodes }, canvasRef));
    await flush();
    expect(camera(canvasRef)).toEqual(before);
    act(() => canvasRef.current!.frameWorkflow('first', first.nodes));
    await waitFor(() => expectFramed(canvasRef, imported.nodes));
  });

  it('frames clear of a side panel docked over the canvas', async () => {
    const pane = new DOMRect(0, 0, PANE, PANE);
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.matches('.workflow-canvas-host') ? pane : new DOMRect();
    });
    const style = window.getComputedStyle;
    const computed = vi.spyOn(window, 'getComputedStyle').mockImplementation((element: Element, pseudo?: string | null) => {
      const value = style(element, pseudo);
      if (!(element as HTMLElement).classList?.contains('workflow-canvas-host')) return value;
      return { ...value, getPropertyValue: (name: string) => (name === '--left-panel-inset' ? '200px' : value.getPropertyValue(name)) } as CSSStyleDeclaration;
    });
    try {
      const canvasRef = createRef<WorkflowCanvasRef>();
      render(canvas(imported, canvasRef));
      await waitFor(() => expect(camera(canvasRef)).not.toEqual(DEFAULT));
      expectFramed(canvasRef, imported.nodes, 200);
    } finally {
      computed.mockRestore();
      rect.mockRestore();
    }
  });

  it('frames a tab switched to that has no saved camera, and keeps the camera of one that has', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const saved = { x: -40, y: 30, scale: 0.75 };
    const left: Array<[string, { x: number; y: number; scale: number }]> = [];
    const props = {
      savedViewport: (id: string) => (id === 'first' ? saved : null),
      onLeaveWorkflow: (id: string, viewport: { x: number; y: number; scale: number }) => { left.push([id, viewport]); },
    };
    const view = render(canvas(first, canvasRef, props));
    await flush();
    act(() => canvasRef.current!.setViewport({ x: 5, y: 6, scale: 1 }));

    view.rerender(canvas(imported, canvasRef, props));
    await waitFor(() => expectFramed(canvasRef, imported.nodes));
    expect(left).toEqual([['first', { x: 5, y: 6, scale: 1 }]]);

    view.rerender(canvas(first, canvasRef, props));
    await flush();
    expect(camera(canvasRef)).toEqual(saved);
  });

  it('frames an import even when its id has a saved camera', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas(first, canvasRef, { savedViewport: () => ({ x: 900, y: 900, scale: 1 }) }));
    await flush();

    act(() => canvasRef.current!.frameWorkflow(imported.id));
    view.rerender(canvas(imported, canvasRef, { savedViewport: () => ({ x: 900, y: 900, scale: 1 }) }));
    await waitFor(() => expectFramed(canvasRef, imported.nodes));
  });

  it('opens an empty tab at 100 % at the origin and does not move the camera for its first node', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas(imported, canvasRef));
    await waitFor(() => expect(camera(canvasRef)).not.toEqual(DEFAULT));

    view.rerender(canvas({ id: 'empty', nodes: [] }, canvasRef));
    await flush();
    expect(camera(canvasRef)).toEqual(DEFAULT);

    // An import of an empty workflow asks for a frame too; there is nothing to frame.
    act(() => canvasRef.current!.frameWorkflow('empty'));
    view.rerender(canvas({ id: 'empty', nodes: [node('far', 3000, 3000)] }, canvasRef));
    await flush();
    expect(camera(canvasRef)).not.toEqual(DEFAULT);

    act(() => canvasRef.current!.setViewport(DEFAULT));
    view.rerender(canvas({ id: 'empty', nodes: [node('far', 3000, 3000), node('next', 3400, 3000)] }, canvasRef));
    await flush();
    expect(camera(canvasRef)).toEqual(DEFAULT);
  });

  it('does not move the camera when a node is added to an open workflow', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas({ id: 'local', nodes: [] }, canvasRef));
    await flush();

    view.rerender(canvas({ id: 'local', nodes: [node('first', 3000, 3000)] }, canvasRef));
    await flush();
    expect(camera(canvasRef)).toEqual(DEFAULT);
  });

  it('drops a frame that has not landed when the camera is set on purpose', async () => {
    const canvasRef = createRef<WorkflowCanvasRef>();
    const view = render(canvas(first, canvasRef));
    await flush();

    measuring = false;
    act(() => canvasRef.current!.frameWorkflow(imported.id));
    view.rerender(canvas(imported, canvasRef));
    await flush();
    // A followed collaborator's camera, set before the nodes were measured.
    act(() => canvasRef.current!.setViewport({ x: 1, y: 2, scale: 0.8 }));
    measuring = true;
    heldBack.splice(0).forEach(report => report());
    await flush();
    expect(camera(canvasRef)).toEqual({ x: 1, y: 2, scale: 0.8 });
  });
});
