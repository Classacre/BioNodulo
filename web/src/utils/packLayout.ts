// Arrange for a whole graph: dagre lays out each connected part on its own,
// then the parts are packed into rows so the result is a block shaped like the
// canvas instead of one long strip. Nodes without links go last, as a grid.
import { dagreLayout, type DagreEdge, type DagreItem } from './dagreLayout';

export interface PackOptions {
  /** Width over height of the area the result should fill (the visible canvas). */
  aspect?: number;
  /** Space between packed parts and between grid cells, in flow units. */
  gap?: number;
}

const DEFAULT_ASPECT = 16 / 10;
const DEFAULT_GAP = 60;

interface Part {
  width: number;
  height: number;
  /** Positions relative to the part's top-left corner. */
  positions: Map<string, { x: number; y: number }>;
}

/** The connected parts of the graph, in the order their first node appears. */
function connectedParts(items: readonly DagreItem[], edges: readonly DagreEdge[]): DagreItem[][] {
  const parent = new Map(items.map(item => [item.id, item.id]));
  const find = (id: string): string => {
    let root = id;
    while (parent.get(root) !== root) root = parent.get(root)!;
    let node = id;
    while (parent.get(node) !== root) {
      const next = parent.get(node)!;
      parent.set(node, root);
      node = next;
    }
    return root;
  };
  for (const edge of edges) {
    if (!parent.has(edge.from) || !parent.has(edge.to)) continue;
    const a = find(edge.from);
    const b = find(edge.to);
    if (a !== b) parent.set(a, b);
  }
  const parts = new Map<string, DagreItem[]>();
  for (const item of items) {
    const root = find(item.id);
    const part = parts.get(root);
    if (part) part.push(item); else parts.set(root, [item]);
  }
  return [...parts.values()];
}

function layoutPart(items: DagreItem[], edges: readonly DagreEdge[]): Part {
  const ids = new Set(items.map(item => item.id));
  const placed = dagreLayout(items, edges.filter(edge => ids.has(edge.from) && ids.has(edge.to)), { direction: 'LR' });
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const item of items) {
    const p = placed.get(item.id) ?? { x: 0, y: 0 };
    minX = Math.min(minX, p.x); minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + item.width); maxY = Math.max(maxY, p.y + item.height);
  }
  const positions = new Map(items.map(item => {
    const p = placed.get(item.id) ?? { x: 0, y: 0 };
    return [item.id, { x: p.x - minX, y: p.y - minY }] as const;
  }));
  return { width: maxX - minX, height: maxY - minY, positions };
}

/**
 * Single nodes as a grid at most about as wide as `targetWidth`, in reading
 * order. The rows are of even length: 40 nodes that fit 13 to a row make four
 * rows of 10, not three of 13 and one node on its own.
 */
function gridPart(items: readonly DagreItem[], targetWidth: number, gap: number): Part {
  const cellWidth = Math.max(...items.map(item => item.width)) + gap;
  const widest = Math.max(1, Math.min(items.length, Math.floor((targetWidth + gap) / cellWidth)));
  const columns = Math.ceil(items.length / Math.ceil(items.length / widest));
  const positions = new Map<string, { x: number; y: number }>();
  let y = 0;
  let width = 0;
  for (let start = 0; start < items.length; start += columns) {
    const row = items.slice(start, start + columns);
    row.forEach((item, column) => {
      positions.set(item.id, { x: column * cellWidth, y });
      width = Math.max(width, column * cellWidth + item.width);
    });
    y += Math.max(...row.map(item => item.height)) + gap;
  }
  return { width, height: y - gap, positions };
}

/**
 * Top-left positions for every item, packed from (0, 0). Parts are sorted by
 * height and laid into rows that fill up to the width at which the rows
 * together come out at the target aspect; the grid of single nodes follows.
 */
export function packLayout(items: readonly DagreItem[], edges: readonly DagreEdge[], options: PackOptions = {}): Map<string, { x: number; y: number }> {
  const aspect = options.aspect && Number.isFinite(options.aspect) && options.aspect > 0 ? options.aspect : DEFAULT_ASPECT;
  const gap = options.gap ?? DEFAULT_GAP;
  const result = new Map<string, { x: number; y: number }>();
  if (!items.length) return result;

  const parts = connectedParts(items, edges);
  const singles = parts.filter(part => part.length === 1).map(part => part[0]);
  const linked = parts.filter(part => part.length > 1).map(part => layoutPart(part, edges));
  const area = linked.reduce((sum, part) => sum + (part.width + gap) * (part.height + gap), 0)
    + singles.reduce((sum, item) => sum + (item.width + gap) * (item.height + gap), 0);
  const widest = Math.max(0, ...linked.map(part => part.width));
  const rowWidth = Math.max(widest, Math.sqrt(area * aspect));

  const order = [...linked].sort((a, b) => b.height - a.height);
  if (singles.length) order.push(gridPart(singles, rowWidth, gap));

  let x = 0;
  let y = 0;
  let rowHeight = 0;
  for (const part of order) {
    if (x > 0 && x + part.width > rowWidth) {
      x = 0;
      y += rowHeight + gap;
      rowHeight = 0;
    }
    for (const [id, p] of part.positions) result.set(id, { x: Math.round(x + p.x), y: Math.round(y + p.y) });
    x += part.width + gap;
    rowHeight = Math.max(rowHeight, part.height);
  }
  return result;
}
