// Where the view goes when the canvas changes size or a panel comes to lie
// over it (components/canvas/hooks/canvasResizeWatch.ts). Loaded with that
// watcher, once the canvas is on screen.

import { FIT_ALL, fitPadding, revealCamera, type Box, type Camera, type FrameCover } from './cameraPolicy';
import { boxOnCanvas, freeArea, inFreeArea, overlaps, type FreeArea } from './canvasFreeArea';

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
  /** The nodes and frame title bands (flow coordinates) that lay wholly in the free area before. */
  shown: readonly Box[];
  /**
   * The parts in sight (flow coordinates) of the nodes that lay only partly in
   * the free area before: a pan pushes none of them further out. Left out, a
   * pan may.
   */
  partly?: readonly Box[];
  /** What the person works on (flow coordinates): the node being edited, else the selection. */
  focus: Box | null;
  minZoom: number;
}

/** Room kept between a node moved back into sight and an edge or a corner overlay (a port sticks out of its node). */
const EDGE_ROOM = 12;

/**
 * The free area as the panel rule sees it: the minimap is no limit, since it
 * gives way itself to the nodes a panel or the console would put under it,
 * shown or folded (Fit and placement still keep its corner free). The zoom
 * buttons stay where they are, so they limit.
 */
export function panelArea(cover: FrameCover): FreeArea {
  const area = freeArea(cover);
  return { ...area, obstacles: area.obstacles.filter(corner => !corner.yields) };
}

/** A node along one axis: where it is, how far its start and its end may go, and whether it is cut at either end. */
interface Span {
  from: number;
  to: number;
  least: number;
  most: number;
  cutStart: boolean;
  cutEnd: boolean;
}

type Axis = 'x' | 'y';
const SIDES = { x: ['x', 'width', 'y', 'height'], y: ['y', 'height', 'x', 'width'] } as const;

/** Whether `obstacle` lies before the middle of the free area along `axis`, else after it. */
function startSide(axis: Axis, obstacle: Box, free: Box): boolean {
  const [start, size] = SIDES[axis];
  return obstacle[start] + obstacle[size] / 2 < free[start] + free[size] / 2;
}

/** How far `box` must move along `axis` to clear `obstacle`, with the room kept beside it. */
function clearing(axis: Axis, box: Box, obstacle: Box, free: Box): number {
  const [start, size] = SIDES[axis];
  return startSide(axis, obstacle, free)
    ? obstacle[start] + obstacle[size] + EDGE_ROOM - box[start]
    : box[start] + box[size] - (obstacle[start] - EDGE_ROOM);
}

/**
 * The boxes along one axis, each with the limits it may move to: the free
 * area's edges, less EDGE_ROOM, and every obstacle in its band across the
 * axis, on the side of the middle the obstacle lies on, wherever the box
 * itself is. A box is cut at an end beyond the edge there, or when it lies on
 * an obstacle of that side that `settles` says this axis is to clear.
 */
function spansAlong(axis: Axis, boxes: readonly Box[], free: Box, obstacles: readonly Box[], settles: (box: Box, obstacle: Box) => boolean): Span[] {
  const [start, size, crossStart, crossSize] = SIDES[axis];
  return boxes.map(box => {
    const inBand = obstacles.filter(obstacle => obstacle[crossStart] < box[crossStart] + box[crossSize]
      && box[crossStart] < obstacle[crossStart] + obstacle[crossSize]);
    const before = inBand.filter(obstacle => startSide(axis, obstacle, free));
    const after = inBand.filter(obstacle => !before.includes(obstacle));
    const cutBy = (side: readonly Box[]) => side.some(obstacle => overlaps(box, obstacle) && settles(box, obstacle));
    return {
      from: box[start],
      to: box[start] + box[size],
      least: Math.max(free[start] + EDGE_ROOM, ...before.map(obstacle => obstacle[start] + obstacle[size] + EDGE_ROOM)),
      most: Math.min(free[start] + free[size] - EDGE_ROOM, ...after.map(obstacle => obstacle[start] - EDGE_ROOM)),
      cutStart: box[start] < free[start] - 0.5 || cutBy(before),
      cutEnd: box[start] + box[size] > free[start] + free[size] + 0.5 || cutBy(after),
    };
  });
}

/**
 * How far to move the spans along one axis. The spans cut at one end move in
 * by the most any of them needs to reach its own limit, no further than the
 * other spans leave before theirs, nor than the spans in `partly` leave (a part
 * in sight is not moved further out). A move that brings none of the cut spans
 * wholly into sight is not made, nor is one when spans are cut at both ends.
 */
function keepInSpan(spans: readonly Span[], partly: readonly Span[]): number {
  const cutStart = spans.filter(span => span.cutStart);
  const cutEnd = spans.filter(span => span.cutEnd);
  const cut = cutStart.length ? cutStart : cutEnd;
  if (cut.length === 0 || (cutStart.length > 0 && cutEnd.length > 0)) return 0;
  const sign = cutStart.length ? 1 : -1;
  const need = Math.max(...cut.map(span => (sign > 0 ? span.least - span.from : span.to - span.most)));
  const room = Math.min(...[...spans.filter(span => !cut.includes(span)), ...partly]
    .map(span => Math.max(0, sign > 0 ? span.most - span.to : span.from - span.least)));
  const move = sign * Math.min(need, room);
  const back = cut.some(span => span.from + move >= span.least - EDGE_ROOM - 0.5 && span.to + move <= span.most + EDGE_ROOM + 0.5);
  return back ? move : 0;
}

const shift = (box: Box, dx: number): Box => ({ ...box, x: box.x + dx });

/**
 * The pan that keeps the nodes wholly in sight before a panel or the console
 * changed the canvas from being cut by an edge of what is left or lying under
 * the zoom buttons. A node that comes to lie on them is moved off them
 * along one axis: across when it is also cut at a side, or when moving across
 * clears it by no more than moving up or down would; else up or down, if it
 * still lies on them after the move across.
 */
function panelPan(boxes: readonly Box[], partly: readonly Box[], area: FreeArea): { dx: number; dy: number } {
  const { rect: free, obstacles } = area;
  const cutAtSide = (box: Box) => box.x < free.x - 0.5 || box.x + box.width > free.x + free.width + 0.5;
  const across = (box: Box, obstacle: Box) => cutAtSide(box)
    || clearing('x', box, obstacle, free) <= clearing('y', box, obstacle, free);
  const dx = keepInSpan(spansAlong('x', boxes, free, obstacles, across), spansAlong('x', partly, free, obstacles, () => false));
  // On the boxes as the move across leaves them, with what is cut there.
  const down = (box: Box, obstacle: Box) => !across(shift(box, -dx), obstacle);
  const dy = keepInSpan(
    spansAlong('y', boxes.map(box => shift(box, dx)), free, obstacles, down),
    spansAlong('y', partly.map(box => shift(box, dx)), free, obstacles, () => false),
  );
  return { dx, dy };
}

/**
 * Where the camera goes when the canvas changes size or a panel comes to lie
 * over it. A panel or the console that opens or closes moves nothing on the
 * screen: the graph stays where the person was looking. Two things move it,
 * each by a pan, the least it takes. The nodes and frame titles that were
 * wholly in sight are not left cut at an edge of what is left, nor under the
 * zoom buttons (wherever the node starts: one brought back from under a panel
 * stops beside them), as far as the others leave room; a pan
 * that would bring none of them back wholly is not made, so a graph wider
 * than what a panel leaves stays where it is. What the person works on, wholly
 * in sight before, is brought back into the free area when it would now lie
 * under a panel or the island, if it fits there (the minimap gives way to it
 * instead).
 * A change of the window's own size keeps the view's centre instead (across,
 * where no panel lies over the canvas). The zoom never changes.
 */
export function cameraAfterResize({ before, after, camera, windowResized, shown, partly = [], focus, minZoom }: ResizeInput): Camera {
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

  const { dx, dy } = panelPan(shown.map(box => boxOnCanvas(box, moved)), partly.map(box => boxOnCanvas(box, moved)), panelArea(after.cover));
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
