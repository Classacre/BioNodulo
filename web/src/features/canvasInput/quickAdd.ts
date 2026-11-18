// Quick Add: the node search that opens where the user is pointing. A
// double-click on empty canvas, a link let go of in empty canvas, the canvas
// menu's "Add node" and the canvas.quickAdd command open it; the canvas shows
// it (components/canvas/QuickAdd.tsx) and adds the node that is chosen.
import { atom, getDefaultStore } from 'jotai';
import type { FlowPoint } from '../../components/canvas/canvasModel';
import type { DanglingLink } from './connectNewNode';

export interface QuickAddRequest {
  /** Where the node goes, in flow coordinates. */
  flow: FlowPoint;
  /** Where the search opens on screen; derived from `flow` when left out. */
  screen?: { x: number; y: number };
  /** The link the user let go of: the search lists only nodes that fit it, and the node is wired to it. */
  pending?: DanglingLink;
}

export interface QuickAddState extends QuickAddRequest {
  /** One per opening, so a search opened again starts afresh. */
  id: number;
}

export const quickAddAtom = atom<QuickAddState | null>(null);

let openings = 0;

export function openQuickAdd(request: QuickAddRequest): void {
  openings += 1;
  getDefaultStore().set(quickAddAtom, { ...request, id: openings });
}

/** Closing drops a dangling link: nothing was added for it. */
export function closeQuickAdd(): void {
  if (getDefaultStore().get(quickAddAtom)) getDefaultStore().set(quickAddAtom, null);
}

/**
 * Whether a double-click on this element is a double-click on empty canvas:
 * the pane itself, or the body of a group frame (not its title or controls).
 */
export function isEmptyCanvasTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  if (target.classList.contains('react-flow__pane')) return true;
  const group = target.closest('.react-flow__node-group');
  return group !== null && target.closest('.bio-group-node-label, .react-flow__resize-control, .bio-node-toolbar, button, input') === null;
}

export interface ScreenRect { left: number; top: number; right: number; bottom: number }

// Room kept between the search and the edges of the canvas or what covers it.
const MARGIN = 8;
// The search opens just beside the pointer, so it does not hide what was pointed at.
const OFFSET = 4;

const intersects = (a: ScreenRect, b: ScreenRect) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/**
 * The top-left corner of a `width` x `height` search opened at `anchor`: below
 * and to the right of it, flipped left or up where that would leave `area`,
 * and moved off any of `covers` (the minimap, the canvas controls) the least
 * distance that keeps it inside `area`.
 */
export function quickAddPosition(
  anchor: { x: number; y: number },
  size: { width: number; height: number },
  area: ScreenRect,
  covers: readonly ScreenRect[] = [],
): { x: number; y: number } {
  const clampX = (x: number) => Math.max(area.left + MARGIN, Math.min(area.right - MARGIN - size.width, x));
  const clampY = (y: number) => Math.max(area.top + MARGIN, Math.min(area.bottom - MARGIN - size.height, y));
  let x = anchor.x + OFFSET;
  if (x + size.width > area.right - MARGIN) x = anchor.x - OFFSET - size.width;
  let y = anchor.y + OFFSET;
  if (y + size.height > area.bottom - MARGIN) y = anchor.y - OFFSET - size.height;
  x = clampX(x);
  y = clampY(y);
  for (const cover of covers) {
    const box = { left: x, top: y, right: x + size.width, bottom: y + size.height };
    if (!intersects(box, cover)) continue;
    const moves = [
      { x, y: cover.top - MARGIN - size.height },
      { x: cover.left - MARGIN - size.width, y },
      { x, y: cover.bottom + MARGIN },
      { x: cover.right + MARGIN, y },
    ].filter(move => move.x >= area.left + MARGIN - 0.5 && move.x + size.width <= area.right - MARGIN + 0.5
      && move.y >= area.top + MARGIN - 0.5 && move.y + size.height <= area.bottom - MARGIN + 0.5);
    moves.sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y));
    if (moves[0]) ({ x, y } = moves[0]);
  }
  return { x: Math.round(x), y: Math.round(y) };
}
