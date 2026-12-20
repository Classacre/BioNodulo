// Where the selection toolbar goes: inside the canvas, off a field being typed
// in (the title of a frame made from the selection, wave 4's problem #15 and
// its return), off a frame's title and a comment badge when it can be.
import { act, cleanup, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, type RefObject } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import type { PopoverAnchor } from '../components/canvas/popoverPlacement';
import { toolbarPlacement } from '../components/canvas/toolbarPlacement';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import { setLanguage } from '../i18n';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import { CanvasHarness, measureCanvasInTests, trimNode, type HarnessHandle } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const anchor = (left: number, top: number, width: number, height: number): PopoverAnchor => ({ left, top, right: left + width, bottom: top + height });
const overlaps = (a: PopoverAnchor, b: PopoverAnchor) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
const moved = (box: PopoverAnchor, { dx, dy }: { dx: number; dy: number }) => anchor(box.left + dx, box.top + dy, box.right - box.left, box.bottom - box.top);

describe('the toolbar\'s place', () => {
  const area = anchor(0, 0, 1000, 700);
  const selection = anchor(300, 200, 300, 120);
  // React Flow centres it above the selection, 10 px off.
  const placed = anchor(330, 158, 240, 32);

  it('stays where React Flow puts it when that is inside the canvas and off everything', () => {
    expect(toolbarPlacement(placed, selection, area)).toEqual({ dx: 0, dy: 0, hidden: false });
  });

  it('goes below the selection when the top of the canvas (the tab bar) would cut it', () => {
    const high = anchor(300, 20, 300, 120);
    const shift = toolbarPlacement(anchor(330, -22, 240, 32), high, area);
    expect(shift).toEqual({ dx: 0, dy: 140 + 10 + 22, hidden: false });
  });

  it('moves sideways to stay inside the canvas, past the rail and a panel lying over the side', () => {
    expect(toolbarPlacement(anchor(-60, 158, 240, 32), anchor(-90, 200, 300, 120), area).dx).toBe(64);
    const covered = { ...area, right: 1000 - 380 };
    const shift = toolbarPlacement(anchor(500, 158, 240, 32), anchor(470, 200, 300, 120), covered);
    expect(moved(anchor(500, 158, 240, 32), shift).right).toBe(1000 - 380 - 4);
  });

  it('never lies over a field being typed in: it takes the other side, else it hides', () => {
    const field = anchor(300, 150, 200, 24);
    const shift = toolbarPlacement(placed, selection, area, [field]);
    expect(shift.hidden).toBe(false);
    expect(overlaps(moved(placed, shift), field)).toBe(false);
    expect(shift.dy).toBe(120 + 10 + 10 + 32);
    const below = anchor(300, 330, 200, 24);
    expect(toolbarPlacement(placed, selection, area, [field, below]).hidden).toBe(true);
  });

  it('keeps off a frame\'s title or a comment badge when its other place is free of them', () => {
    const badge = anchor(560, 170, 18, 18);
    const shift = toolbarPlacement(placed, selection, area, [], [badge]);
    expect(overlaps(moved(placed, shift), badge)).toBe(false);
    // Both places taken: it stays above, over the mark.
    expect(toolbarPlacement(placed, selection, area, [], [badge, anchor(400, 340, 40, 20)])).toEqual({ dx: 0, dy: 0, hidden: false });
  });

  it('would rather cover a frame\'s title than another node: a node just below, the title above', () => {
    const nodeBelow = anchor(330, 335, 220, 90);
    const title = anchor(300, 150, 200, 20);
    const shift = toolbarPlacement(placed, selection, area, [], [title], [nodeBelow]);
    expect(shift).toEqual({ dx: 0, dy: 0, hidden: false });
    expect(overlaps(moved(placed, shift), nodeBelow)).toBe(false);
  });

  it('keeps off the zoom buttons: below when they lie on the place above', () => {
    const zoomButtons = anchor(320, 150, 40, 40);
    const shift = toolbarPlacement(placed, selection, area, [], [], [], [zoomButtons]);
    expect(shift).toEqual({ dx: 0, dy: 120 + 10 + 10 + 32, hidden: false });
  });

  it('steps sideways past the zoom buttons when they lie on both places, still over the selection', () => {
    const zoomButtons = anchor(300, 140, 60, 240);
    const shift = toolbarPlacement(placed, selection, area, [], [], [], [zoomButtons]);
    const box = moved(placed, shift);
    expect(shift.hidden).toBe(false);
    expect(overlaps(box, zoomButtons)).toBe(false);
    expect(box.left).toBe(360 + 4);
    expect(box.left < selection.right && box.right > selection.left).toBe(true);
    // On the right side of the canvas, it steps to the left of them.
    const right = anchor(560, 140, 60, 240);
    const left = moved(placed, toolbarPlacement(placed, selection, area, [], [], [], [right]));
    expect(left.right).toBe(560 - 4);
    expect(overlaps(left, right)).toBe(false);
  });
});

// jsdom lays nothing out: nodes, frames and the toolbar get the rectangles
// their React Flow styles describe, the title field the top-left of its frame.
measureCanvasInTests();
const TOOLBAR = { width: 240, height: 32 };
let rectBefore: PropertyDescriptor | undefined;
function translated(style: CSSStyleDeclaration): { x: number; y: number } {
  const match = style.transform.match(/translate\(\s*(-?[\d.]+)px,\s*(-?[\d.]+)px\)/);
  return match ? { x: Number(match[1]), y: Number(match[2]) } : { x: 0, y: 0 };
}
beforeAll(() => {
  rectBefore = Object.getOwnPropertyDescriptor(Element.prototype, 'getBoundingClientRect');
  Object.defineProperty(Element.prototype, 'getBoundingClientRect', {
    configurable: true,
    value(this: HTMLElement) {
      const rect = (left: number, top: number, width: number, height: number) =>
        ({ left, top, width, height, right: left + width, bottom: top + height, x: left, y: top }) as DOMRect;
      if (this.classList.contains('workflow-canvas-host')) return rect(0, 0, 1200, 800);
      if (this.classList.contains('react-flow__node')) {
        const { x, y } = translated(this.style);
        return rect(x, y, parseFloat(this.style.width) || 220, parseFloat(this.style.height) || 90);
      }
      if (this.classList.contains('react-flow__node-toolbar')) {
        // As React Flow places it: centred 10 px above the nodes it names, then moved by `translate`.
        const nodes = (this.dataset.id ?? '').split(' ')
          .map(id => document.querySelector(`.react-flow__node[data-id="${id}"]`)!.getBoundingClientRect());
        const left = Math.min(...nodes.map(node => node.left));
        const right = Math.max(...nodes.map(node => node.right));
        const top = Math.min(...nodes.map(node => node.top));
        const [dx = 0, dy = 0] = (this.style.translate || '0px 0px').split(' ').map(part => parseFloat(part));
        return rect((left + right) / 2 - TOOLBAR.width / 2 + dx, top - 10 - TOOLBAR.height + dy, TOOLBAR.width, TOOLBAR.height);
      }
      if (this.classList.contains('bio-title-input')) {
        const frame = this.closest<HTMLElement>('.react-flow__node')!.getBoundingClientRect();
        return rect(frame.left + 8, frame.top + 6, Math.min(260, frame.width - 16), 24);
      }
      return rect(0, 0, 0, 0);
    },
  });
});
afterAll(() => { if (rectBefore) Object.defineProperty(Element.prototype, 'getBoundingClientRect', rectBefore); });
beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(resetSubgraphNavAtom);
});
afterEach(cleanup);

describe('a frame made from the selection while its title is typed in', () => {
  it('has the toolbar of the selection below it, not over the title field', async () => {
    const harness = createRef<HarnessHandle>();
    const canvas: RefObject<HarnessHandle | null> = harness;
    const commands = installTestCommands({
      get canvas() { return canvas.current?.canvas ?? null; },
      get hasSelection() { return (canvas.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
    });
    onTestFinished(commands.dispose);
    render(<CanvasHarness ref={harness} nodes={[trimNode('a', 200, 300), trimNode('b', 500, 300)]} />);
    await waitFor(() => expect(document.querySelectorAll('.react-flow__node')).toHaveLength(2));
    act(() => requestNodeSelection(['a', 'b']));
    await waitFor(() => expect(document.querySelectorAll('[role="toolbar"]')).toHaveLength(1));

    await act(async () => { await executeCommand('canvas.group'); });
    const field = await waitFor(() => {
      const input = document.querySelector<HTMLInputElement>('.react-flow__node-group .bio-title-input');
      expect(input).not.toBeNull();
      expect(document.activeElement).toBe(input);
      return input!;
    });
    const toolbar = document.querySelector<HTMLElement>('.react-flow__node-toolbar')!;
    expect(toolbar).not.toBeNull();
    const box = (element: Element): PopoverAnchor => {
      const rect = element.getBoundingClientRect();
      return anchor(rect.left, rect.top, rect.width, rect.height);
    };
    // Where React Flow alone puts it, above the two nodes, lies over the title field: the case to guard.
    const unplaced = { ...box(toolbar) };
    const shift = toolbar.style.translate.split(' ').map(part => parseFloat(part) || 0);
    expect(overlaps(anchor(unplaced.left - (shift[0] ?? 0), unplaced.top - (shift[1] ?? 0), TOOLBAR.width, TOOLBAR.height), box(field))).toBe(true);
    await waitFor(() => {
      expect(toolbar.style.visibility).not.toBe('hidden');
      expect(overlaps(box(toolbar), box(field))).toBe(false);
    });
    expect(box(toolbar).top).toBeGreaterThan(300 + 90);
  });
});
