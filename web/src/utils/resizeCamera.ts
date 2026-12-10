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

/**
 * How far to move spans (the nodes along one axis) so that none is cut at
 * an end of [min, max]: a span cut at the start comes back in as far as the
 * spans whole at the other end leave room, else one cut at the end does, the
 * same way. A cut at both ends leaves them where they are.
 */
function keepInSpan(spans: readonly (readonly [number, number])[], min: number, max: number): number {
  const cutStart = spans.filter(([from]) => from < min - 0.5);
  const cutEnd = spans.filter(([, to]) => to > max + 0.5);
  if (cutStart.length > 0 && cutEnd.length > 0) return 0;
  if (cutStart.length > 0) {
    const whole = spans.filter(([, to]) => to <= max + 0.5).map(([, to]) => to);
    const room = whole.length > 0 ? max - Math.max(...whole) : 0;
    return Math.max(0, Math.min(min - Math.min(...cutStart.map(([from]) => from)), room));
  }
  if (cutEnd.length > 0) {
    const whole = spans.filter(([from]) => from >= min - 0.5).map(([from]) => from);
    const room = whole.length > 0 ? Math.min(...whole) - min : 0;
    return -Math.max(0, Math.min(Math.max(...cutEnd.map(([, to]) => to)) - max, room));
  }
  return 0;
}

/**
 * Where the camera goes when the canvas changes size or a panel comes to lie
 * over it. A panel or the console that opens or closes moves nothing on the
 * screen: the graph stays where the person was looking. Two things move it,
 * each by the least it takes. The nodes that were wholly in sight are not
 * cut at an edge of what is left while there is room: a node that would be
 * cut at the left edge (a panel opening on the left) comes back in as far as
 * the nodes at the right leave room, else one cut at the right edge or at the
 * bottom (a panel on the right, the console) does, the same way. What the
 * person works on, wholly in sight before, is brought back into the free
 * area when it would now lie under a panel or the island, if it fits there
 * (the minimap gives way to it instead).
 * A change of the window's own size keeps the view's centre instead, where no
 * panel lies over the canvas. The zoom never changes.
 */
export function cameraAfterResize({ before, after, camera, windowResized, shown, focus, minZoom }: ResizeInput): Camera {
  const covered = (frame: CanvasFrame) => frame.cover.edges.left > 0 || frame.cover.edges.right > 0;
  if (windowResized && !covered(before) && !covered(after)) {
    return {
      x: camera.x + (after.cover.width - before.cover.width) / 2,
      y: camera.y + (after.cover.height - before.cover.height) / 2,
      zoom: camera.zoom,
    };
  }
  let moved: Camera = { x: camera.x + before.origin.x - after.origin.x, y: camera.y + before.origin.y - after.origin.y, zoom: camera.zoom };

  const free = freeArea(after.cover).rect;
  const onCanvas = shown.map(box => boxOnCanvas(box, moved));
  const dx = keepInSpan(onCanvas.map(item => [item.x, item.x + item.width]), free.x, free.x + free.width);
  const dy = keepInSpan(onCanvas.map(item => [item.y, item.y + item.height]), free.y, free.y + free.height);
  moved = { ...moved, x: moved.x + dx, y: moved.y + dy };

  // The corner overlays give way to what the person works on themselves
  // (features/layout/canvasOverlays.ts): only the edges count here.
  const edgesOnly = (cover: FrameCover): FrameCover => ({ ...cover, corners: [] });
  if (!focus || !inFreeArea(freeArea(edgesOnly(before.cover)), boxOnCanvas(focus, camera))) return moved;
  const cover = edgesOnly(after.cover);
  const now = boxOnCanvas(focus, moved);
  if (inFreeArea(freeArea(cover), now)) return moved;
  const fits = (ratio: number) => {
    const padding = fitPadding(cover, ratio);
    return now.width <= cover.width - padding.left - padding.right && now.height <= cover.height - padding.top - padding.bottom;
  };
  const ratio = fits(FIT_ALL.padding) ? FIT_ALL.padding : fits(0) ? 0 : null;
  if (ratio === null) return moved;
  const target = revealCamera(cover, moved, focus, minZoom, ratio);
  return target && target.zoom === moved.zoom ? target : moved;
}
