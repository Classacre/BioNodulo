// Arrange for a whole graph: dagre lays out each connected part on its own,
// then the parts are packed into rows so the result is a block shaped like the
// canvas instead of one long strip. Nodes without links go last, as a grid.
import { dagreLayout, type DagreEdge, type DagreItem } from './dagreLayout';

export interface PackOptions {
  /** Width over height of the area the result is framed in (what a fit leaves of the canvas). */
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

interface Packed {
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
}

/** The linked parts in rows up to `rowWidth` wide, then the grid of single nodes. */
function packRows(linked: readonly Part[], singles: readonly DagreItem[], rowWidth: number, gap: number): Packed {
  const order = [...linked];
  if (singles.length) order.push(gridPart(singles, rowWidth, gap));
  const positions = new Map<string, { x: number; y: number }>();
  let x = 0;
  let y = 0;
  let rowHeight = 0;
  let width = 0;
  for (const part of order) {
    if (x > 0 && x + part.width > rowWidth) {
      x = 0;
      y += rowHeight + gap;
      rowHeight = 0;
    }
    for (const [id, p] of part.positions) positions.set(id, { x: Math.round(x + p.x), y: Math.round(y + p.y) });
    width = Math.max(width, x + part.width);
    x += part.width + gap;
    rowHeight = Math.max(rowHeight, part.height);
  }
  return { positions, width, height: y + rowHeight };
}

/** At most this many row widths are tried for a graph. */
const MAX_ROW_WIDTHS = 48;

/**
 * Top-left positions for every item, packed from (0, 0). Parts are sorted by
 * height and laid into rows, then the grid of single nodes follows. Rows hold
 * whole parts, so the block's shape changes in steps with the row width: the
 * widths at which one more part fits a row are tried, and the one whose block
 * is largest when framed in an area of the target aspect is kept.
 */
export function packLayout(items: readonly DagreItem[], edges: readonly DagreEdge[], options: PackOptions = {}): Map<string, { x: number; y: number }> {
  const aspect = options.aspect && Number.isFinite(options.aspect) && options.aspect > 0 ? options.aspect : DEFAULT_ASPECT;
  const gap = options.gap ?? DEFAULT_GAP;
  if (!items.length) return new Map();

  const parts = connectedParts(items, edges);
  const singles = parts.filter(part => part.length === 1).map(part => part[0]);
  const linked = parts.filter(part => part.length > 1).map(part => layoutPart(part, edges)).sort((a, b) => b.height - a.height);

  // The widths of rows of one, two, three ... parts in the order they are laid
  // out; without linked parts, of one, two, three ... columns of single nodes.
  const steps = linked.length > 0
    ? linked.map(part => part.width)
    : singles.map(() => Math.max(...singles.map(item => item.width)));
  const widths: number[] = [];
  let width = -gap;
  for (const step of steps) {
    width += step + gap;
    widths.push(width);
  }
  const widest = Math.max(...steps);
  const stride = Math.max(1, Math.ceil(widths.length / MAX_ROW_WIDTHS));
  const candidates = widths.filter((candidate, index) => candidate >= widest && (index % stride === 0 || index === widths.length - 1));

  // The zoom at which a block fits an area `aspect` wide and 1 high.
  const fit = (packed: Packed) => Math.min(aspect / Math.max(packed.width, 1), 1 / Math.max(packed.height, 1));
  let best = packRows(linked, singles, candidates[0], gap);
  for (const candidate of candidates.slice(1)) {
    const packed = packRows(linked, singles, candidate, gap);
    if (fit(packed) > fit(best)) best = packed;
  }
  return best.positions;
}
