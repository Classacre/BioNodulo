// Where the view goes when the canvas changes size or a panel comes to lie
// over it (components/canvas/hooks/canvasResizeWatch.ts). Loaded with that
// watcher, once the canvas is on screen.

import { FIT_ALL, fitPadding, revealCamera, type Box, type Camera, type FrameCover } from './cameraPolicy';
import { boxOnCanvas, freeArea, inFreeArea } from './canvasFreeArea';

/** The canvas before or after a change of its size or of what lies over it. */
export interface CanvasFrame {
  /** Where the canvas's top-left corner is on the page. */
  origin: { x: number; y: number };
  cover: FrameCover;
}

export interface ResizeInput {
  before: CanvasFrame;
  after: CanvasFrame;
  camera: Camera;
  /** The window itself changed size; else a panel or the console did. */
  windowResized: boolean;
  /** The nodes (flow coordinates) that lay wholly in the free area before. */
  shown: readonly Box[];
  /** What the person works on (flow coordinates): the node being edited, else the selection. */
  focus: Box | null;
  minZoom: number;
}

/** Room kept between a node moved back into sight and an edge or a corner overlay (a port sticks out of its node). */
const EDGE_ROOM = 12;

/** A node along one axis: where it is, and how far its start and its end may go before an edge or an overlay. */
interface Span {
  from: number;
  to: number;
  least: number;
  most: number;
}

/**
 * How far to move spans (the nodes along one axis) so that none is cut at an
 * end of [min, max]: the spans cut at the start come back in, a little clear
 * of the edge, as far as the other spans leave room before their own limit
 * (the far edge, or an overlay in their way), else those cut at the end do,
 * the same way. A cut at both ends leaves them where they are.
 */
function keepInSpan(spans: readonly Span[], min: number, max: number): number {
  const cutStart = spans.filter(span => span.from < min - 0.5);
  const cutEnd = spans.filter(span => span.to > max + 0.5);
  if (cutStart.length > 0 && cutEnd.length > 0) return 0;
  if (cutStart.length > 0) {
    const need = min + EDGE_ROOM - Math.min(...cutStart.map(span => span.from));
    const room = Math.min(...spans.filter(span => !cutStart.includes(span)).map(span => span.most - span.to));
    return Math.max(0, Math.min(need, Number.isFinite(room) ? room : need));
  }
  if (cutEnd.length > 0) {
    const need = Math.max(...cutEnd.map(span => span.to)) - (max - EDGE_ROOM);
    const room = Math.min(...spans.filter(span => !cutEnd.includes(span)).map(span => span.from - span.least));
    return -Math.max(0, Math.min(need, Number.isFinite(room) ? room : need));
  }
  return 0;
}

/**
 * The nodes along one axis, each with the limits it may move to: the free
 * area's edges, less EDGE_ROOM, or a corner overlay that lies across its path.
 */
function spansAlong(axis: 'x' | 'y', boxes: readonly Box[], free: Box, obstacles: readonly Box[]): Span[] {
  const [start, size, crossStart, crossSize] = axis === 'x'
    ? ['x', 'width', 'y', 'height'] as const : ['y', 'height', 'x', 'width'] as const;
  const middle = free[start] + free[size] / 2;
  return boxes.map(box => {
    const inPath = obstacles.filter(obstacle => obstacle[crossStart] < box[crossStart] + box[crossSize]
      && box[crossStart] < obstacle[crossStart] + obstacle[crossSize]);
    const before = inPath.filter(obstacle => obstacle[start] + obstacle[size] / 2 < middle && obstacle[start] + obstacle[size] <= box[start]);
    const after = inPath.filter(obstacle => obstacle[start] + obstacle[size] / 2 >= middle && obstacle[start] >= box[start] + box[size]);
    return {
      from: box[start],
      to: box[start] + box[size],
      least: Math.max(free[start] + EDGE_ROOM, ...before.map(obstacle => obstacle[start] + obstacle[size] + EDGE_ROOM)),
      most: Math.min(free[start] + free[size] - EDGE_ROOM, ...after.map(obstacle => obstacle[start] - EDGE_ROOM)),
    };
  });
}

/**
 * Where the camera goes when the canvas changes size or a panel comes to lie
 * over it. A panel or the console that opens or closes moves nothing on the
 * screen: the graph stays where the person was looking. Two things move it,
 * each by the least it takes. The nodes that were wholly in sight are not
 * cut at an edge of what is left while there is room: a node that would be
 * cut at the left edge (a panel opening on the left) comes back in as far as
 * the nodes at the right leave room, without going under an overlay in a
 * corner, else one cut at the right edge or at the bottom (a panel on the
 * right, the console) does, the same way. What the
 * person works on, wholly in sight before, is brought back into the free
 * area when it would now lie under a panel or the island, if it fits there
 * (the minimap gives way to it instead).
 * A change of the window's own size keeps the view's centre instead (across,
 * where no panel lies over the canvas). The zoom never changes.
 */
export function cameraAfterResize({ before, after, camera, windowResized, shown, focus, minZoom }: ResizeInput): Camera {
  // The window's own size: the view keeps its centre, across where a panel
  // lies over the canvas in its place on the screen.
  if (windowResized) {
    const covered = (frame: CanvasFrame) => frame.cover.edges.left > 0 || frame.cover.edges.right > 0;
    return {
      x: camera.x + (covered(before) || covered(after) ? before.origin.x - after.origin.x : (after.cover.width - before.cover.width) / 2),
      y: camera.y + (after.cover.height - before.cover.height) / 2,
      zoom: camera.zoom,
    };
  }
  let moved: Camera = { x: camera.x + before.origin.x - after.origin.x, y: camera.y + before.origin.y - after.origin.y, zoom: camera.zoom };

  const { rect: free, obstacles } = freeArea(after.cover);
  const onCanvas = shown.map(box => boxOnCanvas(box, moved));
  const dx = keepInSpan(spansAlong('x', onCanvas, free, obstacles), free.x, free.x + free.width);
  const dy = keepInSpan(spansAlong('y', onCanvas, free, obstacles), free.y, free.y + free.height);
  moved = { ...moved, x: moved.x + dx, y: moved.y + dy };

  // What changed is what can cover it: across, a panel; down, the console.
  // (The corner overlays give way to it themselves, features/layout/canvasOverlays.ts,
  // and the island along the bottom was there before.)
  const across = before.cover.width !== after.cover.width || before.origin.x !== after.origin.x
    || before.cover.edges.left !== after.cover.edges.left || before.cover.edges.right !== after.cover.edges.right;
  const down = before.cover.height !== after.cover.height || before.origin.y !== after.origin.y;
  const changed = (cover: FrameCover): FrameCover => ({
    ...cover,
    corners: [],
    edges: {
      top: 0,
      left: across ? cover.edges.left : 0,
      right: across ? cover.edges.right : 0,
      bottom: down ? cover.edges.bottom : 0,
    },
  });
  if (!focus || !inFreeArea(freeArea(changed(before.cover)), boxOnCanvas(focus, camera))) return moved;
  const cover = changed(after.cover);
  const now = boxOnCanvas(focus, moved);
  if (inFreeArea(freeArea(cover), now)) return moved;
  const fits = (ratio: number) => {
    const padding = fitPadding(cover, ratio);
    return now.width <= cover.width - padding.left - padding.right && now.height <= cover.height - padding.top - padding.bottom;
  };
  const ratio = fits(FIT_ALL.padding) ? FIT_ALL.padding : fits(0) ? 0 : null;
  if (ratio === null) return moved;
  const target = revealCamera(cover, moved, focus, minZoom, ratio);
  if (!target || target.zoom !== moved.zoom) return moved;
  return { x: across ? target.x : moved.x, y: down ? target.y : moved.y, zoom: moved.zoom };
}
