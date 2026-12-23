// One camera policy for the editor canvas. The camera moves only when the user
// asks for it (fit, focus, zoom) or when a whole workflow is opened; adding a
// node never moves it, and an automatic fit never magnifies past 100 %. A fit
// keeps the nodes clear of what lies over the canvas: the status island, the
// zoom buttons and the minimap.

import { getViewportForBounds } from '@xyflow/react';
import { overlaps } from './canvasFreeArea';

/** Fit every node: Fit view, auto-arrange, opening a template or an import. */
export const FIT_ALL = { padding: 0.1, maxZoom: 1, duration: 220 } as const;

/** Frame one node (search result, issue link, follow). */
export const FIT_NODE = { padding: 0.6, maxZoom: 1, duration: 240 } as const;

/**
 * The furthest the canvas zooms out. Low enough for Fit to show the largest
 * shipped template (ROBUST Designer, about 6,000 px tall) whole in a 1024 x 700
 * window: at 10 % its top and bottom were cut.
 */
export const MIN_ZOOM = 0.05;

/** Where an empty workflow opens: the flow origin at 100 %. */
export const DEFAULT_VIEWPORT = { x: 0, y: 0, zoom: 1 } as const;

/**
 * Whether opening a workflow should fit it. An empty workflow must not: React
 * Flow keeps a fit requested before any node is measured and runs it when the
 * first node appears, which is exactly the zoom jump on "add first node".
 */
export function shouldFitOnOpen(nodeCount: number): boolean {
  return nodeCount > 0;
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Sides {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/** The canvas a fit is made for, in pixels. */
export interface FrameCover {
  width: number;
  height: number;
  /** What lies along each edge: the status island at the bottom, a panel over a side. */
  edges: Sides;
  /** What lies in the bottom corners (the zoom buttons, the minimap), as boxes in canvas pixels. */
  corners: CornerBox[];
}

/**
 * A corner overlay's box; `yields` for the minimap, which gives way to the
 * nodes a change of the canvas would put under it by its own rule
 * (features/layout/canvasOverlayRule.ts: to its top corner, or folded away).
 */
export interface CornerBox extends Box {
  yields?: boolean;
}

/** Space kept between a node and a corner overlay. */
const CORNER_MARGIN = 8;
/** How near a node may come before the overlay counts as in its way: less than the margin, so a fit made for the margin holds. */
export const CORNER_REACH = CORNER_MARGIN - 2;

function boundsOf(boxes: readonly Box[]): Box {
  const left = Math.min(...boxes.map(box => box.x));
  const top = Math.min(...boxes.map(box => box.y));
  return {
    x: left,
    y: top,
    width: Math.max(...boxes.map(box => box.x + box.width)) - left,
    height: Math.max(...boxes.map(box => box.y + box.height)) - top,
  };
}

const px = (sides: Sides) => ({
  top: `${sides.top}px`, right: `${sides.right}px`, bottom: `${sides.bottom}px`, left: `${sides.left}px`,
} as const);

/**
 * The padding of a fit, per side, in pixels. `ratio` is React Flow's padding
 * share, kept on every side on top of what lies along that edge. When the
 * nodes (`boxes`, in flow coordinates) would then come to lie under a corner
 * overlay, the padding grows just enough to clear it: above the overlay,
 * beside it, or, when the nodes leave height to spare, by moving them up at
 * the same size; whichever leaves the nodes larger. A corner is only made room
 * for when a node would actually be under it, so a graph whose corner is
 * empty keeps the whole canvas.
 */
export function fitPadding(
  cover: FrameCover,
  ratio: number,
  boxes: readonly Box[] = [],
  zoom: { min: number; max: number } = { min: MIN_ZOOM, max: FIT_ALL.maxZoom },
): Sides {
  const share = (size: number) => Math.floor((size - size / (1 + ratio)) * 0.5);
  const base: Sides = {
    top: Math.max(share(cover.height), cover.edges.top),
    bottom: Math.max(share(cover.height), cover.edges.bottom),
    left: share(cover.width) + cover.edges.left,
    right: share(cover.width) + cover.edges.right,
  };
  const corners = cover.corners.filter(corner => corner.width > 0 && corner.height > 0);
  if (boxes.length === 0 || corners.length === 0 || cover.width <= 0 || cover.height <= 0) return base;

  const bounds = boundsOf(boxes);
  const covered = (padding: Sides) => {
    const view = getViewportForBounds(bounds, cover.width, cover.height, zoom.min, zoom.max, px(padding));
    const onScreen = boxes.map(box => ({
      x: box.x * view.zoom + view.x, y: box.y * view.zoom + view.y, width: box.width * view.zoom, height: box.height * view.zoom,
    }));
    const hit = corners.filter(corner => onScreen.some(box => overlaps(box, {
      x: corner.x - CORNER_REACH, y: corner.y - CORNER_REACH,
      width: corner.width + 2 * CORNER_REACH, height: corner.height + 2 * CORNER_REACH,
    })));
    return { hit, zoom: view.zoom };
  };

  // Each corner in the way is cleared by staying above it (below one at the
  // top) or beside it. When the nodes are lower than the room left for them,
  // moving them away from it at the same size can clear it too, as the nodes
  // over a corner need not be the outermost ones: a padding on its side that
  // takes up the spare height does that, since React Flow centres a fit and
  // moves it only to meet a padding. (Beside a corner needs no such way:
  // making room at the side costs no zoom when the width has room to spare.)
  const waysAround = (corner: Box, padding: Sides, zoom: number): Partial<Sides>[] => {
    const onLeft = corner.x + corner.width / 2 < cover.width / 2;
    const onTop = corner.y + corner.height / 2 < cover.height / 2;
    const ways: Partial<Sides>[] = [
      onTop ? { top: corner.y + corner.height + CORNER_MARGIN } : { bottom: cover.height - corner.y + CORNER_MARGIN },
      onLeft ? { left: corner.x + corner.width + CORNER_MARGIN } : { right: cover.width - corner.x + CORNER_MARGIN },
    ];
    if (onTop) {
      const down = Math.floor(cover.height - padding.bottom - bounds.height * zoom);
      if (down > padding.top) ways.push({ top: down });
    } else {
      const up = Math.floor(cover.height - padding.top - bounds.height * zoom);
      if (up > padding.bottom) ways.push({ bottom: up });
    }
    return ways;
  };
  // Making room for one corner moves the nodes, which can bring them under
  // another: every padding that still has a corner in the way is tried both
  // ways around it, one corner per round.
  let best: { padding: Sides; zoom: number; clear: boolean } | null = null;
  let trying: Sides[] = [base];
  for (let round = 0; round <= corners.length && trying.length > 0; round += 1) {
    const next: Sides[] = [];
    for (const padding of trying) {
      const result = covered(padding);
      const clear = result.hit.length === 0;
      if (!best || (clear && !best.clear) || (clear === best.clear && result.zoom > best.zoom + 1e-6)) {
        best = { padding, zoom: result.zoom, clear };
      }
      if (clear) continue;
      for (const way of waysAround(result.hit[0], padding, result.zoom)) {
        next.push({
          top: Math.max(padding.top, way.top ?? 0),
          bottom: Math.max(padding.bottom, way.bottom ?? 0),
          left: Math.max(padding.left, way.left ?? 0),
          right: Math.max(padding.right, way.right ?? 0),
        });
      }
    }
    trying = next;
  }
  return best ? best.padding : base;
}

/** `fitPadding` in the form React Flow's fit options take. */
export function fitPaddingPx(...args: Parameters<typeof fitPadding>) {
  return px(fitPadding(...args));
}

/** A camera: the flow origin on the canvas, in pixels, and the zoom. */
export interface Camera {
  x: number;
  y: number;
  zoom: number;
}

/** How far a span [from, to] must move to lie inside [min, max]; its start wins when it does not fit. */
function shiftInto(from: number, to: number, min: number, max: number): number {
  if (from < min) return min - from;
  if (to > max) return Math.max(max - to, min - from);
  return 0;
}

/**
 * The camera that brings `box` (flow coordinates; something just placed, such
 * as a paste) into sight with the least change, or null when it is in sight
 * already: wholly inside the canvas, clear of what lies along its edges and of
 * the corner overlays. A box that fits at the current zoom is moved by the
 * smallest pan that brings it in, to the margin a fit keeps, and clear of a
 * corner overlay it would come to lie under; the zoom never changes. Only a
 * box larger than the canvas lowers the zoom, as a fit capped at the current
 * zoom does; the zoom is never raised.
 */
export function revealCamera(cover: FrameCover, camera: Camera, box: Box, minZoom: number, ratio: number = FIT_ALL.padding): Camera | null {
  const corners = cover.corners.filter(corner => corner.width > 0 && corner.height > 0);
  const onScreen = (at: Camera): Box => ({
    x: box.x * at.zoom + at.x, y: box.y * at.zoom + at.y, width: box.width * at.zoom, height: box.height * at.zoom,
  });
  const underCorner = (shown: Box) => corners.find(corner => overlaps(shown, {
    x: corner.x - CORNER_REACH, y: corner.y - CORNER_REACH,
    width: corner.width + 2 * CORNER_REACH, height: corner.height + 2 * CORNER_REACH,
  }));
  const free = { left: cover.edges.left, top: cover.edges.top, right: cover.width - cover.edges.right, bottom: cover.height - cover.edges.bottom };
  const now = onScreen(camera);
  const inSight = now.x >= free.left - 0.5 && now.y >= free.top - 0.5
    && now.x + now.width <= free.right + 0.5 && now.y + now.height <= free.bottom + 0.5;
  if (inSight && !underCorner(now)) return null;

  const padding = fitPadding(cover, ratio);
  const room = { left: padding.left, top: padding.top, right: cover.width - padding.right, bottom: cover.height - padding.bottom };
  if (now.width > room.right - room.left || now.height > room.bottom - room.top) {
    const view = getViewportForBounds(box, cover.width, cover.height, minZoom, camera.zoom, px(fitPadding(cover, ratio, [box], { min: minZoom, max: camera.zoom })));
    return { x: view.x, y: view.y, zoom: Math.min(view.zoom, camera.zoom) };
  }
  const pan = (shown: Box, limits: typeof room): Camera => ({
    x: camera.x + shiftInto(shown.x, shown.x + shown.width, limits.left, limits.right),
    y: camera.y + shiftInto(shown.y, shown.y + shown.height, limits.top, limits.bottom),
    zoom: camera.zoom,
  });
  const moved = pan(now, room);
  const corner = underCorner(onScreen(moved));
  if (!corner) return moved;
  // Under a corner overlay: above it (below one at the top), or beside it,
  // whichever moves the view least; a way that has no room for the box is not taken.
  const onLeft = corner.x + corner.width / 2 < cover.width / 2;
  const onTop = corner.y + corner.height / 2 < cover.height / 2;
  const ways = [
    onTop ? { ...room, top: Math.max(room.top, corner.y + corner.height + CORNER_MARGIN) }
      : { ...room, bottom: Math.min(room.bottom, corner.y - CORNER_MARGIN) },
    onLeft ? { ...room, left: Math.max(room.left, corner.x + corner.width + CORNER_MARGIN) }
      : { ...room, right: Math.min(room.right, corner.x - CORNER_MARGIN) },
  ].filter(limits => limits.right - limits.left >= now.width && limits.bottom - limits.top >= now.height)
    .map(limits => pan(now, limits));
  const distance = (to: Camera) => Math.hypot(to.x - camera.x, to.y - camera.y);
  return ways.sort((a, b) => distance(a) - distance(b))[0] ?? moved;
}

/**
 * Frames a shared workflow once, when collaboration fills a tab that opened
 * with no nodes (joining a room, following someone, opening an invite that
 * carried no definition). The returned function is told about every remote
 * change of the node list. A tab that opened with nodes, or has gained some by
 * the time the room's arrive, and a remote change without nodes leave the
 * camera alone; the user's own edits never reach it.
 */
export function createRemoteFillFit(
  tabStartsEmpty: boolean,
  requestFit: () => void,
): (tabNodeCount: number, remoteNodeCount: number) => void {
  let armed = tabStartsEmpty;
  return (tabNodeCount, remoteNodeCount) => {
    if (!armed) return;
    if (tabNodeCount > 0) {
      armed = false;
      return;
    }
    if (remoteNodeCount === 0) return;
    armed = false;
    requestFit();
  };
}
