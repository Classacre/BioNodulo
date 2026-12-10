// What lies over the canvas gives way: the rule (features/layout/canvasOverlays),
// the canvas telling it what the person works on (useCanvasOverlays), and the
// shell's class names that carry it out.
import { act, cleanup, render, renderHook, screen, waitFor } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { createRef, type ReactNode } from 'react';
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { useCanvasOverlays } from '../components/canvas/hooks/useCanvasOverlays';
import {
  canvasChrome, canvasOverlaysAtom, islandYields, MINIMAP_MARGIN, minimapBox, minimapPlace,
} from '../features/layout/canvasOverlays';
import { openRightDock } from '../features/layout/layoutActions';
import { useShellLayout } from '../features/layout/useShellLayout';
import type { Box } from '../utils/cameraPolicy';

const store = getDefaultStore();
const box = (x: number, y: number, width = 220, height = 120): Box => ({ x, y, width, height });

afterEach(() => {
  cleanup();
  store.set(canvasOverlaysAtom, { minimap: 'bottom', islandYields: false });
});

describe('the chrome a canvas of a size shows', () => {
  const chrome = (freeWidth: number, height: number, over: Partial<Parameters<typeof canvasChrome>[0]> = {}) =>
    canvasChrome({ freeWidth, height, insetLeft: 0, showMinimap: true, canvasEmpty: false, ...over });

  it('shows everything on a wide, tall canvas, the island in its middle', () => {
    expect(chrome(1376, 824)).toEqual({ crowded: false, compact: false, short: false, low: false, islandCentre: 688, islandWidth: 1376 });
  });

  it('steps the minimap and the node count aside on a low canvas, and the zoom buttons too on a very low one', () => {
    expect(chrome(960, 345)).toMatchObject({ low: true, short: false, compact: true });
    expect(chrome(960, 180)).toMatchObject({ low: true, short: true });
  });

  it('gives the island the room between the zoom buttons and the minimap on a narrow canvas', () => {
    expect(chrome(656, 824)).toMatchObject({ crowded: false, islandCentre: 48 + 426 / 2, islandWidth: 426 });
    expect(chrome(500, 824)).toMatchObject({ crowded: true, islandWidth: 500 - 48 });
  });
});

describe('where the minimap goes', () => {
  const canvas = { width: 1016, height: 824, insetRight: 0, size: { width: 200, height: 150 } };
  const bottom = minimapBox(canvas, 'bottom');

  it('stays in its bottom corner when nothing it must keep clear of is there', () => {
    expect(bottom).toEqual({ x: 1016 - MINIMAP_MARGIN - 200, y: 824 - MINIMAP_MARGIN - 150, width: 200, height: 150 });
    expect(minimapPlace({ ...canvas, focus: [box(100, 100)], nodes: [box(100, 100)], keepOffNodes: false })).toBe('bottom');
  });

  it('goes to the top corner off the node being worked on, and folds away when a node is there', () => {
    const atBottom = box(bottom.x - 40, bottom.y + 20);
    expect(minimapPlace({ ...canvas, focus: [atBottom], nodes: [atBottom], keepOffNodes: false })).toBe('top');
    // Not selected, only there: the top corner is taken all the same.
    const atTop = box(bottom.x, 30);
    expect(minimapPlace({ ...canvas, focus: [atBottom], nodes: [atBottom, atTop], keepOffNodes: false })).toBe('folded');
  });

  it('keeps off every node after the canvas changed under it, and only then', () => {
    const under = box(bottom.x + 20, bottom.y - 40);
    expect(minimapPlace({ ...canvas, focus: [], nodes: [under], keepOffNodes: false }), 'a node the person moved there').toBe('bottom');
    expect(minimapPlace({ ...canvas, focus: [], nodes: [under], keepOffNodes: true })).toBe('top');
    expect(minimapPlace({ ...canvas, focus: [], nodes: [under, box(bottom.x, 40)], keepOffNodes: true })).toBe('folded');
  });

  it('moves with a panel lying over the right side', () => {
    expect(minimapBox({ ...canvas, insetRight: 380 }, 'top').x).toBe(1016 - 380 - MINIMAP_MARGIN - 200);
  });
});

describe('the island and a field being typed in', () => {
  const pill = box(440, 780, 136, 30);

  it('steps aside for a field it covers, or where a message would open it', () => {
    expect(islandYields(box(420, 790, 180, 24), pill)).toBe(true);
    // 150 px up from its bottom, 360 px across its middle: where the peek card of a message goes.
    expect(islandYields(box(340, 700, 120, 24), pill)).toBe(true);
    expect(islandYields(box(340, 600, 120, 24), pill)).toBe(false);
    expect(islandYields(box(40, 790, 120, 24), pill)).toBe(false);
    expect(islandYields(null, pill)).toBe(false);
    expect(islandYields(box(420, 790, 180, 24), null)).toBe(false);
  });
});

describe('the canvas tells the rule what the person works on', () => {
  // jsdom lays nothing out: each element has the rectangle the test gives it.
  function place(element: HTMLElement, rect: Box) {
    element.getBoundingClientRect = () => ({
      left: rect.x, top: rect.y, width: rect.width, height: rect.height, right: rect.x + rect.width, bottom: rect.y + rect.height, x: rect.x, y: rect.y,
    }) as DOMRect;
  }
  function canvasWith(nodes: Record<string, Box>) {
    const host = document.createElement('div');
    host.className = 'workflow-canvas-host';
    place(host, box(0, 0, 1016, 824));
    Object.defineProperty(host, 'clientWidth', { value: 1016 });
    Object.defineProperty(host, 'clientHeight', { value: 824 });
    for (const [id, rect] of Object.entries(nodes)) {
      const node = document.createElement('div');
      node.className = 'react-flow__node';
      node.dataset.id = id;
      const field = document.createElement('input');
      place(field, box(rect.x + 10, rect.y + 40, rect.width - 20, 22));
      node.append(field);
      place(node, rect);
      host.append(node);
    }
    const minimap = document.createElement('div');
    minimap.className = 'react-flow__minimap';
    place(minimap, minimapBox({ width: 1016, height: 824, insetRight: 0, size: { width: 200, height: 150 } }, 'bottom'));
    host.append(minimap);
    document.body.append(host);
    onTestFinished(() => host.remove());
    return host;
  }
  const wrapper = ({ children }: { children: ReactNode }) => <ReactFlowProvider>{children}</ReactFlowProvider>;
  // The watcher is loaded once the canvas is on screen: the hook is ready when it has been.
  const mount = async (host: HTMLElement, selectedIds: string[]) => {
    const hostRef = createRef<HTMLDivElement>() as { current: HTMLDivElement | null };
    hostRef.current = host as HTMLDivElement;
    const hook = renderHook(({ ids }) => useCanvasOverlays({ hostRef, selectedIds: ids }), { wrapper, initialProps: { ids: selectedIds } });
    await act(async () => {
      await import('../components/canvas/hooks/canvasOverlaysWatch');
      await new Promise(resolve => setTimeout(resolve, 0));
    });
    return hook;
  };

  it('sends the minimap to the top corner while the selected node lies under it, and back when it is no longer selected', async () => {
    const host = canvasWith({ low: box(760, 650), high: box(100, 100) });
    const hook = await mount(host, ['low']);
    await waitFor(() => expect(store.get(canvasOverlaysAtom).minimap).toBe('top'));
    hook.rerender({ ids: ['high'] });
    await waitFor(() => expect(store.get(canvasOverlaysAtom).minimap).toBe('bottom'));
  });

  it('folds the minimap when a panel opening would put it on a node, and unfolds once the person moves the view', async () => {
    const host = canvasWith({ under: box(780, 600), top: box(780, 20) });
    await mount(host, []);
    await new Promise(resolve => requestAnimationFrame(resolve));
    expect(store.get(canvasOverlaysAtom).minimap, 'a node the person put there').toBe('bottom');
    act(() => openRightDock('runs'));
    await waitFor(() => expect(store.get(canvasOverlaysAtom).minimap).toBe('folded'));
    act(() => { host.querySelector('.react-flow__node')!.dispatchEvent(new WheelEvent('wheel', { bubbles: true })); });
    act(() => { host.dispatchEvent(new FocusEvent('focusin')); });
    await waitFor(() => expect(store.get(canvasOverlaysAtom).minimap).toBe('bottom'));
    // Editing the node under it sends it away again: the top corner has a node, so it folds.
    act(() => { host.querySelector<HTMLInputElement>('input')!.focus(); });
    await waitFor(() => expect(store.get(canvasOverlaysAtom).minimap).toBe('folded'));
  });

  it('has the island step aside while a field under it is typed in', async () => {
    const island = document.createElement('div');
    island.className = 'island';
    place(island, box(440, 780, 136, 30));
    document.body.append(island);
    onTestFinished(() => island.remove());
    const host = canvasWith({ near: box(400, 700) });
    await mount(host, []);
    const field = host.querySelector<HTMLInputElement>('input')!;
    act(() => field.focus());
    await waitFor(() => expect(store.get(canvasOverlaysAtom).islandYields).toBe(true));
    act(() => field.blur());
    await waitFor(() => expect(store.get(canvasOverlaysAtom).islandYields).toBe(false));
  });
});

describe('the shell carries the outcome out', () => {
  function Shell() {
    const { className, style, canvasRef } = useShellLayout({ canvasEmpty: false });
    return <div data-testid="shell" className={className} style={style}><div ref={canvasRef} /></div>;
  }

  it('names the minimap\'s place and the island stepping aside on its element', () => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      x: 0, y: 0, top: 0, left: 0, right: 1376, bottom: 824, width: 1376, height: 824, toJSON: () => ({}),
    } as DOMRect);
    onTestFinished(() => { vi.restoreAllMocks(); });
    render(<Shell />);
    const shell = screen.getByTestId('shell');
    expect(shell).not.toHaveClass('minimap-top', 'minimap-folded', 'island-yields');
    act(() => store.set(canvasOverlaysAtom, { minimap: 'top', islandYields: true }));
    expect(shell).toHaveClass('minimap-top', 'island-yields');
    act(() => store.set(canvasOverlaysAtom, { minimap: 'folded', islandYields: false }));
    expect(shell).toHaveClass('minimap-folded');
    expect(shell).not.toHaveClass('island-yields');
  });
});
