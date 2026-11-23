// One camera policy for the editor canvas. The camera moves only when the user
// asks for it (fit, focus, zoom) or when a whole workflow is opened; adding a
// node never moves it, and an automatic fit never magnifies past 100 %. A fit
// keeps the nodes clear of what lies over the canvas: banners, the status
// island, the zoom buttons and the minimap.

import { getViewportForBounds } from '@xyflow/react';

/** Fit every node: Fit view, auto-arrange, opening a template or an import. */
export const FIT_ALL = { padding: 0.1, maxZoom: 1, duration: 220 } as const;

/** Frame one node (search result, issue link, follow). */
export const FIT_NODE = { padding: 0.6, maxZoom: 1, duration: 240 } as const;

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
  /** What lies along each edge: banners at the top, the status island at the bottom, a panel over a side. */
  edges: Sides;
  /** What lies in the bottom corners (the zoom buttons, the minimap), as boxes in canvas pixels. */
  corners: Box[];
}

/** Space kept between a node and a corner overlay. */
const CORNER_MARGIN = 8;
/** How near a node may come before the overlay counts as in its way: less than the margin, so a fit made for the margin holds. */
const CORNER_REACH = CORNER_MARGIN - 2;

function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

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
  zoom: { min: number; max: number } = { min: 0.1, max: FIT_ALL.maxZoom },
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

  // Each corner in the way is cleared by staying above it or beside it. When
  // the nodes are lower than the room left for them, moving them up at the
  // same size can clear it too, as the nodes over a corner need not be the
  // lowest ones: a bottom padding that takes up the spare height does that,
  // since React Flow centres a fit and moves it only to meet a padding. (Beside
  // a corner needs no such way: making room at the side costs no zoom when
  // the width has room to spare.)
  const waysAround = (corner: Box, padding: Sides, zoom: number): Partial<Sides>[] => {
    const onLeft = corner.x + corner.width / 2 < cover.width / 2;
    const ways: Partial<Sides>[] = [
      { bottom: cover.height - corner.y + CORNER_MARGIN },
      onLeft ? { left: corner.x + corner.width + CORNER_MARGIN } : { right: cover.width - corner.x + CORNER_MARGIN },
    ];
    const up = Math.floor(cover.height - padding.top - bounds.height * zoom);
    if (up > padding.bottom) ways.push({ bottom: up });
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
          top: padding.top,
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
