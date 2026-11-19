import { act } from '@testing-library/react';
import { forwardRef, useImperativeHandle, useRef, useState } from 'react';
import { afterAll, beforeAll, vi } from 'vitest';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import WorkflowCanvas from '../../components/canvas/WorkflowCanvas';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';

/**
 * jsdom has no layout. React Flow measures its pane and each node through a
 * ResizeObserver and the element's offset size; give the pane and every node a
 * size and make the observer report as soon as it observes, so nodes get
 * measurements and handle bounds the way they do in a browser. Call at the top
 * of a test file.
 */
export function measureCanvasInTests(nodeSize = { width: 220, height: 90 }, paneSize = 800): void {
  const offsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
  const offsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
  const ResizeObserverBefore = globalThis.ResizeObserver;
  const sizeOf = (element: HTMLElement, node: number) => {
    if (element.classList.contains('react-flow__node')) return node;
    return element.classList.contains('react-flow__renderer') ? paneSize : 0;
  };
  beforeAll(() => {
    Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
      configurable: true,
      get(this: HTMLElement) { return sizeOf(this, nodeSize.width); },
    });
    Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
      configurable: true,
      get(this: HTMLElement) { return sizeOf(this, nodeSize.height); },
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
}

export const trimInfo: ObjectInfo = {
  trim: {
    id: 'trim', display_name: 'Trim', category: 'trimming',
    input_types: { required: { reads: { type: 'FASTQ' } } },
    return_names: ['trimmed'], return_types: ['FASTQ'],
  },
};

export function trimNode(id: string, x: number, y: number, extra: Partial<WorkflowNode> = {}): WorkflowNode {
  return { id, type: 'trim', position: [x, y], params: {}, ...extra };
}

export function link(from: string, to: string): WorkflowEdge {
  return { id: `${from}->${to}`, from: { node: from, output: 'trimmed' }, to: { node: to, input: 'reads' } };
}

/** What the harness holds: the workflow as the app would have it after each edit, and the undo steps. */
export interface HarnessHandle {
  canvas: WorkflowCanvasRef | null;
  nodes: () => WorkflowNode[];
  edges: () => WorkflowEdge[];
  historySteps: () => number;
}

/**
 * The canvas inside a stand-in for the app: edits the canvas hands up become
 * the workflow it is rendered with, and each history push is counted.
 */
export const CanvasHarness = forwardRef<HarnessHandle, { nodes: WorkflowNode[]; edges?: WorkflowEdge[]; objectInfo?: ObjectInfo }>(
  function CanvasHarness({ nodes: initialNodes, edges: initialEdges = [], objectInfo = trimInfo }, ref) {
    const [nodes, setNodes] = useState(initialNodes);
    const [edges, setEdges] = useState(initialEdges);
    const latest = useRef({ nodes: initialNodes, edges: initialEdges });
    // Like the app's history, a push with no change since the last one adds no step.
    const steps = useRef(0);
    const pending = useRef(false);
    const canvasRef = useRef<WorkflowCanvasRef>(null);
    const [onPushHistory] = useState(() => vi.fn(() => {
      if (pending.current) steps.current += 1;
      pending.current = false;
    }));
    useImperativeHandle(ref, () => ({
      get canvas() { return canvasRef.current; },
      nodes: () => latest.current.nodes,
      edges: () => latest.current.edges,
      historySteps: () => steps.current,
    }), []);
    return (
      <WorkflowCanvas
        ref={canvasRef}
        nodes={nodes}
        edges={edges}
        objectInfo={objectInfo}
        workflowId="harness"
        workflowName="Harness"
        onNodesChange={next => { latest.current.nodes = next; pending.current = true; setNodes(next); }}
        onEdgesChange={next => { latest.current.edges = next; pending.current = true; setEdges(next); }}
        onPushHistory={onPushHistory}
        onExecuteSelected={vi.fn()}
        snapToGrid={false}
        showMinimap={false}
      />
    );
  },
);
