// Where the camera lands when a template opens. Fitting a large template
// whole shrinks it to a zoom nobody can read, so a template that carries a
// note opens on the note at a readable zoom, and one without a note is never
// shown smaller than NO_NOTE_MIN_ZOOM.

import type { CanvasArea, NodeBox } from '../../components/canvas/canvasModel';
import { FIT_ALL } from '../../utils/cameraPolicy';

/** The smallest zoom at which a note's text is comfortably readable. */
export const NOTE_MIN_ZOOM = 0.75;
/** The smallest zoom a template without a note opens at. */
export const NO_NOTE_MIN_ZOOM = 0.6;
/** How far inside the canvas's top-left corner an anchored node sits, in pixels. */
export const LANDING_MARGIN = 24;

export interface LandingViewport {
  x: number;
  y: number;
  zoom: number;
}

/**
 * The note a template opens on: the one nearest the top-left corner of the
 * graph, where a template's description sits (the largest template has eleven
 * notes; its overview is the top-left one).
 */
function landingNote(nodes: NodeBox[], minX: number, minY: number): NodeBox | null {
  let best: NodeBox | null = null;
  for (const node of nodes) {
    if (node.type !== 'note') continue;
    if (!best || node.x - minX + node.y - minY < best.x - minX + best.y - minY) best = node;
  }
  return best;
}

/**
 * The camera for a template that has just been opened. Every node fits when
 * that keeps the zoom readable: at least NOTE_MIN_ZOOM when there is a note,
 * NO_NOTE_MIN_ZOOM when there is none, and never above FIT_ALL.maxZoom.
 * Otherwise the note's top-left corner sits LANDING_MARGIN inside the visible
 * canvas at NOTE_MIN_ZOOM, or, without a note, the left-most node does, at
 * NO_NOTE_MIN_ZOOM and centred vertically. Null when there is nothing to show.
 */
export function landingViewport(nodes: NodeBox[], area: CanvasArea): LandingViewport | null {
  if (nodes.length === 0 || area.width <= 0 || area.height <= 0) return null;
  const minX = Math.min(...nodes.map(node => node.x));
  const minY = Math.min(...nodes.map(node => node.y));
  const width = Math.max(1, Math.max(...nodes.map(node => node.x + node.width)) - minX);
  const height = Math.max(1, Math.max(...nodes.map(node => node.y + node.height)) - minY);
  const fitZoom = Math.min(
    FIT_ALL.maxZoom,
    area.width / (width * (1 + FIT_ALL.padding)),
    area.height / (height * (1 + FIT_ALL.padding)),
  );

  const note = landingNote(nodes, minX, minY);
  const floor = note ? NOTE_MIN_ZOOM : NO_NOTE_MIN_ZOOM;
  if (fitZoom >= floor) {
    return {
      zoom: fitZoom,
      x: area.left + (area.width - width * fitZoom) / 2 - minX * fitZoom,
      y: area.top + (area.height - height * fitZoom) / 2 - minY * fitZoom,
    };
  }
  if (note) {
    return {
      zoom: NOTE_MIN_ZOOM,
      x: area.left + LANDING_MARGIN - note.x * NOTE_MIN_ZOOM,
      y: area.top + LANDING_MARGIN - note.y * NOTE_MIN_ZOOM,
    };
  }
  const leftMost = nodes.reduce((best, node) => (node.x < best.x ? node : best));
  return {
    zoom: NO_NOTE_MIN_ZOOM,
    x: area.left + LANDING_MARGIN - leftMost.x * NO_NOTE_MIN_ZOOM,
    y: area.top + area.height / 2 - (leftMost.y + leftMost.height / 2) * NO_NOTE_MIN_ZOOM,
  };
}
