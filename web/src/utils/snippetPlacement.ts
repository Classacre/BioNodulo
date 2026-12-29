import type { NodeMetadata, WorkflowNode } from '../types';
import { NODE_NOTE_WIDTH, NODE_WIDTH } from './nodeLayout';
import { estimateNodeHeight } from './workflowThumbnail';

export interface PlacementRect { x: number; y: number; width: number; height: number }
export interface PlacementSize { width: number; height: number }

const GAP = 40;
const positive = (value: unknown, fallback: number): number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : fallback;

/**
 * A node's size: as React Flow measured it, else as the editor estimates the
 * node body draws it (estimateNodeHeight), at its stored or default width.
 */
export function snippetNodeSize(node: WorkflowNode, meta?: NodeMetadata, measured?: PlacementSize): PlacementSize {
  if (measured && Number.isFinite(measured.width) && Number.isFinite(measured.height)
    && measured.width > 0 && measured.height > 0) return measured;
  if (node.type === 'reroute') return { width: 20, height: 20 };
  const width = positive(node.ui?.width, node.type === 'note' ? NODE_NOTE_WIDTH : NODE_WIDTH);
  return { width, height: estimateNodeHeight(node, meta ?? null, []) };
}

export function placementBounds(rects: PlacementRect[]): PlacementRect {
  if (!rects.length) return { x: 0, y: 0, width: 0, height: 0 };
  const x = Math.min(...rects.map(rect => rect.x));
  const y = Math.min(...rects.map(rect => rect.y));
  return { x, y, width: Math.max(...rects.map(rect => rect.x + rect.width)) - x,
    height: Math.max(...rects.map(rect => rect.y + rect.height)) - y };
}

export function placementOverlaps(a: PlacementRect, b: PlacementRect, gap = GAP): boolean {
  return a.x < b.x + b.width + gap && a.x + a.width + gap > b.x
    && a.y < b.y + b.height + gap && a.y + a.height + gap > b.y;
}

export interface SnippetPlacementOptions {
  /** What lies over the view (the minimap, the zoom buttons): kept `overlayGap` away from, not the gap between nodes. */
  overlays?: readonly PlacementRect[];
  overlayGap?: number;
  /** The spot wanted (top-left): the free spots are ranked by how near they are to it, not to the middle of `visible`. */
  towards?: { x: number; y: number };
}

/** Search nearby visible gaps, then fall back outside the graph and reveal it. */
export function findSnippetPlacement(
  existing: PlacementRect[],
  snippet: PlacementSize,
  visible: PlacementRect,
  { overlays = [], overlayGap = GAP, towards }: SnippetPlacementOptions = {},
): {
  x: number; y: number; needsReveal: boolean;
} {
  const marginX = Math.min(24, visible.width / 4);
  const marginY = Math.min(24, visible.height / 4);
  const inner = { x: visible.x + marginX, y: visible.y + marginY,
    width: visible.width - marginX * 2, height: visible.height - marginY * 2 };
  const ideal = towards ?? { x: visible.x + (visible.width - snippet.width) / 2,
    y: visible.y + (visible.height - snippet.height) / 2 };
  const clampX = (x: number) => snippet.width <= inner.width
    ? Math.max(inner.x, Math.min(inner.x + inner.width - snippet.width, x)) : x;
  const clampY = (y: number) => snippet.height <= inner.height
    ? Math.max(inner.y, Math.min(inner.y + inner.height - snippet.height, y)) : y;
  const distance = (rect: { x: number; y: number }) => (rect.x - ideal.x) ** 2 + (rect.y - ideal.y) ** 2;
  const nearby = [...existing].sort((a, b) => distance(a) - distance(b)).slice(0, 16);
  const xs = new Set([clampX(ideal.x), inner.x, inner.x + inner.width - snippet.width]);
  const ys = new Set([clampY(ideal.y), inner.y, inner.y + inner.height - snippet.height]);
  for (const rect of nearby) {
    xs.add(clampX(rect.x - snippet.width - GAP));
    xs.add(clampX(rect.x + rect.width + GAP));
    ys.add(clampY(rect.y - snippet.height - GAP));
    ys.add(clampY(rect.y + rect.height + GAP));
  }
  const candidates = [...xs].flatMap(x => [...ys].map(y => ({ x: Math.round(x), y: Math.round(y) })));
  if (existing.length) {
    const bounds = placementBounds(existing);
    candidates.push(
      { x: Math.ceil(bounds.x + bounds.width + GAP), y: Math.round(ideal.y) },
      { x: Math.floor(bounds.x - snippet.width - GAP), y: Math.round(ideal.y) },
      { x: Math.round(ideal.x), y: Math.ceil(bounds.y + bounds.height + GAP) },
      { x: Math.round(ideal.x), y: Math.floor(bounds.y - snippet.height - GAP) },
    );
  }
  const fits = (rect: PlacementRect) => rect.x >= inner.x && rect.y >= inner.y
    && rect.x + rect.width <= inner.x + inner.width && rect.y + rect.height <= inner.y + inner.height;
  const at = (position: { x: number; y: number }): PlacementRect => ({ ...position, width: snippet.width, height: snippet.height });
  const free = candidates.filter(candidate => !existing.some(rect => placementOverlaps(at(candidate), rect))
    && !overlays.some(rect => placementOverlaps(at(candidate), rect, overlayGap)));
  free.sort((a, b) => Number(fits(at(b))) - Number(fits(at(a))) || distance(a) - distance(b));
  const position = free[0] ?? ideal;
  return { ...position, needsReveal: !fits(at(position)) };
}
