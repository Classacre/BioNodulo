// The watcher that tells the overlay rule what the canvas holds, in the DOM
// shape React Flow draws: the host, the pane, the viewport (moved by its
// transform), the nodes' layer and the nodes, with the minimap and the zoom
// buttons in the corners and the status island outside the host.
import { waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { watchCanvasOverlays, type OverlaysWatch } from '../components/canvas/hooks/canvasOverlaysWatch';
import { canvasOverlaysAtom } from '../features/layout/canvasOverlays';
import { minimapBox } from '../features/layout/canvasOverlayRule';
import type { Box } from '../utils/cameraPolicy';

const store = getDefaultStore();
const CANVAS = { width: 1016, height: 824 };
const MINIMAP = { width: 200, height: 150 };
const corner = (place: 'bottom' | 'top') => minimapBox({ ...CANVAS, insetRight: 0, size: MINIMAP }, place);
const box = (x: number, y: number, width = 220, height = 120): Box => ({ x, y, width, height });

const rect = ({ x, y, width, height }: Box) => ({
  left: x, top: y, width, height, right: x + width, bottom: y + height, x, y, toJSON: () => ({}),
}) as DOMRect;
// jsdom lays nothing out: an element is where the test puts it.
function place(element: HTMLElement, at: Box) {
  element.getBoundingClientRect = () => rect(at);
}

// A stand-in for ResizeObserver whose callback the test fires.
class TestResizeObserver {
  static made: TestResizeObserver[] = [];
  readonly targets = new Set<Element>();
  constructor(private readonly callback: ResizeObserverCallback) { TestResizeObserver.made.push(this); }
  observe(target: Element) { this.targets.add(target); }
  unobserve(target: Element) { this.targets.delete(target); }
  disconnect() { this.targets.clear(); }
  static fire(target: Element) {
    for (const observer of TestResizeObserver.made) {
      if (observer.targets.has(target)) observer.callback([{ target } as ResizeObserverEntry], observer as unknown as ResizeObserver);
    }
  }
}

let watch: OverlaysWatch | null = null;
let host: HTMLDivElement;
let pane: HTMLDivElement;
let viewport: HTMLDivElement;
let layer: HTMLDivElement;
let island: HTMLDivElement;

/** A node drawn where its style puts it (translate and size), as React Flow moves it. */
function addNode(id: string, at: Box): HTMLDivElement {
  const node = document.createElement('div');
  node.className = 'react-flow__node';
  node.dataset.id = id;
  node.style.transform = `translate(${at.x}px, ${at.y}px)`;
  node.style.width = `${at.width}px`;
  node.style.height = `${at.height}px`;
  node.getBoundingClientRect = () => {
    const match = node.style.transform.match(/translate\((-?[\d.]+)px, (-?[\d.]+)px\)/);
    return rect({ x: Number(match?.[1] ?? 0), y: Number(match?.[2] ?? 0), width: parseFloat(node.style.width), height: parseFloat(node.style.height) });
  };
  const header = document.createElement('div');
  header.className = 'bio-node-header';
  node.append(header);
  layer.append(node);
  return node;
}

function canvasWith(nodes: Record<string, Box>) {
  host = document.createElement('div');
  host.className = 'workflow-canvas-host';
  place(host, box(0, 0, CANVAS.width, CANVAS.height));
  Object.defineProperty(host, 'clientWidth', { value: CANVAS.width, configurable: true });
  Object.defineProperty(host, 'clientHeight', { value: CANVAS.height, configurable: true });
  pane = document.createElement('div');
  pane.className = 'react-flow__pane';
  viewport = document.createElement('div');
  viewport.className = 'react-flow__viewport';
  viewport.style.transform = 'translate(0px, 0px) scale(1)';
  layer = document.createElement('div');
  layer.className = 'react-flow__nodes';
  viewport.append(layer);
  pane.append(viewport);
  host.append(pane);
  for (const [id, at] of Object.entries(nodes)) addNode(id, at);
  const minimap = document.createElement('div');
  minimap.className = 'react-flow__panel react-flow__minimap';
  place(minimap, corner('bottom'));
  const controls = document.createElement('div');
  controls.className = 'react-flow__panel react-flow__controls';
  place(controls, box(15, 700, 26, 109));
  host.append(minimap, controls);
  document.body.append(host);
  island = document.createElement('div');
  island.className = 'island island-min';
  place(island, box(440, 780, 136, 30));
  document.body.append(island);
}

const start = (selected: readonly string[] = []) => { watch = watchCanvasOverlays(host, () => selected); };
const frames = (count = 3) => new Promise<void>(resolve => {
  const next = (left: number) => (left === 0 ? resolve() : requestAnimationFrame(() => next(left - 1)));
  next(count);
});
const press = (target: Element, type: 'pointerdown' | 'pointerup') => target.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0 }));
/** The canvas changes size (a panel, the console): the minimap keeps off every node until the person moves the view. */
const canvasChanged = () => {
  Object.defineProperty(host, 'clientWidth', { value: CANVAS.width - 1, configurable: true });
  TestResizeObserver.fire(host);
};
const minimap = () => store.get(canvasOverlaysAtom).minimap;

beforeEach(() => {
  TestResizeObserver.made = [];
  vi.stubGlobal('ResizeObserver', TestResizeObserver);
});
afterEach(() => {
  watch?.stop();
  watch = null;
  host?.remove();
  island?.remove();
  vi.unstubAllGlobals();
});

// Nodes under both corners of the minimap.
const underBoth = { under: box(corner('bottom').x - 20, corner('bottom').y - 40), top: box(corner('top').x - 20, 20) };

describe('the hold after the canvas changed', () => {
  async function folded() {
    canvasWith(underBoth);
    start();
    await frames();
    expect(minimap(), 'nodes the person put under both corners').toBe('bottom');
    canvasChanged();
    await waitFor(() => expect(minimap()).toBe('folded'));
  }

  it('is not ended by a press on a node or its header', async () => {
    await folded();
    const header = host.querySelector('.bio-node-header')!;
    press(header, 'pointerdown');
    press(header, 'pointerup');
    host.dispatchEvent(new FocusEvent('focusin'));
    await frames();
    expect(minimap()).toBe('folded');
  });

  it('is not ended by a click on the empty pane that does not move the view', async () => {
    await folded();
    press(pane, 'pointerdown');
    press(pane, 'pointerup');
    host.dispatchEvent(new FocusEvent('focusin'));
    await frames();
    expect(minimap()).toBe('folded');
  });

  it('is ended by a press on the empty pane that moves the view', async () => {
    await folded();
    press(pane, 'pointerdown');
    viewport.style.transform = 'translate(-40px, 0px) scale(1)';
    press(pane, 'pointerup');
    // The view comes to rest (useCanvasOverlays asks the rule again then).
    watch!.schedule();
    await waitFor(() => expect(minimap()).toBe('bottom'));
  });

  it('is ended by a wheel', async () => {
    await folded();
    host.querySelector('.react-flow__node')!.dispatchEvent(new WheelEvent('wheel', { bubbles: true }));
    host.dispatchEvent(new FocusEvent('focusin'));
    await waitFor(() => expect(minimap()).toBe('bottom'));
  });
});

describe('the rule is asked again when the nodes change', () => {
  const underBottom = box(corner('bottom').x + 20, corner('bottom').y - 40);

  it('when a node is added under the minimap, with no other event', async () => {
    canvasWith({ far: box(100, 100) });
    start();
    await frames();
    expect(minimap()).toBe('bottom');
    addNode('added', underBottom);
    await waitFor(() => expect(minimap()).toBe('top'));
  });

  it('when a node is moved under the minimap (a guest, Arrange), with no other event', async () => {
    canvasWith({ moved: box(100, 100) });
    start();
    await frames();
    expect(minimap()).toBe('bottom');
    host.querySelector<HTMLElement>('.react-flow__node')!.style.transform = `translate(${underBottom.x}px, ${underBottom.y}px)`;
    await waitFor(() => expect(minimap()).toBe('top'));
  });

  it('when a node grows under the resting pill: the pill slides aside', async () => {
    canvasWith({ result: box(420, 600, 200, 100) });
    start();
    await frames();
    expect(store.get(canvasOverlaysAtom).islandShift).toBe(0);
    const node = host.querySelector<HTMLElement>('.react-flow__node')!;
    node.style.height = '220px';
    TestResizeObserver.fire(node);
    await waitFor(() => expect(store.get(canvasOverlaysAtom).islandShift).not.toBe(0));
    // Its right edge 8 px left of the node.
    expect(440 + store.get(canvasOverlaysAtom).islandShift + 136).toBe(420 - 8);
  });

  it('leaves the shift as it was while a message has the island open', async () => {
    canvasWith({ result: box(420, 600, 200, 100) });
    island.className = 'island island-peek';
    start();
    await frames();
    const node = host.querySelector<HTMLElement>('.react-flow__node')!;
    node.style.height = '220px';
    TestResizeObserver.fire(node);
    await frames();
    expect(store.get(canvasOverlaysAtom).islandShift).toBe(0);
  });

  it('changes nothing while the view moves with no pointer down (a wheel zoom on a culled canvas), and catches up when it comes to rest', async () => {
    canvasWith({ far: box(100, 100) });
    start();
    await frames();
    expect(minimap()).toBe('bottom');
    viewport.style.transform = 'translate(-40px, -20px) scale(1.1)';
    addNode('culled-in', underBottom);
    await frames(3);
    expect(minimap()).toBe('bottom');
    // The view comes to rest (useCanvasOverlays asks the rule again then).
    watch!.schedule();
    await waitFor(() => expect(minimap()).toBe('top'));
  });

  it('changes nothing while a pointer is down, and catches up when it is let go', async () => {
    canvasWith({ far: box(100, 100) });
    start();
    await frames();
    press(pane, 'pointerdown');
    addNode('added', underBottom);
    await frames(4);
    expect(minimap()).toBe('bottom');
    press(pane, 'pointerup');
    await waitFor(() => expect(minimap()).toBe('top'));
  });
});
