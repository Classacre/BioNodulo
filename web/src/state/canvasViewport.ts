/**
 * Where a newly added node can land, as the canvas sees it.
 *
 * Nodes used to be placed at a fixed point near the flow origin, so after
 * panning anywhere the node appeared off-screen behind whatever you were
 * looking at: "it adds it to the centre of the whole tool window so i have to
 * move to the centre and bring it to the back". A node should arrive where the
 * user is looking, and next to the nodes already there rather than on them.
 *
 * The viewport and the measured node sizes belong to React Flow, which lives
 * inside the canvas, while most add paths live in the shell. Rather than
 * thread an instance through several component layers, the canvas registers a
 * reader here and callers ask it. There is exactly one canvas, so a
 * module-level slot is honest about the cardinality.
 */
import type { PlacementRect } from '../utils/snippetPlacement';

export interface CanvasPlacementReader {
  /** The flow rectangle the user can see: the canvas's free area, clear of the panels over it and the island (utils/canvasFreeArea), less room at the top for a node's toolbar. Null before it has a size. */
  visibleRect(): PlacementRect | null;
  /** The nodes of the level on screen as flow rectangles, measured where React Flow has measured them. */
  occupiedRects(): PlacementRect[];
  /** The minimap and the zoom buttons over the view, as flow rectangles; none when left out. */
  overlayRects?(): PlacementRect[];
  /** The snap grid in flow units while snapping is on, else null. */
  snapGrid(): number | null;
}

let reader: CanvasPlacementReader | null = null;

/** Called by the canvas on mount; pass null on unmount. */
export function setCanvasPlacementReader(next: CanvasPlacementReader | null): void {
  reader = next;
}

export function getCanvasPlacementReader(): CanvasPlacementReader | null {
  return reader;
}

/** Fallback used before the canvas mounts, or in tests. */
export const DEFAULT_POSITION: [number, number] = [200, 200];

/** The centre of the visible canvas in flow coordinates. */
export function newNodePosition(): [number, number] {
  const rect = reader?.visibleRect() ?? null;
  if (!rect || !Number.isFinite(rect.x + rect.y + rect.width + rect.height)) return DEFAULT_POSITION;
  return [rect.x + rect.width / 2, rect.y + rect.height / 2];
}
