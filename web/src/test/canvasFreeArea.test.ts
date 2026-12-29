// Which part of the canvas is free, and where the view goes when the canvas
// changes size or a panel comes to lie over it.
import { getViewportForBounds } from '@xyflow/react';
import { afterEach, describe, expect, it } from 'vitest';
import { fitPadding, revealCamera, type Box, type FrameCover } from '../utils/cameraPolicy';
import { cameraAfterResize, type CanvasFrame } from '../utils/resizeCamera';
import {
  boxInFlow, boxOnCanvas, freeArea, freeAreaInFlow, inFreeArea, measureCanvasCover,
} from '../utils/canvasFreeArea';

const box = (x: number, y: number, width = 220, height = 120): Box => ({ x, y, width, height });

// A 1440 x 900 window: the canvas right of the rail and below the tab bar,
// 1376 x 824, with the zoom buttons bottom left and the minimap bottom right.
const controls = box(15, 679, 26, 130);
const minimap = (width: number, right = 0) => box(width - right - 15 - 200, 659, 200, 150);
const cover = (over: Partial<FrameCover> = {}): FrameCover => {
  const width = over.width ?? 1376;
  const right = over.edges?.right ?? 0;
  return { width, height: 824, edges: { top: 0, right, bottom: 54, left: 0 }, corners: [controls, minimap(width, right)], ...over };
};

describe('the free area of the canvas', () => {
  it('is the canvas less its edges, with the corner overlays inside it as obstacles', () => {
    const area = freeArea(cover({ edges: { top: 0, right: 360, bottom: 54, left: 100 } }));
    expect(area.rect).toEqual({ x: 100, y: 0, width: 916, height: 770 });
    // The minimap moves left with a panel over the right side: still inside the free area.
    expect(area.obstacles).toEqual([controls, minimap(1376, 360)].filter(item => item.x + item.width > 100));
  });

  it('holds a box wholly inside it and off every obstacle', () => {
    const area = freeArea(cover());
    expect(inFreeArea(area, box(400, 200))).toBe(true);
    expect(inFreeArea(area, box(-10, 200)), 'cut at the left edge').toBe(false);
    expect(inFreeArea(area, box(400, 700)), 'under the island').toBe(false);
    expect(inFreeArea(area, box(1100, 600)), 'under the minimap').toBe(false);
    expect(inFreeArea(area, box(1100, 400)), 'above the minimap').toBe(true);
  });

  it('speaks flow coordinates under a camera, both ways', () => {
    const camera = { x: -200, y: 40, zoom: 0.5 };
    const flow = box(100, 100);
    expect(boxInFlow(boxOnCanvas(flow, camera), camera)).toEqual(flow);
    const area = freeAreaInFlow(freeArea(cover({ corners: [] })), camera);
    expect(area.rect).toEqual({ x: 400, y: -80, width: 1376 * 2, height: 770 * 2 });
  });
});

describe('measuring what lies over the canvas', () => {
  afterEach(() => { document.body.innerHTML = ''; });

  function element(className: string, rect: Partial<DOMRect>, parent: HTMLElement = document.body): HTMLElement {
    const node = document.createElement('div');
    node.className = className;
    node.getBoundingClientRect = () => ({ left: 0, top: 0, width: 0, height: 0, right: 0, bottom: 0, ...rect }) as DOMRect;
    parent.append(node);
    return node;
  }

  it('reads the panels over the sides, the island and the corner overlays, the minimap marked as giving way', () => {
    const host = element('workflow-canvas-host', { left: 64, top: 76, width: 960, height: 624, right: 1024, bottom: 700 });
    host.style.setProperty('--left-panel-inset', '0px');
    host.style.setProperty('--right-panel-inset', '380px');
    element('react-flow__minimap', { left: 1024 - 380 - 215, top: 700 - 165, width: 200, height: 150 }, host);
    element('react-flow__controls', { left: 79, top: 555, width: 26, height: 130 }, host);
    element('island', { left: 400, top: 660, width: 120, height: 26 });

    const measured = measureCanvasCover(host);
    expect(measured.width).toBe(960);
    expect(measured.height).toBe(624);
    expect(measured.edges).toEqual({ top: 0, left: 0, right: 380, bottom: 40 + 12 });
    expect(measured.corners).toEqual([
      { x: 1024 - 380 - 215 - 64, y: 700 - 165 - 76, width: 200, height: 150, yields: true },
      { x: 15, y: 555 - 76, width: 26, height: 130 },
    ]);
  });

  it('keeps clear of the path bar while a subgraph is open', () => {
    const host = element('workflow-canvas-host', { left: 64, top: 76, width: 960, height: 624, right: 1024, bottom: 700 });
    const bar = element('subgraph-breadcrumb', { left: 400, top: 86, width: 260, height: 32, bottom: 118 }, host);
    expect(measureCanvasCover(host).edges.top).toBe(42 + 12);
    expect(freeArea(measureCanvasCover(host)).rect.y).toBe(54);
    bar.remove();
    expect(measureCanvasCover(host).edges.top).toBe(0);
  });

  it('keeps the box of a minimap folded out of sight, as an obstacle for a fit', () => {
    const host = element('workflow-canvas-host', { left: 64, top: 76, width: 960, height: 624, right: 1024, bottom: 700 });
    element('react-flow__minimap', { left: 745, top: 535, width: 200, height: 150 }, host).style.visibility = 'hidden';
    expect(measureCanvasCover(host).corners).toEqual([{ x: 745 - 64, y: 535 - 76, width: 200, height: 150, yields: true }]);
    expect(freeArea(measureCanvasCover(host)).obstacles).toHaveLength(1);
  });
});

describe('a fit around a minimap in the top corner', () => {
  const corner = box(745, 15, 200, 150);
  const frame: FrameCover = { width: 960, height: 624, edges: { top: 0, right: 0, bottom: 54, left: 0 }, corners: [corner] };

  it('keeps the nodes below it or beside it, not under it', () => {
    const nodes = [box(0, 0, 1600, 300), box(1400, 0, 200, 120)];
    const padding = fitPadding(frame, 0.1, nodes);
    const view = getViewportForBounds(box(0, 0, 1600, 300), frame.width, frame.height, 0.1, 1, {
      top: `${padding.top}px`, right: `${padding.right}px`, bottom: `${padding.bottom}px`, left: `${padding.left}px`,
    });
    for (const node of nodes) {
      const shown = boxOnCanvas(node, view);
      const clear = shown.y >= corner.y + corner.height || shown.x + shown.width <= corner.x || shown.y + shown.height <= corner.y;
      expect(clear, JSON.stringify(shown)).toBe(true);
    }
  });

  it('reveals a box below it rather than under it', () => {
    const camera = revealCamera(frame, { x: 0, y: 0, zoom: 1 }, box(820, 40), 0.1)!;
    const shown = boxOnCanvas(box(820, 40), camera);
    expect(shown.y >= corner.y + corner.height || shown.x + shown.width <= corner.x).toBe(true);
  });
});

describe('the view when the canvas changes', () => {
  const camera = { x: 100, y: 60, zoom: 1 };
  const frame = (frameCover: FrameCover, origin = { x: 64, y: 76 }): CanvasFrame => ({ origin, cover: frameCover });
  const nodes = [box(-40, 100), box(500, 100), box(1000, 300)];
  const run = (before: CanvasFrame, after: CanvasFrame, over: Partial<Parameters<typeof cameraAfterResize>[0]> = {}) => cameraAfterResize({
    before, after, camera, windowResized: false, shown: nodes, focus: null, minZoom: 0.1, ...over,
  });

  it('moves nothing on the screen when a panel docks on the right and every node stays whole', () => {
    // Inspector, Comments, Runs: the canvas loses 360 px on its right.
    const small = [box(-40, 100), box(500, 100), box(600, 300)];
    expect(run(frame(cover()), frame(cover({ width: 1016 })), { shown: small })).toEqual(camera);
  });

  it('moves a node the panel would cut at the right back in, by the least, only when the room brings it back', () => {
    // The node at flow x 1000 ends at canvas x 1320 of 1016; the node at -40 starts at 60: 48 px of room
    // before it comes within 12 px of the edge, which would leave it cut all the same.
    expect(run(frame(cover()), frame(cover({ width: 1016 })))).toEqual(camera);
    // With room enough, the whole cut.
    const roomy = [box(300, 100), box(900, 100)];
    expect(run(frame(cover()), frame(cover({ width: 1016 })), { shown: roomy })).toEqual({ ...camera, x: camera.x - (900 + 220 + 100 - 1016 + 12) });
    // Cut at both ends: nothing moves.
    expect(run(frame(cover()), frame({ ...cover({ width: 1016 }), edges: { top: 0, right: 0, bottom: 54, left: 200 } }))).toEqual(camera);
  });

  it('does not move a node under the zoom buttons to bring another back in', () => {
    // A node low on the left, beside the zoom buttons (15 to 41 across, 679 down): it may go left to 41 + 12.
    // The 47 px that leaves bring back the node ending at 1030, not the one at 1000.
    const low = [box(0, 620, 220, 120), box(1000, 100), box(710, 300)];
    const moved = run(frame(cover()), frame(cover({ width: 1016 })), { shown: low });
    expect(moved.x).toBe(camera.x - (100 - 53));
  });

  it('keeps the graph in place when a panel docks on the left, and brings back a node it cut only when there is room', () => {
    const before = frame(cover());
    const after = frame(cover({ width: 1036 }), { x: 404, y: 76 });
    const moved = run(before, after);
    // Kept in place on the screen: the canvas moved 340 px right, the camera 340 px left.
    const kept = camera.x - 340;
    // The node at flow x -40 was at canvas x 60, now -280; the node at 1000 ends at 1320 - 340 = 980 of 1036,
    // and leaves 44 px of the 292 it would need.
    expect(moved).toEqual({ x: kept, y: camera.y, zoom: 1 });
    // With room, the whole cut.
    const roomy = run(before, after, { shown: [box(-40, 100), box(500, 100)] });
    expect(roomy).toEqual({ x: kept + 280 + 12, y: camera.y, zoom: 1 });
  });

  it('brings what the person works on back into the free area by the least move, at the same zoom', () => {
    const focus = box(1000, 300);
    const moved = run(frame(cover()), frame(cover({ width: 1016 })), { focus });
    const shown = boxOnCanvas(focus, moved);
    expect(moved.zoom).toBe(1);
    expect(moved.y).toBe(camera.y);
    expect(shown.x + shown.width).toBeLessThanOrEqual(1016);
    expect(inFreeArea(freeArea(cover({ width: 1016 })), shown)).toBe(true);
    // The least: just inside the room a fit keeps, not centred.
    expect(shown.x + shown.width).toBeGreaterThan(1016 - fitPadding(cover({ width: 1016 }), 0.1).right - 2);
  });

  it('moves a selection out from under a panel only across: one low beside the island stays as low', () => {
    const low = box(1000, 640);
    // Under the island band, it was not among the nodes wholly in sight, which a panel keeps whole.
    const moved = run(frame(cover()), frame(cover({ width: 1016 })), { focus: low, shown: [] });
    expect(moved.y).toBe(camera.y);
    expect(boxOnCanvas(low, moved).x + 220).toBeLessThanOrEqual(1016);
  });

  it('leaves the view alone for a selection that was not in sight before', () => {
    expect(run(frame(cover()), frame(cover({ width: 1016 })), { focus: box(3000, 300), shown: [] })).toEqual(camera);
  });

  it('brings the selection out from under a panel that lies over the canvas (a narrow window)', () => {
    const narrow = (right: number): FrameCover => ({
      width: 960, height: 624, edges: { top: 0, right, bottom: 54, left: 0 }, corners: [box(15, 479, 26, 130), box(960 - right - 215, 457, 200, 152)],
    });
    const focus = box(560, 120);
    const moved = run(frame(narrow(0)), frame(narrow(380)), { focus });
    expect(moved.x).toBeLessThan(camera.x);
    expect(inFreeArea(freeArea(narrow(380)), boxOnCanvas(focus, moved))).toBe(true);
    // Nothing selected and nothing under the panel that was whole: the graph stays where it is.
    expect(run(frame(narrow(0)), frame(narrow(380)), { shown: [box(0, 100)] })).toEqual(camera);
  });

  it('moves nothing when the console opens over nothing, else up by the least that keeps the nodes whole', () => {
    const low = cover({ height: 470, corners: [] });
    expect(run(frame(cover({ corners: [] })), frame(low), { shown: [box(500, 100)] })).toEqual(camera);
    // The node at flow y 300 ends at canvas y 480, below the 416 px left above the island: up by 64 and 12 more.
    expect(run(frame(cover({ corners: [] })), frame(low))).toEqual({ ...camera, y: camera.y - 76 });
    const focus = box(500, 500);
    const moved = run(frame(cover({ corners: [] })), frame(low), { focus, shown: [box(500, 100)] });
    expect(moved.x).toBe(camera.x);
    expect(boxOnCanvas(focus, moved).y + 120).toBeLessThanOrEqual(470 - 54);
  });

  it('keeps the centre when the window itself changes size', () => {
    const moved = run(frame(cover({ corners: [] })), frame({ ...cover({ corners: [] }), width: 960, height: 624 }), { windowResized: true });
    expect(moved).toEqual({ x: camera.x - 208, y: camera.y - 100, zoom: 1 });
    // With a panel lying over the canvas (a narrow window), across it stays where it is on the screen.
    const overlaid = { ...cover({ corners: [] }), width: 960, height: 624, edges: { top: 0, right: 380, bottom: 54, left: 0 } };
    expect(run(frame(cover({ corners: [] })), frame(overlaid), { windowResized: true, focus: box(1000, 300) }))
      .toEqual({ x: camera.x, y: camera.y - 100, zoom: 1 });
  });
});
