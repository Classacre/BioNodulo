// The real canvas, its camera hook and the resize hook: what the view does when
// a panel docks beside the canvas, and that it waits while a gesture is under way.
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { startTitleEdit } from '../components/canvas/InlineTitle';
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

beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(resetSubgraphNavAtom);
  Object.assign(host, { left: 64, top: 76, width: 1376, height: 824 });
  setSetting('bionodulo.viewportLocked', false);
});
afterEach(() => {
  cleanup();
  closeQuickAdd();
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

async function mount() {
  const ref = createRef<HarnessHandle>();
  render(<CanvasHarness ref={ref} nodes={[trimNode('left', 40, 100), trimNode('middle', 600, 100), trimNode('right', 1100, 300)]} />);
  await waitFor(() => expect(document.querySelectorAll('.react-flow__node')).toHaveLength(3));
  // The watcher of the canvas's size is loaded once the canvas is on screen.
  const element = document.querySelector('.workflow-canvas-host')!;
  await waitFor(() => expect(observers.get(element)?.size ?? 0).toBeGreaterThan(0));
  // The camera the tab was left at, not a fit: the nodes where the test put them.
  act(() => ref.current!.canvas!.setViewport({ x: 0, y: 0, scale: 1 }));
  await waitFor(() => expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 }));
  return ref;
}

const select = (id: string) => fireEvent.click(document.querySelector(`.react-flow__node[data-id="${id}"]`)!);

describe('a panel docking beside the canvas', () => {
  it('moves nothing on the screen when nothing is selected and every node stays whole', async () => {
    const ref = await mount();
    moveHost({ width: 1340 });
    await new Promise(resolve => requestAnimationFrame(resolve));
    expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 });
  });

  it('moves a node it would cut back in, as far as the nodes on the other side leave room', async () => {
    const ref = await mount();
    moveHost({ width: 1016 });
    // The node at 1100 would end at 1320 of 1016; the node at 40 leaves 28 px before it comes within 12 px of the edge.
    await waitFor(() => expect(ref.current!.canvas!.getViewport()).toEqual({ x: -28, y: 0, scale: 1 }));
  });

  it('brings the selected node back beside the panel by the least pan, at the same zoom', async () => {
    const ref = await mount();
    select('right');
    moveHost({ width: 1016 });
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).toBeLessThan(0));
    const { x, y, scale } = ref.current!.canvas!.getViewport();
    expect(scale).toBe(1);
    expect(y).toBe(0);
    expect(1100 + 220 + x).toBeLessThanOrEqual(1016);
    // Not centred: the node stays near the edge it was beside.
    expect(1100 + 220 + x).toBeGreaterThan(900);
  });

  it('keeps the graph in place when a panel docks on the left, and brings back the node it would cut', async () => {
    const ref = await mount();
    moveHost({ left: 404, width: 1036 });
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).not.toBe(0));
    const { x } = ref.current!.canvas!.getViewport();
    // In place would be x = -340, which cuts the node at 40 by 300 px; the
    // view moves right by the room the node at 1100 leaves (it ends at 980 of
    // 1036 and may come within 12 px of the edge).
    expect(x).toBe(-340 + 44);
    expect(1100 + 220 + x).toBe(1036 - 12);
  });

  it('leaves a locked view alone', async () => {
    const ref = await mount();
    setSetting('bionodulo.viewportLocked', true);
    select('right');
    moveHost({ width: 1016 });
    await new Promise(resolve => requestAnimationFrame(resolve));
    expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 });
  });
});

describe('a gesture under way holds the move until it ends', () => {
  it('while a title is typed in, then once the field is left', async () => {
    const ref = await mount();
    select('right');
    act(() => startTitleEdit('right'));
    const field = await waitFor(() => {
      const input = document.querySelector<HTMLInputElement>('.react-flow__node[data-id="right"] .bio-title-input');
      expect(input).not.toBeNull();
      return input!;
    });
    act(() => field.focus());
    moveHost({ width: 1016 });
    await new Promise(resolve => requestAnimationFrame(resolve));
    expect(ref.current!.canvas!.getViewport().x, 'not while typing').toBe(0);
    act(() => { fireEvent.keyDown(field, { key: 'Escape' }); });
    act(() => { field.blur(); });
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).toBeLessThan(0));
    expect(1100 + 220 + ref.current!.canvas!.getViewport().x).toBeLessThanOrEqual(1016);
  });

  it('while a Quick Add a released link opened is open, which the move then does not close', async () => {
    const ref = await mount();
    select('right');
    act(() => openQuickAdd({ flow: { x: 300, y: 300 }, screen: { x: 400, y: 400 } }));
    moveHost({ width: 1016 });
    await new Promise(resolve => requestAnimationFrame(resolve));
    expect(ref.current!.canvas!.getViewport().x).toBe(0);
    expect(document.querySelector('.quick-add')).not.toBeNull();
    act(() => closeQuickAdd());
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).toBeLessThan(0));
  });
});
