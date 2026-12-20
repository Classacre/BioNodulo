// The status island grows and shrinks with messages without the canvas
// changing. A panel that opens afterwards must be judged with the island as it
// is now on both sides of the change, so a message alone never moves the view.
import { act, cleanup, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { closeQuickAdd, openQuickAdd } from '../features/canvasInput/quickAdd';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import { CanvasHarness, trimNode, type HarnessHandle } from './helpers/canvasHarness';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

// jsdom has no layout: the canvas host gets the rectangle a test gives it, React
// Flow's pane and nodes a size, and a ResizeObserver a test can fire.
const host = { left: 64, top: 76, width: 1376, height: 824 };
// The island sits 14 px above the canvas bottom; its height is the pill alone (28) or with a message peeking (130).
const island = { height: 28 };
const PILL = 28;
const PEEK = 130;
const observers = new Map<Element, Set<ResizeObserverCallback>>();
const saved: Record<string, PropertyDescriptor | undefined> = {};
const isHost = (element: Element) => element.classList.contains('workflow-canvas-host');

beforeAll(() => {
  for (const name of ['offsetWidth', 'offsetHeight', 'clientWidth', 'clientHeight'] as const) {
    saved[name] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, name);
  }
  saved.rect = Object.getOwnPropertyDescriptor(Element.prototype, 'getBoundingClientRect');
  const size = (element: HTMLElement, axis: 'width' | 'height') => {
    if (element.classList.contains('react-flow__node')) return axis === 'width' ? 220 : 90;
    if (element.classList.contains('react-flow__renderer') || isHost(element)) return host[axis];
    return 0;
  };
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', { configurable: true, get(this: HTMLElement) { return size(this, 'width'); } });
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', { configurable: true, get(this: HTMLElement) { return size(this, 'height'); } });
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get(this: HTMLElement) { return isHost(this) ? host.width : 0; } });
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get(this: HTMLElement) { return isHost(this) ? host.height : 0; } });
  Object.defineProperty(Element.prototype, 'getBoundingClientRect', {
    configurable: true,
    value(this: Element) {
      if (this.classList.contains('island')) {
        const width = 300;
        const left = host.left + host.width / 2 - width / 2;
        const bottom = host.top + host.height - 14;
        const top = bottom - island.height;
        return { left, top, width, height: island.height, right: left + width, bottom, x: left, y: top } as DOMRect;
      }
      if (!isHost(this)) return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 } as DOMRect;
      return { ...host, right: host.left + host.width, bottom: host.top + host.height, x: host.left, y: host.top } as DOMRect;
    },
  });
  globalThis.ResizeObserver = class {
    constructor(private readonly callback: ResizeObserverCallback) {}
    observe(target: Element) {
      if (!observers.has(target)) observers.set(target, new Set());
      observers.get(target)!.add(this.callback);
      queueMicrotask(() => act(() => this.callback([{ target } as ResizeObserverEntry], this as unknown as ResizeObserver)));
    }
    unobserve() {}
    disconnect() { for (const callbacks of observers.values()) callbacks.delete(this.callback); }
  } as unknown as typeof ResizeObserver;
});
afterAll(() => {
  for (const name of ['offsetWidth', 'offsetHeight', 'clientWidth', 'clientHeight'] as const) {
    if (saved[name]) Object.defineProperty(HTMLElement.prototype, name, saved[name]!);
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
  }
  if (saved.rect) Object.defineProperty(Element.prototype, 'getBoundingClientRect', saved.rect);
});

let islandElement: HTMLElement;
beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(resetSubgraphNavAtom);
  Object.assign(host, { left: 64, top: 76, width: 1376, height: 824 });
  island.height = PILL;
  islandElement = document.createElement('div');
  islandElement.className = 'island island-min';
  document.body.appendChild(islandElement);
  setSetting('bionodulo.viewportLocked', false);
});
afterEach(() => {
  cleanup();
  closeQuickAdd();
  islandElement.remove();
  observers.clear();
});

/** The canvas host takes a new place and size, as a panel docking beside it gives it. */
function moveHost(next: Partial<typeof host>) {
  Object.assign(host, next);
  const element = document.querySelector('.workflow-canvas-host')!;
  act(() => {
    for (const callback of observers.get(element) ?? []) callback([{ target: element } as ResizeObserverEntry], {} as ResizeObserver);
  });
}

/** A node high on the canvas and one low at the left, far from the island in the middle. */
const sceneNodes = () => [trimNode('top', 40, 100), trimNode('low', 40, 650)];

async function mount(nodes = sceneNodes()) {
  const ref = createRef<HarnessHandle>();
  render(<CanvasHarness ref={ref} nodes={nodes} />);
  await waitFor(() => expect(document.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  // Both watchers of the canvas (its size, and what lies over it) are loaded lazily.
  const element = document.querySelector('.workflow-canvas-host')!;
  await waitFor(() => expect(observers.get(element)?.size ?? 0).toBeGreaterThan(1));
  await new Promise(resolve => setTimeout(resolve, 50));
  act(() => ref.current!.canvas!.setViewport({ x: 0, y: 0, scale: 1 }));
  await waitFor(() => expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 }));
  return ref;
}

async function frame() {
  await new Promise(resolve => requestAnimationFrame(resolve));
}
async function settle() {
  await frame();
  await frame();
  await new Promise(resolve => setTimeout(resolve, 300));
}

const stays = { x: 0, y: 0, scale: 1 };
const quickAdd = () => act(() => openQuickAdd({ flow: { x: 300, y: 300 }, screen: { x: 400, y: 400 } }));

describe('a message opened the status island, then a panel opens', () => {
  it('A: the Runs dock does not move the graph', async () => {
    const ref = await mount();
    island.height = PEEK;
    moveHost({ width: 1340 });
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });

  it('E: nor does it move when the dock closes again', async () => {
    const ref = await mount();
    island.height = PEEK;
    moveHost({ width: 1340 });
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
    moveHost({ width: 1376 });
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });

  it('C: the same as when the island had grown before the last canvas change', async () => {
    island.height = PEEK;
    const ref = await mount();
    moveHost({ width: 1340 });
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });

  it('D: the same as with no message at all', async () => {
    const ref = await mount();
    moveHost({ width: 1340 });
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });

  it('M: a message alone never moves the view', async () => {
    const ref = await mount();
    island.height = PEEK;
    // The observer fires with nothing of the canvas changed.
    moveHost({});
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });
});

describe('the move is held while a gesture is under way', () => {
  it('H: an island that grew during the gesture moves nothing at its end', async () => {
    const ref = await mount();
    quickAdd();
    moveHost({ width: 1340 });
    await frame();
    expect(ref.current!.canvas!.getViewport(), 'held').toEqual(stays);
    island.height = PEEK;
    act(() => closeQuickAdd());
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });

  it('H2: nor when a second change came during the same gesture, with the island grown between', async () => {
    const ref = await mount();
    quickAdd();
    moveHost({ width: 1340 });
    await frame();
    expect(ref.current!.canvas!.getViewport(), 'held').toEqual(stays);
    island.height = PEEK;
    moveHost({ width: 1304 });
    await frame();
    expect(ref.current!.canvas!.getViewport(), 'held').toEqual(stays);
    act(() => closeQuickAdd());
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(stays);
  });
});

describe('a message closed the status island, then the console opens', () => {
  // The low node ends at 740; the canvas is 624 high with 54 px of pill and a 12 px margin, so
  // 182 px must come back, which the top node, at 300, leaves room for.
  const brought = { x: 0, y: -182, scale: 1 };
  const roomAbove = () => [trimNode('top', 40, 300), trimNode('low', 40, 650)];

  it('R: the node that was wholly in sight just before is brought back', async () => {
    island.height = PEEK;
    const ref = await mount(roomAbove());
    island.height = PILL;
    moveHost({ height: 624 });
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(brought);
  });

  it('HR: the same after a gesture held the move', async () => {
    island.height = PEEK;
    const ref = await mount(roomAbove());
    quickAdd();
    moveHost({ height: 624 });
    await frame();
    expect(ref.current!.canvas!.getViewport(), 'held').toEqual(stays);
    island.height = PILL;
    act(() => closeQuickAdd());
    await settle();
    expect(ref.current!.canvas!.getViewport()).toEqual(brought);
  });
});
