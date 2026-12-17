// Where a new node goes: the spot that was asked for when nothing is there,
// otherwise the nearest free spot to its right, then a row further down. A
// spot is free when it keeps the gap snippet placement keeps. When stepping
// finds nothing in view, snippet placement looks for a gap around the spot
// asked for, and then anywhere in view.
import type { CanvasPlacementReader } from '../../state/canvasViewport';
import type { FlowPoint } from '../../components/canvas/canvasModel';
import type { NodeMetadata, WorkflowEdge, WorkflowNode, ObjectInfo } from '../../types';
import {
  findSnippetPlacement, placementOverlaps, snippetNodeSize, type PlacementRect, type PlacementSize,
} from '../../utils/snippetPlacement';
import { estimateNodeHeight } from '../../utils/workflowThumbnail';
import { freeArea, measureCanvasCover } from '../../utils/canvasFreeArea';

/** The space kept between two nodes, the same as snippet placement keeps. */
export const NODE_GAP = 40;

/**
 * The size of a node the canvas has not drawn yet, as the node body will draw
 * it: the parameters it shows at the current density with "N more" and
 * "Advanced" closed, not every field it has. The height is the editor's one
 * estimate (estimateNodeHeight), which is never shorter than the drawn node,
 * so a node placed by it keeps the gap to its neighbours, and a frame it lands
 * in takes it by the half rule and grows only as far as it is drawn.
 * `linked` are the parameters a link already feeds. The width is the one
 * snippet placement gives (a note's, a reroute's, or the node's own).
 */
export function newNodeSize(node: WorkflowNode, meta: NodeMetadata | null | undefined, linked: readonly string[] = []): PlacementSize {
  return { width: snippetNodeSize(node, meta ?? undefined).width, height: estimateNodeHeight(node, meta ?? null, linked) };
}

/** The inputs of `nodeId` that one of `edges` feeds. */
export function linkedInputs(edges: readonly WorkflowEdge[], nodeId: string): string[] {
  return edges.filter(edge => edge.to.node === nodeId).map(edge => edge.to.input);
}
// Enough columns and rows to cover any canvas a node fits in more than once.
const MAX_STEPS = 64;

export interface FreePositionOptions {
  /** Snap to this grid (flow units); null or undefined leaves positions unsnapped. */
  grid?: number | null;
  /** What lies over the view (the minimap, the zoom buttons): a node is not placed under it. */
  overlays?: readonly PlacementRect[];
}

/** The space kept between a node and an overlay: a node may come close, as it may to the edge of the view. */
const OVERLAY_MARGIN = 8;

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
  { grid, overlays = [] }: FreePositionOptions = {},
): FlowPoint {
  const step = grid && grid > 0 ? grid : 0;
  const snap = (value: number) => (step ? Math.round(value / step) * step : Math.round(value));
  const stride = (value: number) => (step ? Math.ceil(value / step) * step : Math.ceil(value));
  const isFree = (x: number, y: number) => !occupied.some(rect => placementOverlaps({ x, y, ...size }, rect))
    && !overlays.some(rect => placementOverlaps({ x, y, ...size }, rect, OVERLAY_MARGIN));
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
  const taken = [...occupied, ...overlays];
  const near = settle(findSnippetPlacement(taken, size, {
    x: centre.x - halfWidth, y: centre.y - halfHeight, width: halfWidth * 2, height: halfHeight * 2,
  }));
  if (isFree(near.x, near.y) && inView(near.x, near.y)) return near;
  return settle(findSnippetPlacement(taken, size, visible));
}

interface PlacementReaderInput {
  /** The canvas element: what is in view is its free area (see measureCanvasCover). */
  host: () => HTMLElement | null;
  screenToFlow: (point: { x: number; y: number }) => FlowPoint;
  /** The nodes of the level on screen, positions absolute. */
  nodes: () => readonly WorkflowNode[];
  objectInfo: () => ObjectInfo;
  /** What React Flow measured for a node, if it has. */
  measured: (id: string) => PlacementSize | undefined;
  snapGrid: () => number | null;
}

/**
 * Room kept free at the top of the view, in pixels: a node placed there has
 * its selection toolbar above it, which the top of the canvas would cut.
 */
export const TOP_INSET = 44;

/** The reader the canvas registers with setCanvasPlacementReader. */
export function createCanvasPlacementReader(input: PlacementReaderInput): CanvasPlacementReader {
  // A box in canvas pixels as a rectangle in flow coordinates.
  const inFlow = (bounds: DOMRect, box: PlacementRect): PlacementRect => {
    const topLeft = input.screenToFlow({ x: bounds.left + box.x, y: bounds.top + box.y });
    const bottomRight = input.screenToFlow({ x: bounds.left + box.x + Math.max(1, box.width), y: bounds.top + box.y + Math.max(1, box.height) });
    return { x: topLeft.x, y: topLeft.y, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y };
  };
  const freeOnScreen = () => {
    const host = input.host();
    const bounds = host?.getBoundingClientRect();
    if (!host || !bounds || !bounds.width || !bounds.height) return null;
    return { bounds, area: freeArea(measureCanvasCover(host)) };
  };
  return {
    visibleRect() {
      const free = freeOnScreen();
      if (!free) return null;
      const { rect } = free.area;
      const inset = Math.min(TOP_INSET, rect.height / 4);
      return inFlow(free.bounds, { ...rect, y: rect.y + inset, height: rect.height - inset });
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
    // The minimap and the zoom buttons lie over the view: a node placed under them could not be seen.
    overlayRects() {
      const free = freeOnScreen();
      return free ? free.area.obstacles.map(box => inFlow(free.bounds, box)) : [];
    },
    snapGrid: input.snapGrid,
  };
}
