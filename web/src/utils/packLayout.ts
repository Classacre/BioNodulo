// Arrange for a whole graph: dagre lays out each connected part on its own,
// then the parts are packed into rows so the result is a block shaped like the
// canvas instead of one long strip. Nodes without links go last, as a grid.
// Everything stands on one grid of columns as wide as the widest node, so the
// columns of one row line up with those of the next however wide each node is,
// and the nodes of a line of a part share their top edge.
import { dagreLayout, type DagreEdge, type DagreItem } from './dagreLayout';

export interface PackOptions {
  /** Width over height of the area the result is framed in (what a fit leaves of the canvas). */
  aspect?: number;
  /** Space between packed parts and between grid cells, in flow units. */
  gap?: number;
}

const DEFAULT_ASPECT = 16 / 10;
const DEFAULT_GAP = 60;
/** Space between two columns of the grid, as dagre keeps between two ranks. */
const COLUMN_GAP = 80;
/** Space between two nodes of one column, as dagre keeps between two nodes of a rank. */
const NODE_GAP = 40;

interface Part {
  width: number;
  height: number;
  /** How many columns of the grid it takes. */
  columns: number;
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

/**
 * A connected part laid out by dagre, then set on the grid: each rank (the
 * nodes dagre puts in one column) starts at a column of `stride`, and the
 * nodes dagre centres on one line take one top edge: the highest of their
 * own, lowered where a node of the line would come closer than `NODE_GAP` to
 * the node above it in its column. The lines are walked from the top down, so
 * the node above is always placed already and no column overlaps.
 */
function layoutPart(items: DagreItem[], edges: readonly DagreEdge[], stride: number): Part {
  const ids = new Set(items.map(item => item.id));
  const placed = dagreLayout(items, edges.filter(edge => ids.has(edge.from) && ids.has(edge.to)), { direction: 'LR' });
  const at = (item: DagreItem) => placed.get(item.id) ?? { x: 0, y: 0 };
  // dagreLayout rounds each corner on its own: centres on one rank or line can differ by a pixel.
  const rankOf = groupWithin(items.map(item => at(item).x + item.width / 2));
  const lineOf = groupWithin(items.map(item => at(item).y + item.height / 2));
  const lines: number[][] = Array.from({ length: Math.max(...lineOf) + 1 }, () => []);
  lineOf.forEach((line, index) => lines[line].push(index));
  // The bottom edge of the lowest node placed so far in each column.
  const columnBottoms = new Map<number, number>();
  const tops = new Array<number>(items.length);
  for (const line of lines) {
    let top = Math.min(...line.map(index => at(items[index]).y));
    for (const index of line) top = Math.max(top, (columnBottoms.get(rankOf[index]) ?? -Infinity) + NODE_GAP);
    for (const index of line) {
      tops[index] = top;
      columnBottoms.set(rankOf[index], top + items[index].height);
    }
  }
  const grid = new Map(items.map((item, index) => [item.id, { x: rankOf[index] * stride, y: tops[index] }] as const));
  let minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const item of items) {
    const p = grid.get(item.id)!;
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + item.width); maxY = Math.max(maxY, p.y + item.height);
  }
  const positions = new Map(items.map(item => {
    const p = grid.get(item.id)!;
    return [item.id, { x: p.x, y: p.y - minY }] as const;
  }));
  return { width: maxX, height: maxY - minY, columns: Math.max(...rankOf) + 1, positions };
}

/** For each value its group's index, in increasing order, values within two pixels of the previous one being one group. */
function groupWithin(values: readonly number[]): number[] {
  const order = values.map((value, index) => ({ value, index })).sort((a, b) => a.value - b.value);
  const groups = new Array<number>(values.length);
  let group = -1;
  let last = -Infinity;
  for (const { value, index } of order) {
    if (value - last > 2) group += 1;
    groups[index] = group;
    last = value;
  }
  return groups;
}

/**
 * Single nodes as a grid of `stride` wide columns, at most about as wide as
 * `targetWidth`, in reading order. The rows are of even length: 40 nodes that
 * fit 13 to a row make four rows of 10, not three of 13 and one node on its own.
 */
function gridPart(items: readonly DagreItem[], targetWidth: number, gap: number, stride: number): Part {
  const widest = Math.max(1, Math.min(items.length, Math.floor((targetWidth + stride - Math.max(...items.map(item => item.width))) / stride)));
  const columns = Math.ceil(items.length / Math.ceil(items.length / widest));
  const positions = new Map<string, { x: number; y: number }>();
  let y = 0;
  let width = 0;
  for (let start = 0; start < items.length; start += columns) {
    const row = items.slice(start, start + columns);
    row.forEach((item, column) => {
      positions.set(item.id, { x: column * stride, y });
      width = Math.max(width, column * stride + item.width);
    });
    y += Math.max(...row.map(item => item.height)) + gap;
  }
  return { width, height: y - gap, columns, positions };
}

interface Packed {
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
}

/** The linked parts in rows up to `rowWidth` wide, each on the next free column, then the grid of single nodes. */
function packRows(linked: readonly Part[], singles: readonly DagreItem[], rowWidth: number, gap: number, stride: number): Packed {
  const order = [...linked];
  if (singles.length) order.push(gridPart(singles, rowWidth, gap, stride));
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
    x += part.columns * stride;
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
  const stride = Math.max(...items.map(item => item.width)) + COLUMN_GAP;
  const singles = parts.filter(part => part.length === 1).map(part => part[0]);
  const linked = parts.filter(part => part.length > 1).map(part => layoutPart(part, edges, stride)).sort((a, b) => b.height - a.height);

  // The widths of rows of one, two, three ... parts in the order they are laid
  // out; without linked parts, of one, two, three ... columns of single nodes.
  const widths: number[] = [];
  let start = 0;
  if (linked.length > 0) {
    for (const part of linked) {
      widths.push(start + part.width);
      start += part.columns * stride;
    }
  } else {
    const single = Math.max(...singles.map(item => item.width));
    singles.forEach((_, index) => widths.push(index * stride + single));
  }
  const widest = linked.length > 0 ? Math.max(...linked.map(part => part.width)) : widths[0];
  const every = Math.max(1, Math.ceil(widths.length / MAX_ROW_WIDTHS));
  const candidates = widths.filter((candidate, index) => candidate >= widest && (index % every === 0 || index === widths.length - 1));

  // The zoom at which a block fits an area `aspect` wide and 1 high.
  const fit = (packed: Packed) => Math.min(aspect / Math.max(packed.width, 1), 1 / Math.max(packed.height, 1));
  let best = packRows(linked, singles, candidates[0], gap, stride);
  for (const candidate of candidates.slice(1)) {
    const packed = packRows(linked, singles, candidate, gap, stride);
    if (fit(packed) > fit(best)) best = packed;
  }
  return best.positions;
}
