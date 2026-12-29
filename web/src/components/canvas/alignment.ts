// Align and distribute, as pure functions over rectangles in flow coordinates.
// A locked (pinned) rectangle never moves; it still counts as a neighbour.

export interface AlignRect {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  /** Pinned: keeps its place. */
  locked?: boolean;
}

export type AlignEdge = 'left' | 'right' | 'top' | 'bottom' | 'centerH' | 'centerV';
export type DistributeAxis = 'h' | 'v';

export const ALIGN_EDGES: readonly AlignEdge[] = ['left', 'centerH', 'right', 'top', 'centerV', 'bottom'];
export const DISTRIBUTE_AXES: readonly DistributeAxis[] = ['h', 'v'];

/** Rectangles that distribution needs at least. */
export const MIN_DISTRIBUTE = 3;

export type Moves = Map<string, { x: number; y: number }>;

function settle(rects: readonly AlignRect[], place: (rect: AlignRect) => { x: number; y: number }): Moves {
  const moves: Moves = new Map();
  for (const rect of rects) {
    if (rect.locked) continue;
    const to = place(rect);
    const x = Math.round(to.x);
    const y = Math.round(to.y);
    if (x !== rect.x || y !== rect.y) moves.set(rect.id, { x, y });
  }
  return moves;
}

/**
 * Line the rectangles up on one edge or centre line: the left-most left edge,
 * the right-most right edge and so on; a centre line is the middle of all of
 * them. `centerH` puts the centres on one vertical line (one x), `centerV` on
 * one horizontal line (one y). Only the rectangles that move are returned.
 */
export function alignRects(rects: readonly AlignRect[], edge: AlignEdge): Moves {
  if (rects.length < 2) return new Map();
  const left = Math.min(...rects.map(r => r.x));
  const right = Math.max(...rects.map(r => r.x + r.width));
  const top = Math.min(...rects.map(r => r.y));
  const bottom = Math.max(...rects.map(r => r.y + r.height));
  switch (edge) {
    case 'left': return settle(rects, r => ({ x: left, y: r.y }));
    case 'right': return settle(rects, r => ({ x: right - r.width, y: r.y }));
    case 'top': return settle(rects, r => ({ x: r.x, y: top }));
    case 'bottom': return settle(rects, r => ({ x: r.x, y: bottom - r.height }));
    case 'centerH': return settle(rects, r => ({ x: (left + right) / 2 - r.width / 2, y: r.y }));
    case 'centerV': return settle(rects, r => ({ x: r.x, y: (top + bottom) / 2 - r.height / 2 }));
  }
}

/**
 * Equal gaps between neighbours along one axis. The first and the last
 * rectangle stay; the ones between move, in the order they already have. A
 * pinned rectangle stays where it is and takes no part, so it needs three
 * rectangles that can move.
 */
export function distributeRects(rects: readonly AlignRect[], axis: DistributeAxis): Moves {
  const free = rects.filter(rect => !rect.locked);
  if (free.length < MIN_DISTRIBUTE) return new Map();
  const start = (r: AlignRect) => (axis === 'h' ? r.x : r.y);
  const size = (r: AlignRect) => (axis === 'h' ? r.width : r.height);
  const sorted = [...free].sort((a, b) => start(a) - start(b) || (start(a) + size(a)) - (start(b) + size(b)));
  const first = sorted[0];
  const last = sorted[sorted.length - 1];
  const span = start(last) + size(last) - start(first);
  const gap = (span - sorted.reduce((sum, r) => sum + size(r), 0)) / (sorted.length - 1);
  const placed = new Map<string, number>();
  let cursor = start(first);
  for (const rect of sorted) {
    placed.set(rect.id, rect === last ? start(last) : cursor);
    cursor += size(rect) + gap;
  }
  return settle(sorted, r => (axis === 'h' ? { x: placed.get(r.id)!, y: r.y } : { x: r.x, y: placed.get(r.id)! }));
}
