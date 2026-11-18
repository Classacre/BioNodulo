// Where a new node goes: the spot that was asked for when nothing is there,
// otherwise the nearest free spot to its right, then a row further down. A
// spot is free when it keeps the gap snippet placement keeps. When stepping
// finds nothing in view, snippet placement looks for a gap around the spot
// asked for, and then anywhere in view.
import type { CanvasPlacementReader } from '../../state/canvasViewport';
import type { FlowPoint } from '../../components/canvas/canvasModel';
import type { NodeMetadata, WorkflowNode, ObjectInfo } from '../../types';
import { getVisibleInputSpecs } from '../../utils/nodeInputVisibility';
import { NODE_HEADER_H, NODE_PIN_H, NODE_WIDTH, getInteractiveWidgetEntries, isInlineFileValueSpec } from '../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../utils/nodeOutputs';
import {
  findSnippetPlacement, placementOverlaps, snippetNodeSize, type PlacementRect, type PlacementSize,
} from '../../utils/snippetPlacement';

/** The space kept between two nodes, the same as snippet placement keeps. */
export const NODE_GAP = 40;

// What the node body draws (.bio-node-io and .bio-node-widgets in index.css),
// rounded up: the padding above the port rows, a one-line field with its gap,
// a text box of three lines (or a JSON box) with its gap, and the padding
// under the fields.
const PORTS_PAD = 2;
const FIELD_H = 24;
const TEXT_BOX_H = 56;
const BODY_PAD = 18;

/**
 * The size of a node the canvas has not drawn yet: the header, its input and
 * output rows side by side, and its fields. It is a little larger than the
 * node turns out, so a node placed by it is never closer to its neighbours
 * than the gap. (Snippet placement's estimate allows much more for a field, as
 * it sizes whole groups of nodes; one node would be pushed far from where it
 * was asked for.) Notes, reroutes, collapsed and resized nodes are sized as
 * snippet placement sizes them.
 */
export function newNodeSize(node: WorkflowNode, meta: NodeMetadata | null | undefined): PlacementSize {
  if (!meta || meta.visual_only || node.type === 'note' || node.type === 'reroute' || node.ui?.collapsed || node.ui?.height) {
    return snippetNodeSize(node, meta ?? undefined);
  }
  const params = node.params ?? {};
  const fields = getInteractiveWidgetEntries(meta, params);
  const fieldKeys = new Set(fields.map(field => field.key));
  const visible = getVisibleInputSpecs(meta, params);
  const inputs = Object.entries({ ...visible.required, ...visible.optional })
    .filter(([key, spec]) => !fieldKeys.has(key) || isInlineFileValueSpec(meta, key, spec)).length;
  const outputs = resolveNodeOutputs(meta, params).length;
  const fieldHeight = fields.reduce((sum, { spec }) => sum + (spec.multiline || spec.type === 'JSON' ? TEXT_BOX_H : FIELD_H), 0);
  return {
    width: node.ui?.width ?? NODE_WIDTH,
    height: NODE_HEADER_H + PORTS_PAD + Math.max(inputs, outputs) * NODE_PIN_H + fieldHeight + BODY_PAD,
  };
}
// Enough columns and rows to cover any canvas a node fits in more than once.
const MAX_STEPS = 64;

export interface FreePositionOptions {
  /** Snap to this grid (flow units); null or undefined leaves positions unsnapped. */
  grid?: number | null;
}

/**
 * A position for a node of `size` at `desired` or as near to it as is free.
 * Steps go right by the node's width plus the gap and, at the right edge of
 * `visible`, on to the next row down from the desired column.
 */
export function findFreePosition(
  desired: FlowPoint,
  size: PlacementSize,
  occupied: readonly PlacementRect[],
  visible: PlacementRect | null,
  { grid }: FreePositionOptions = {},
): FlowPoint {
  const step = grid && grid > 0 ? grid : 0;
  const snap = (value: number) => (step ? Math.round(value / step) * step : Math.round(value));
  const stride = (value: number) => (step ? Math.ceil(value / step) * step : Math.ceil(value));
  const isFree = (x: number, y: number) => !occupied.some(rect => placementOverlaps({ x, y, ...size }, rect));
  const start = { x: snap(desired.x), y: snap(desired.y) };
  if (isFree(start.x, start.y)) return start;

  const dx = stride(size.width + NODE_GAP);
  const dy = stride(size.height + NODE_GAP);
  const right = visible ? visible.x + visible.width : Infinity;
  const bottom = visible ? visible.y + visible.height : Infinity;
  for (let row = 0; row < MAX_STEPS; row += 1) {
    const y = start.y + row * dy;
    if (row > 0 && y + size.height > bottom) break;
    for (let column = row === 0 ? 1 : 0; column < MAX_STEPS; column += 1) {
      const x = start.x + column * dx;
      if (column > 0 && x + size.width > right) break;
      if (isFree(x, y)) return { x, y };
    }
  }
  if (!visible) return start;
  const inView = (x: number, y: number) => x >= visible.x && y >= visible.y
    && x + size.width <= visible.x + visible.width && y + size.height <= visible.y + visible.height;
  const settle = (point: { x: number; y: number }) => {
    const snapped = { x: snap(point.x), y: snap(point.y) };
    return isFree(snapped.x, snapped.y) ? snapped : { x: Math.round(point.x), y: Math.round(point.y) };
  };
  // Snippet placement searches the gaps around the centre of the area it is
  // given: centred on the spot asked for, that is the nearest gap to it.
  const centre = { x: desired.x + size.width / 2, y: desired.y + size.height / 2 };
  const halfWidth = Math.max(size.width / 2 + NODE_GAP, Math.min(centre.x - visible.x, visible.x + visible.width - centre.x));
  const halfHeight = Math.max(size.height / 2 + NODE_GAP, Math.min(centre.y - visible.y, visible.y + visible.height - centre.y));
  const near = settle(findSnippetPlacement([...occupied], size, {
    x: centre.x - halfWidth, y: centre.y - halfHeight, width: halfWidth * 2, height: halfHeight * 2,
  }));
  if (isFree(near.x, near.y) && inView(near.x, near.y)) return near;
  return settle(findSnippetPlacement([...occupied], size, visible));
}

interface PlacementReaderInput {
  /** The canvas element; side panels docked over it set --left-panel-inset and --right-panel-inset. */
  host: () => HTMLElement | null;
  screenToFlow: (point: { x: number; y: number }) => FlowPoint;
  /** The nodes of the level on screen, positions absolute. */
  nodes: () => readonly WorkflowNode[];
  objectInfo: () => ObjectInfo;
  /** What React Flow measured for a node, if it has. */
  measured: (id: string) => PlacementSize | undefined;
  snapGrid: () => number | null;
}

function inset(style: CSSStyleDeclaration, name: string): number {
  const value = parseFloat(style.getPropertyValue(name));
  return Number.isFinite(value) && value > 0 ? value : 0;
}

/** The reader the canvas registers with setCanvasPlacementReader. */
export function createCanvasPlacementReader(input: PlacementReaderInput): CanvasPlacementReader {
  return {
    visibleRect() {
      const host = input.host();
      const bounds = host?.getBoundingClientRect();
      if (!host || !bounds || !bounds.width || !bounds.height) return null;
      const style = getComputedStyle(host);
      const left = Math.min(bounds.right - 1, bounds.left + inset(style, '--left-panel-inset'));
      const right = Math.max(left + 1, bounds.right - inset(style, '--right-panel-inset'));
      const topLeft = input.screenToFlow({ x: left, y: bounds.top });
      const bottomRight = input.screenToFlow({ x: right, y: bounds.bottom });
      return { x: topLeft.x, y: topLeft.y, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y };
    },
    occupiedRects() {
      const catalogue = input.objectInfo();
      // A group frame is there to hold nodes, so it does not keep one out.
      return input.nodes().filter(node => node.type !== 'group').map(node => ({
        x: node.position[0],
        y: node.position[1],
        ...snippetNodeSize(node, catalogue[node.type] ?? node.node_info, input.measured(node.id)),
      }));
    },
    snapGrid: input.snapGrid,
  };
}
