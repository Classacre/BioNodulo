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
// Shorter than this, the list shows too few rows to choose from.
const MIN_HEIGHT = 160;

const intersects = (a: ScreenRect, b: ScreenRect) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/**
 * Where a search `size.width` wide, wanting to be `size.height` tall, opens at
 * `anchor`: below and to the right of it, flipped left or up where that would
 * leave `area`; where it fits neither below nor above, on the side with more
 * room and only as tall as that room. Then it is moved off any of `covers`
 * (the minimap, the canvas controls) the least distance that keeps it inside
 * `area`; a cover it would meet only as it grows to `tallest` (its height
 * with a full list) is stepped round sideways at once.
 * Returns its top-left corner and its height.
 */
export function quickAddPosition(
  anchor: { x: number; y: number },
  size: { width: number; height: number },
  area: ScreenRect,
  covers: readonly ScreenRect[] = [],
  tallest = size.height,
): { x: number; y: number; height: number } {
  const below = area.bottom - MARGIN - (anchor.y + OFFSET);
  const above = anchor.y - OFFSET - (area.top + MARGIN);
  let height = size.height;
  let y: number;
  if (height <= below) y = anchor.y + OFFSET;
  else if (height <= above) y = anchor.y - OFFSET - height;
  else if (below >= above) {
    height = Math.max(MIN_HEIGHT, below);
    y = anchor.y + OFFSET;
  } else {
    height = Math.max(MIN_HEIGHT, above);
    y = anchor.y - OFFSET - height;
  }
  let x = anchor.x + OFFSET;
  if (x + size.width > area.right - MARGIN) x = anchor.x - OFFSET - size.width;
  x = Math.max(area.left + MARGIN, Math.min(area.right - MARGIN - size.width, x));
  y = Math.max(area.top + MARGIN, Math.min(area.bottom - MARGIN - height, y));
  // A search above the pointer grows upwards, one below it downwards.
  const up = y + height <= anchor.y;
  for (const cover of covers) {
    const box = { left: x, top: y, right: x + size.width, bottom: y + height };
    const covered = intersects(box, cover);
    const grown = Math.max(height, Math.min(tallest, up ? y + height - (area.top + MARGIN) : area.bottom - MARGIN - y));
    const reach = up
      ? { left: x, top: y + height - grown, right: x + size.width, bottom: y + height }
      : { left: x, top: y, right: x + size.width, bottom: y + grown };
    if (!covered && !intersects(reach, cover)) continue;
    // A cover it would meet only once its list grows is stepped round sideways
    // now, so the search does not jump aside when its results arrive.
    const moves = [
      ...(covered ? [{ x, y: cover.top - MARGIN - height }] : []),
      { x: cover.left - MARGIN - size.width, y },
      ...(covered ? [{ x, y: cover.bottom + MARGIN }] : []),
      { x: cover.right + MARGIN, y },
    ].filter(move => move.x >= area.left + MARGIN - 0.5 && move.x + size.width <= area.right - MARGIN + 0.5
      && move.y >= area.top + MARGIN - 0.5 && move.y + height <= area.bottom - MARGIN + 0.5);
    moves.sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y));
    if (moves[0]) ({ x, y } = moves[0]);
  }
  return { x: Math.round(x), y: Math.round(y), height: Math.round(height) };
}
