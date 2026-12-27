// Which part of the canvas is free: the canvas less what lies over it. A panel
// lying over a side (a narrow window), the status island along the bottom and
// the path bar of an open subgraph along the top are edges; the zoom buttons and the minimap are boxes in the corners. Fit,
// Locate, the reveal after a refused run, where a new node or Quick Add lands,
// and the view kept when a panel opens all ask this one question.

import type { Box, Camera, CornerBox, FrameCover } from './cameraPolicy';

/** The free part of the canvas, in canvas pixels (or flow units, see freeAreaInFlow). */
export interface FreeArea {
  /** The canvas less the edges. */
  rect: Box;
  /** What lies inside `rect` all the same: the corner overlays. */
  obstacles: Box[];
}

function inset(style: CSSStyleDeclaration | null, name: string): number {
  const value = parseFloat(style?.getPropertyValue(name) ?? '');
  return Number.isFinite(value) && value > 0 ? value : 0;
}

/**
 * What lies over the canvas element `host`, measured on the page: the panels
 * lying over its sides (--left-panel-inset, --right-panel-inset), the status
 * island at the bottom, the path bar of an open subgraph at the top, and the zoom buttons and the minimap in its corners;
 * the minimap's box is marked `yields`. A canvas that is not laid out yet
 * counts as the window.
 */
export function measureCanvasCover(host: HTMLElement | null): FrameCover {
  const box = host?.getBoundingClientRect();
  const style = host ? getComputedStyle(host) : null;
  const clearance = (selector: string) => {
    const element = document.querySelector(selector)?.getBoundingClientRect();
    if (!box || !element || element.height <= 0) return 0;
    return Math.max(0, box.bottom - element.top) + 12;
  };
  // The path bar is there only inside a subgraph.
  const pathBar = host?.querySelector('.subgraph-breadcrumb')?.getBoundingClientRect();
  const corners = host && box
    ? Array.from(host.querySelectorAll('.react-flow__controls, .react-flow__minimap'), element => {
      const rect = element.getBoundingClientRect();
      const corner: CornerBox = { x: rect.left - box.left, y: rect.top - box.top, width: rect.width, height: rect.height };
      if (element.classList.contains('react-flow__minimap')) corner.yields = true;
      return corner;
    })
    : [];
  return {
    width: box?.width || window.innerWidth,
    height: box?.height || window.innerHeight,
    edges: {
      top: box && pathBar && pathBar.height > 0 ? Math.max(0, pathBar.bottom - box.top) + 12 : 0,
      bottom: clearance('.island'),
      left: inset(style, '--left-panel-inset'),
      right: inset(style, '--right-panel-inset'),
    },
    corners,
  };
}

/** The free part of a canvas that `cover` lies over, in canvas pixels. */
export function freeArea(cover: FrameCover): FreeArea {
  const { width, height, edges } = cover;
  const rect = {
    x: edges.left,
    y: edges.top,
    width: Math.max(0, width - edges.left - edges.right),
    height: Math.max(0, height - edges.top - edges.bottom),
  };
  const obstacles = cover.corners.filter(corner => corner.width > 0 && corner.height > 0 && overlaps(corner, rect));
  return { rect, obstacles };
}

export function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

/** `box` (flow coordinates) where `camera` draws it on the canvas. */
export function boxOnCanvas(box: Box, camera: Camera): Box {
  return { x: box.x * camera.zoom + camera.x, y: box.y * camera.zoom + camera.y, width: box.width * camera.zoom, height: box.height * camera.zoom };
}

/** `box` (canvas pixels) in flow coordinates under `camera`. */
export function boxInFlow(box: Box, camera: Camera): Box {
  return { x: (box.x - camera.x) / camera.zoom, y: (box.y - camera.y) / camera.zoom, width: box.width / camera.zoom, height: box.height / camera.zoom };
}

/** The free area in flow coordinates, as `camera` shows it. */
export function freeAreaInFlow(area: FreeArea, camera: Camera): FreeArea {
  return { rect: boxInFlow(area.rect, camera), obstacles: area.obstacles.map(obstacle => boxInFlow(obstacle, camera)) };
}

/** Whether `box` lies wholly in the free area and on no obstacle (same coordinates as the area; half a pixel of give). */
export function inFreeArea(area: FreeArea, box: Box): boolean {
  const { rect } = area;
  const inside = box.x >= rect.x - 0.5 && box.y >= rect.y - 0.5
    && box.x + box.width <= rect.x + rect.width + 0.5 && box.y + box.height <= rect.y + rect.height + 0.5;
  return inside && !area.obstacles.some(obstacle => overlaps(box, obstacle));
}
