import { getViewportForBounds } from '@xyflow/react';
import { describe, expect, it } from 'vitest';
import { DEFAULT_VIEWPORT, FIT_ALL, FIT_NODE, fitPadding, fitPaddingPx, shouldFitOnOpen, type Box, type FrameCover, type Sides } from '../utils/cameraPolicy';

describe('camera policy', () => {
  it('never lets an automatic fit magnify past 100 %', () => {
    expect(FIT_ALL.maxZoom).toBe(1);
    expect(FIT_NODE.maxZoom).toBe(1);
  });

  it('opens an empty workflow at the origin at 100 %', () => {
    expect(DEFAULT_VIEWPORT).toEqual({ x: 0, y: 0, zoom: 1 });
  });

  it('fits only a workflow that has nodes', () => {
    expect(shouldFitOnOpen(0)).toBe(false);
    expect(shouldFitOnOpen(1)).toBe(true);
    expect(shouldFitOnOpen(40)).toBe(true);
  });
});

describe('the padding of a fit', () => {
  // A 960 x 624 canvas (a 1024 x 700 window) with the zoom buttons bottom left
  // and the minimap bottom right, the status island along the bottom.
  const controls: Box = { x: 15, y: 479, width: 26, height: 130 };
  const minimap: Box = { x: 743, y: 457, width: 202, height: 152 };
  const cover = (over: Partial<FrameCover> = {}): FrameCover => ({
    width: 960, height: 624, edges: { top: 0, right: 0, bottom: 54, left: 0 }, corners: [controls, minimap], ...over,
  });
  const box = (x: number, y: number, width = 220, height = 120): Box => ({ x, y, width, height });

  /** Where the boxes come to lie on the canvas under a padding. */
  function onCanvas(frame: FrameCover, padding: Sides, boxes: Box[]): { zoom: number; boxes: Box[] } {
    const left = Math.min(...boxes.map(item => item.x));
    const top = Math.min(...boxes.map(item => item.y));
    const bounds = {
      x: left, y: top,
      width: Math.max(...boxes.map(item => item.x + item.width)) - left,
      height: Math.max(...boxes.map(item => item.y + item.height)) - top,
    };
    const view = getViewportForBounds(bounds, frame.width, frame.height, 0.1, 1, {
      top: `${padding.top}px`, right: `${padding.right}px`, bottom: `${padding.bottom}px`, left: `${padding.left}px`,
    });
    return {
      zoom: view.zoom,
      boxes: boxes.map(item => ({
        x: item.x * view.zoom + view.x, y: item.y * view.zoom + view.y, width: item.width * view.zoom, height: item.height * view.zoom,
      })),
    };
  }
  const touches = (a: Box, b: Box) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

  it('keeps React Flow\'s share on every side, and at least what lies along an edge', () => {
    const padding = fitPadding(cover({ corners: [], edges: { top: 70, right: 380, bottom: 54, left: 340 } }), FIT_ALL.padding);
    // A tenth more room than the graph: a twenty-second of the canvas per side.
    expect(padding).toEqual({ top: 70, bottom: 54, left: 340 + 43, right: 380 + 43 });
    expect(fitPadding(cover({ corners: [], edges: { top: 0, right: 0, bottom: 0, left: 0 } }), FIT_ALL.padding))
      .toEqual({ top: 28, bottom: 28, left: 43, right: 43 });
    expect(fitPaddingPx(cover({ corners: [] }), FIT_ALL.padding)).toEqual({ top: '28px', right: '43px', bottom: '54px', left: '43px' });
  });

  it('makes no room for a corner no node would be under', () => {
    // A wide strip: fitted by its width, it sits in the middle of the height, above both corners.
    const strip = [box(0, 0), box(900, 0), box(1800, 0)];
    expect(fitPadding(cover(), FIT_ALL.padding, strip)).toEqual({ top: 28, bottom: 54, left: 43, right: 43 });
    // A block whose bottom right is empty: its last row has one node, on the left.
    const block = [box(0, 0), box(300, 0), box(600, 0), box(0, 200), box(300, 200), box(600, 200), box(300, 400)];
    const padding = fitPadding(cover(), FIT_ALL.padding, block);
    expect(padding.right).toBe(43);
    expect(onCanvas(cover(), padding, block).boxes.some(item => touches(item, minimap))).toBe(false);
  });

  it('clears a corner a node would be under, the way that keeps the nodes larger', () => {
    // A block that fills the canvas: fitted by its height, its corners are under the overlays.
    const block = [box(0, 0), box(800, 0), box(0, 600), box(800, 600)];
    const plain = { top: 28, bottom: 54, left: 43, right: 43 };
    expect(onCanvas(cover(), plain, block).boxes.some(item => touches(item, minimap) || touches(item, controls))).toBe(true);

    const padding = fitPadding(cover(), FIT_ALL.padding, block);
    const fitted = onCanvas(cover(), padding, block);
    expect(fitted.boxes.some(item => touches(item, minimap) || touches(item, controls))).toBe(false);
    // Staying beside the overlays costs less here than staying above them.
    const above = onCanvas(cover(), { ...plain, bottom: 624 - 457 + 8 }, block);
    expect(padding.bottom).toBe(54);
    expect(padding.right).toBe(960 - 743 + 8);
    expect(padding.left).toBe(15 + 26 + 8);
    expect(fitted.zoom).toBeGreaterThan(above.zoom);

    // A tall block is narrower than the gap between the overlays once it is above them.
    const column = [box(0, 0, 700, 300), box(0, 1500, 700, 300)];
    const columnPadding = fitPadding(cover(), FIT_ALL.padding, column);
    expect(onCanvas(cover(), columnPadding, column).boxes.some(item => touches(item, minimap) || touches(item, controls))).toBe(false);
  });

  it('ignores an overlay that is not on screen', () => {
    const block = [box(0, 0), box(800, 0), box(0, 600), box(800, 600)];
    const hidden = cover({ corners: [{ x: 0, y: 0, width: 0, height: 0 }] });
    expect(fitPadding(hidden, FIT_ALL.padding, block)).toEqual({ top: 28, bottom: 54, left: 43, right: 43 });
  });
});
