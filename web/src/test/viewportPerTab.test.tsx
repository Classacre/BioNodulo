import { act, render, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { useViewportPerTab, VIEWPORT_SAVE_DELAY_MS, ViewportWriter } from '../features/viewport/useViewportPerTab';
import { WorkflowDocuments } from '../features/workflow/documents';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, WorkflowNode } from '../types';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

vi.mock('../components/canvas/NodeWidgets', () => ({ default: () => null }));

const { default: WorkflowCanvas } = await import('../components/canvas/WorkflowCanvas');

const VIEWPORT_STORE_KEY = 'bionodulo.viewport.byWorkflow';

describe('the camera kept per tab', () => {
  beforeEach(() => localStorage.removeItem(VIEWPORT_STORE_KEY));
  afterEach(() => vi.useRealTimers());

  it('is written once the view rests for 300 ms, at once when the tab is left, and survives a reload', () => {
    vi.useFakeTimers();
    const documents = new WorkflowDocuments();
    const writer = new ViewportWriter(documents);
    writer.note('a', { x: 1, y: 2, scale: 1 });
    writer.note('a', { x: 5, y: 6, scale: 0.5 });
    vi.advanceTimersByTime(VIEWPORT_SAVE_DELAY_MS - 1);
    expect(documents.viewport('a')).toBeNull();
    vi.advanceTimersByTime(1);
    expect(documents.viewport('a')).toEqual({ x: 5, y: 6, scale: 0.5 });

    writer.note('b', { x: 7, y: 8, scale: 2 });
    writer.write('b', { x: 9, y: 9, scale: 1 });
    vi.advanceTimersByTime(VIEWPORT_SAVE_DELAY_MS);
    expect(documents.viewport('b')).toEqual({ x: 9, y: 9, scale: 1 });

    // Another page (a reload) reads what was stored.
    expect(new WorkflowDocuments().viewport('a')).toEqual({ x: 5, y: 6, scale: 0.5 });
  });

  it('follows a draft that got its cloud row: the camera is the row\'s, also one written after the swap', () => {
    const documents = new WorkflowDocuments();
    const writer = new ViewportWriter(documents);
    documents.setViewport('draft-1', { x: 3, y: 4, scale: 0.75 });
    writer.note('draft-1', { x: 30, y: 40, scale: 0.75 });
    documents.rename('draft-1', 'row-1');
    expect(documents.viewport('row-1')).toEqual({ x: 3, y: 4, scale: 0.75 });
    expect(documents.viewport('draft-1')).toBeNull();
    writer.flush();
    expect(documents.viewport('row-1')).toEqual({ x: 30, y: 40, scale: 0.75 });
  });

  it('is written when the page goes away or the documents are flushed, through the hook', () => {
    const documents = new WorkflowDocuments();
    const { result, unmount } = renderHook(() => useViewportPerTab(documents));
    result.current.onViewportChange('a', { x: 1, y: 1, scale: 1 });
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    expect(documents.viewport('a')).toEqual({ x: 1, y: 1, scale: 1 });
    result.current.onViewportChange('a', { x: 2, y: 2, scale: 1 });
    documents.flush();
    expect(result.current.savedViewport('a')).toEqual({ x: 2, y: 2, scale: 1 });
    result.current.onViewportChange('a', { x: 3, y: 3, scale: 1 });
    unmount();
    expect(documents.viewport('a')).toEqual({ x: 3, y: 3, scale: 1 });
  });
});

// The canvas: jsdom has no layout, so React Flow is given sizes for its pane
// and nodes, and its ResizeObserver reports as soon as it observes.
const objectInfo: ObjectInfo = {
  trim: {
    id: 'trim', display_name: 'Trim', category: 'trimming',
    input_types: { required: { reads: { type: 'FASTQ' } } },
    return_names: ['trimmed'], return_types: ['FASTQ'],
  },
};
const PANE = 500;
const node = (id: string, x: number, y: number): WorkflowNode => ({ id, type: 'trim', position: [x, y], params: {} });
const far = [node('a', 2000, 1500), node('b', 2380, 1500)];

const offsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
const offsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
const ResizeObserverBefore = globalThis.ResizeObserver;
function offsetSize(element: HTMLElement, nodeSize: number): number {
  if (element.classList.contains('react-flow__node')) return nodeSize;
  return element.classList.contains('react-flow__renderer') ? PANE : 0;
}
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', { configurable: true, get(this: HTMLElement) { return offsetSize(this, 220); } });
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', { configurable: true, get(this: HTMLElement) { return offsetSize(this, 90); } });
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

const noop = () => {};
function canvas(id: string, nodes: WorkflowNode[], ref: React.Ref<WorkflowCanvasRef>, extra: {
  savedViewport?: (id: string) => { x: number; y: number; scale: number } | null;
  onViewportChange?: (id: string, viewport: { x: number; y: number; scale: number }) => void;
} = {}) {
  return <WorkflowCanvas ref={ref} nodes={nodes} edges={[]} objectInfo={objectInfo} workflowId={id} workflowName={id}
    onNodesChange={noop} onEdgesChange={noop} onPushHistory={noop} snapToGrid={false} showMinimap={false} {...extra} />;
}
const flush = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

describe('the canvas with a camera kept per tab', () => {
  beforeEach(() => getDefaultStore().set(resetSubgraphNavAtom));

  it('opens a tab with a stored camera at exactly that camera after a reload, without a fit', async () => {
    const ref = createRef<WorkflowCanvasRef>();
    const stored = { x: -120, y: 40, scale: 0.6 };
    render(canvas('kept', far, ref, { savedViewport: id => (id === 'kept' ? stored : null) }));
    await flush();
    await flush();
    expect(ref.current!.getViewport()).toEqual(stored);
  });

  it('fits a tab with nodes only when it has no stored camera', async () => {
    const ref = createRef<WorkflowCanvasRef>();
    render(canvas('new', far, ref, { savedViewport: () => null }));
    await waitFor(() => expect(ref.current!.getViewport()).not.toEqual({ x: 0, y: 0, scale: 1 }));
    const { x, scale } = ref.current!.getViewport();
    expect(scale).toBeLessThanOrEqual(1);
    // Framed: the far-away nodes are in the pane.
    expect(x + 2000 * scale).toBeGreaterThanOrEqual(0);
    expect(x + (2380 + 220) * scale).toBeLessThanOrEqual(PANE);
  });

  it('says where the view of a tab came to rest', async () => {
    const ref = createRef<WorkflowCanvasRef>();
    const rested: Array<[string, { x: number; y: number; scale: number }]> = [];
    render(canvas('moved', [], ref, { onViewportChange: (id, viewport) => { rested.push([id, viewport]); } }));
    await flush();
    act(() => ref.current!.setViewport({ x: 12, y: 34, scale: 0.8 }));
    await waitFor(() => expect(rested.at(-1)).toEqual(['moved', { x: 12, y: 34, scale: 0.8 }]));
  });
});
