import { describe, expect, it } from 'vitest';
import type { CanvasArea, NodeBox } from '../components/canvas/canvasModel';
import {
  LANDING_MARGIN, landingViewport, NO_NOTE_MIN_ZOOM, NOTE_MIN_ZOOM,
} from '../features/templates/templateLanding';

const AREA: CanvasArea = { left: 340, top: 0, width: 1044, height: 780 };

function box(id: string, x: number, y: number, type = 'tool', width = 240, height = 160): NodeBox {
  return { id, type, x, y, width, height };
}

/** Where a flow point lands on the canvas for a viewport. */
function onScreen(viewport: { x: number; y: number; zoom: number }, x: number, y: number) {
  return { x: x * viewport.zoom + viewport.x, y: y * viewport.zoom + viewport.y };
}

function inside(viewport: { x: number; y: number; zoom: number }, node: NodeBox, area: CanvasArea) {
  const topLeft = onScreen(viewport, node.x, node.y);
  const bottomRight = onScreen(viewport, node.x + node.width, node.y + node.height);
  return topLeft.x >= area.left && topLeft.y >= area.top
    && bottomRight.x <= area.left + area.width && bottomRight.y <= area.top + area.height;
}

describe('where a template opens', () => {
  it('opens a large template on its note, at a readable zoom', () => {
    const note = box('note_overview', -300, 80, 'note', 300, 220);
    const nodes = [note, ...Array.from({ length: 30 }, (_, i) => box(`n${i}`, (i % 6) * 420, Math.floor(i / 6) * 320))];
    const viewport = landingViewport(nodes, AREA)!;
    expect(viewport.zoom).toBe(NOTE_MIN_ZOOM);
    expect(onScreen(viewport, note.x, note.y)).toEqual({ x: AREA.left + LANDING_MARGIN, y: AREA.top + LANDING_MARGIN });
    expect(inside(viewport, note, AREA)).toBe(true);
  });

  it('opens on the note nearest the top-left corner when there are several', () => {
    const overview = box('note_overview', -1620, 40, 'note');
    const nodes = [box('gate_halt', 60, 260, 'note'), overview, box('n1', 900, 6200), box('note_pod5', 560, 1400, 'note')];
    const viewport = landingViewport(nodes, AREA)!;
    expect(onScreen(viewport, overview.x, overview.y)).toEqual({ x: AREA.left + LANDING_MARGIN, y: AREA.top + LANDING_MARGIN });
  });

  it('fits a template that is readable whole, centred and never above 100 %', () => {
    const nodes = [box('note', 0, 0, 'note', 220, 200), box('a', 300, 0), box('b', 600, 100)];
    const viewport = landingViewport(nodes, AREA)!;
    expect(viewport.zoom).toBe(1);
    for (const node of nodes) expect(inside(viewport, node, AREA)).toBe(true);
    const left = onScreen(viewport, 0, 0).x - AREA.left;
    const right = AREA.left + AREA.width - onScreen(viewport, 840, 0).x;
    expect(left).toBeCloseTo(right, 5);
  });

  it('never opens a large template without a note below 0.6, anchored on its left-most node', () => {
    const nodes = Array.from({ length: 60 }, (_, i) => box(`n${i}`, (i % 10) * 420 - 500, Math.floor(i / 10) * 320));
    const viewport = landingViewport(nodes, AREA)!;
    expect(viewport.zoom).toBe(NO_NOTE_MIN_ZOOM);
    const leftMost = nodes[0];
    const corner = onScreen(viewport, leftMost.x, leftMost.y + leftMost.height / 2);
    expect(corner.x).toBe(AREA.left + LANDING_MARGIN);
    expect(corner.y).toBeCloseTo(AREA.top + AREA.height / 2, 5);
  });

  it('fits a template with a note at the fit zoom when that is readable', () => {
    const nodes = [box('note', 0, 0, 'note', 300, 200), box('a', 400, 0), box('b', 800, 100)];
    const viewport = landingViewport(nodes, AREA)!;
    expect(viewport.zoom).toBeGreaterThanOrEqual(NOTE_MIN_ZOOM);
    expect(viewport.zoom).toBeLessThan(1);
    for (const node of nodes) expect(inside(viewport, node, AREA)).toBe(true);
  });

  it('fits a template without a note whose fit is at least 0.6', () => {
    const nodes = Array.from({ length: 4 }, (_, i) => box(`n${i}`, i * 300, 0));
    const viewport = landingViewport(nodes, AREA)!;
    expect(viewport.zoom).toBeGreaterThanOrEqual(NO_NOTE_MIN_ZOOM);
    expect(viewport.zoom).toBeLessThan(1);
    for (const node of nodes) expect(inside(viewport, node, AREA)).toBe(true);
  });

  it('leaves the camera alone when there is nothing to show or nowhere to show it', () => {
    expect(landingViewport([], AREA)).toBeNull();
    expect(landingViewport([box('a', 0, 0)], { left: 0, top: 0, width: 0, height: 0 })).toBeNull();
  });
});
