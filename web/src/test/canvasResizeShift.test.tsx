// The real canvas, its camera hook and the resize hook: what the view does when
// a panel docks beside the canvas, and that it waits while a gesture is under way.
// The zoom buttons are where the app draws them: 15 px in from the canvas's
// left, 15 px above its bottom.
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, type RefObject } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { startTitleEdit } from '../components/canvas/InlineTitle';
import { closeQuickAdd, openQuickAdd } from '../features/canvasInput/quickAdd';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { WorkflowNode } from '../types';
import { CanvasHarness, trimNode, type HarnessHandle } from './helpers/canvasHarness';

// The owner's open choice D-127, 'free' as committed unless a case sets 'hold'.
const choice = vi.hoisted(() => ({ partly: 'free' as 'free' | 'hold' }));
vi.mock('../components/canvas/hooks/panelCameraChoice', async importOriginal => ({
  ...await importOriginal<typeof import('../components/canvas/hooks/panelCameraChoice')>(),
  get PARTLY_IN_SIGHT() { return choice.partly; },
}));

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
      const rect = (left: number, top: number, width: number, height: number) =>
        ({ left, top, width, height, right: left + width, bottom: top + height, x: left, y: top }) as DOMRect;
      if (isHost(this)) return rect(host.left, host.top, host.width, host.height);
      if (this.classList.contains('react-flow__controls')) return rect(host.left + 15, host.top + host.height - 145, 26, 130);
      if (this.classList.contains('react-flow__minimap')) return rect(host.left + host.width - 215, host.top + host.height - 165, 200, 150);
      return rect(0, 0, 0, 0);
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
  choice.partly = 'free';
});

/** The canvas host takes a new place and size, as a panel docking beside it gives it. */
function moveHost(next: Partial<typeof host>) {
  Object.assign(host, next);
  const element = document.querySelector('.workflow-canvas-host')!;
  act(() => {
    for (const callback of observers.get(element) ?? []) callback([{ target: element } as ResizeObserverEntry], {} as ResizeObserver);
  });
}

const THREE = [trimNode('left', 40, 100), trimNode('middle', 600, 100), trimNode('right', 1100, 300)];

async function mount(nodes: WorkflowNode[] = THREE) {
  const ref = createRef<HarnessHandle>();
  render(<CanvasHarness ref={ref} nodes={nodes} />);
  await waitFor(() => expect(document.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  // The watcher of the canvas's size is loaded once the canvas is on screen.
  const element = document.querySelector('.workflow-canvas-host')!;
  await waitFor(() => expect(observers.get(element)?.size ?? 0).toBeGreaterThan(0));
  // The camera the tab was left at, not a fit: the nodes where the test put them.
  act(() => ref.current!.canvas!.setViewport({ x: 0, y: 0, scale: 1 }));
  await waitFor(() => expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 }));
  return ref;
}

const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
/** Where a node is drawn on the canvas, in canvas pixels (the nodes are 220 x 90). */
function onCanvas(ref: RefObject<HarnessHandle | null>, x: number, y: number) {
  const view = ref.current!.canvas!.getViewport();
  return { x: x * view.scale + view.x, y: y * view.scale + view.y };
}
// The zoom buttons' right edge on the canvas plus the room kept beside them.
const CLEAR_OF_BUTTONS = 15 + 26 + 12;

const select = (id: string) => fireEvent.click(document.querySelector(`.react-flow__node[data-id="${id}"]`)!);

describe('a panel docking beside the canvas', () => {
  it('moves nothing on the screen when nothing is selected and every node stays whole', async () => {
    const ref = await mount();
    moveHost({ width: 1340 });
    await new Promise(resolve => requestAnimationFrame(resolve));
    expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 });
  });

  it('leaves the view where it is when no pan can bring back the node the panel cuts', async () => {
    const ref = await mount();
    moveHost({ width: 1016 });
    // The node at 1100 would end at 1320 of 1016; the node at 40 leaves 28 px before it comes within 12 px
    // of the edge, which would leave it cut all the same.
    await nextFrame();
    expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 });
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

  it('keeps the graph in place when a panel docks on the left and no pan can bring back the node it cuts', async () => {
    const ref = await mount();
    moveHost({ left: 404, width: 1036 });
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).not.toBe(0));
    const { x } = ref.current!.canvas!.getViewport();
    // In place, x = -340, cuts the node at 40 by 300 px; the node at 1100
    // ends at 980 of 1036 and leaves 44 px, which would not bring it back.
    expect(x).toBe(-340);
    expect(1100 + 220 + x).toBe(980);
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

describe('the overlays, the frames and the open choice when a panel docks', () => {
  it('J1: a node brought back from under a left panel ends beside the zoom buttons, at the same scale', async () => {
    // In the zoom buttons' row (679 to 809), clear of them before; under the dock it would start at -40.
    const ref = await mount([trimNode('low', 300, 700), trimNode('top', 700, 100)]);
    moveHost({ left: 404, width: 1036 });
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).not.toBe(0));
    expect(onCanvas(ref, 300, 700).x).toBeGreaterThanOrEqual(CLEAR_OF_BUTTONS);
    expect(ref.current!.canvas!.getViewport().scale).toBe(1);
    expect(ref.current!.canvas!.getViewport().y).toBe(0);
  });

  it('J2: a frame\'s title band in sight limits the pan: one that would cut it is not made', async () => {
    const frame = trimNode('frame', 5, 500, { type: 'group', ui: { title: 'Summary', width: 400, height: 200 } });
    // The node at 800 ends at 1020 of 1016: 16 px would bring it back, but the band starts 5 px in.
    const ref = await mount([frame, trimNode('a', 400, 100), trimNode('b', 800, 300)]);
    moveHost({ width: 1016 });
    await nextFrame();
    await nextFrame();
    expect(ref.current!.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 1 });
    // Without the frame the same pan is made.
    cleanup();
    observers.clear();
    Object.assign(host, { left: 64, top: 76, width: 1376, height: 824 });
    const bare = await mount([trimNode('a', 400, 100), trimNode('b', 800, 300)]);
    moveHost({ width: 1016 });
    await waitFor(() => expect(bare.current!.canvas!.getViewport()).toEqual({ x: -16, y: 0, scale: 1 }));
  });

  it('J4: with the choice \'hold\', a node cut at the right before a left dock is not pushed further out', async () => {
    const nodes = [trimNode('left', 40, 100), trimNode('middle', 600, 100), trimNode('cut', 1250, 300)];
    choice.partly = 'hold';
    const ref = await mount(nodes);
    moveHost({ left: 404, width: 1036 });
    await waitFor(() => expect(ref.current!.canvas!.getViewport().x).not.toBe(0));
    await nextFrame();
    expect(ref.current!.canvas!.getViewport()).toEqual({ x: -340, y: 0, scale: 1 });
    // Under 'free' the node at 40 is brought back and the cut one goes further out.
    cleanup();
    observers.clear();
    choice.partly = 'free';
    Object.assign(host, { left: 64, top: 76, width: 1376, height: 824 });
    const free = await mount(nodes);
    moveHost({ left: 404, width: 1036 });
    await waitFor(() => expect(free.current!.canvas!.getViewport().x).toBe(-340 + 312));
  });

  /** A minimap in the canvas, shown or folded away as the shell folds it. */
  function addMinimap(folded: boolean) {
    const minimap = document.createElement('div');
    minimap.className = 'react-flow__panel react-flow__minimap';
    if (folded) minimap.style.visibility = 'hidden';
    document.querySelector('.workflow-canvas-host')!.append(minimap);
  }

  it('J5: the minimap, shown or folded, is no limit when a panel docks: it gives way itself', async () => {
    // Clear of the minimap before; after a right dock its box (801 to 1001, 659 to 809) lies on the node.
    const nodes = [trimNode('low', 700, 600)];
    const view = async (minimap: 'none' | 'folded' | 'shown') => {
      cleanup();
      observers.clear();
      Object.assign(host, { left: 64, top: 76, width: 1376, height: 824 });
      const ref = await mount(nodes);
      if (minimap !== 'none') addMinimap(minimap === 'folded');
      moveHost({ width: 1016 });
      await nextFrame();
      await nextFrame();
      return ref.current!.canvas!.getViewport();
    };
    expect(await view('none')).toEqual({ x: 0, y: 0, scale: 1 });
    expect(await view('folded')).toEqual({ x: 0, y: 0, scale: 1 });
    expect(await view('shown')).toEqual({ x: 0, y: 0, scale: 1 });
  });
});
