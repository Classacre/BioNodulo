// Where the view goes when a panel or the console opens or closes over the
// graph (cameraAfterResize): the overlays in the corners limit every node, a
// pan that brings no cut node back is not made, a frame's title band counts
// like a node, and the zoom never changes.
import { describe, expect, it } from 'vitest';
import { PARTLY_IN_SIGHT } from '../components/canvas/hooks/panelCameraChoice';
import { boxOnCanvas, freeArea, inFreeArea, overlaps } from '../utils/canvasFreeArea';
import type { Box, Camera, FrameCover } from '../utils/cameraPolicy';
import { cameraAfterResize, type CanvasFrame, type ResizeInput } from '../utils/resizeCamera';

const box = (x: number, y: number, width = 220, height = 120): Box => ({ x, y, width, height });

// A 1440 x 900 window: the canvas right of the rail and below the tab bar,
// 1376 x 824, the zoom buttons bottom left, the minimap bottom right (marked:
// it gives way to nodes itself), the island along the bottom.
const ZOOM_BUTTONS = box(15, 679, 26, 130);
const minimap = (width: number, height = 824) => ({ ...box(width - 15 - 200, height - 165, 200, 150), yields: true });
const cover = (width = 1376, height = 824, over: Partial<FrameCover> = {}): FrameCover => ({
  width, height, edges: { top: 0, right: 0, bottom: 54, left: 0 },
  corners: [{ ...ZOOM_BUTTONS, y: height - 145 }, minimap(width, height)], ...over,
});
const frame = (frameCover: FrameCover, origin = { x: 64, y: 76 }): CanvasFrame => ({ origin, cover: frameCover });
const still: Camera = { x: 0, y: 0, zoom: 1 };
// The buttons' right edge plus the room kept beside them.
const CLEAR_OF_BUTTONS = 15 + 26 + 12;

function run(input: Partial<ResizeInput> & Pick<ResizeInput, 'before' | 'after'>): Camera {
  const camera = input.camera ?? still;
  const moved = cameraAfterResize({ camera, windowResized: false, shown: [], focus: null, minZoom: 0.1, ...input });
  expect(moved.zoom, 'the zoom never changes').toBe(camera.zoom);
  return moved;
}

/** A left panel docks: the canvas moves 340 px right and is 340 px narrower. */
const leftDock = { before: frame(cover()), after: frame(cover(1036), { x: 404, y: 76 }) };

describe('the open choice of a partly visible node', () => {
  it('T0: is committed as free', () => {
    expect(PARTLY_IN_SIGHT, "changes only with the owner's decision D-127").toBe('free');
  });
});

describe('the corner overlays limit every node, wherever it starts', () => {
  it('T1: a node brought back from under a left panel ends beside the zoom buttons, not under them', () => {
    // In the buttons' row, clear of them before (canvas x 300); under the dock it would start at -40.
    const low = box(300, 640);
    const right = box(700, 100);
    const moved = run({ ...leftDock, shown: [low, right] });
    const shown = boxOnCanvas(low, moved);
    expect(shown.x).toBeGreaterThanOrEqual(CLEAR_OF_BUTTONS);
    for (const corner of leftDock.after.cover.corners) expect(overlaps(shown, corner), JSON.stringify(shown)).toBe(false);
    expect(moved.y).toBe(0);
  });

  it('T2: the console raises the zoom buttons onto a node: it moves right by the least that clears them, across and not up', () => {
    const before = frame(cover());
    const after = frame(cover(1376, 624));
    const low = box(30, 420);
    // Clear of the buttons and whole before; whole in what the console leaves, but under the buttons risen to 479.
    expect(inFreeArea(freeArea(before.cover), low)).toBe(true);
    expect(overlaps(low, after.cover.corners[0])).toBe(true);
    const moved = run({ before, after, shown: [low, box(600, 100)] });
    expect(moved).toEqual({ x: CLEAR_OF_BUTTONS - 30, y: 0, zoom: 1 });
    // No room at the right: a node already at the edge the room keeps. Nothing moves.
    const edge = box(1376 - 12 - 220, 100);
    expect(run({ before, after, shown: [low, edge] })).toEqual(still);
  });

  it('T2b: a node cut at the left edge in the buttons\' row comes in across, beside them, and is not also moved up', () => {
    // Under the dock it would lie at canvas -100 to 120, in the buttons' row (640 to 760) and over them.
    const low = box(240, 640);
    const moved = run({ ...leftDock, shown: [low, box(700, 100)] });
    expect(boxOnCanvas(low, moved).x).toBeGreaterThanOrEqual(CLEAR_OF_BUTTONS);
    expect(moved.y).toBe(0);
  });

  it('T2c: the console raises the minimap onto a node: the view stays, the minimap gives way itself', () => {
    const before = frame(cover());
    const after = frame(cover(1376, 624));
    const high = box(1000, 420);
    expect(overlaps(high, after.cover.corners[1])).toBe(true);
    expect(run({ before, after, shown: [high, box(100, 100)] })).toEqual(still);
  });
});

describe('a pan is made only when it brings a cut node back', () => {
  it('T3: a pan that brings no cut node wholly back is not made; one that brings one of two back is', () => {
    const before = frame(cover());
    const after = frame(cover(1016));
    // The node at 1000 ends at 1320 of 1016; the node at -40, at 60, leaves 48 px of room: not enough.
    const camera = { x: 100, y: 60, zoom: 1 };
    const nodes = [box(-40, 100), box(500, 100), box(1000, 300)];
    expect(run({ before, after, camera, shown: nodes })).toEqual(camera);
    // A second cut node that the 48 px bring back: the pan is made, by all the room there is.
    const near = box(700, 300, 230, 120);
    expect(run({ before, after, camera, shown: [...nodes, near] })).toEqual({ ...camera, x: camera.x - 48 });
  });

  it('T4: a frame\'s title band limits the room like a node and is never left cut by the rule\'s pan', () => {
    const before = frame(cover());
    const after = frame(cover(1016));
    const cut = box(810, 100);
    // The band of a frame at the left, 60 px in: 48 px of room, the node at the right needs 26 px.
    const band = box(60, 300, 400, 28);
    const moved = run({ before, after, shown: [cut, band] });
    expect(moved.x).toBe(-(810 + 220 - 1016 + 12));
    expect(inFreeArea(freeArea(after.cover), boxOnCanvas(band, moved))).toBe(true);
    // The band 20 px in leaves 8 px, which brings the node back no way: the view stays.
    const tight = box(20, 300, 400, 28);
    expect(run({ before, after, shown: [cut, tight] })).toEqual(still);
  });
});

describe('what is kept', () => {
  it('T5: at 1024 the focus, under a panel lying over the canvas, is brought out by the least pan at the same zoom', () => {
    const narrow = (right: number): FrameCover => ({
      width: 960, height: 624, edges: { top: 0, right, bottom: 54, left: 0 },
      corners: [box(15, 479, 26, 130), box(960 - right - 215, 457, 200, 152)],
    });
    const focus = box(560, 120);
    // The graph is wider than what the panel leaves: the node at the far left is cut by the pan.
    const shown = [box(20, 120), focus];
    const moved = run({ before: frame(narrow(0)), after: frame(narrow(380)), shown, focus });
    expect(inFreeArea(freeArea(narrow(380)), boxOnCanvas(focus, moved))).toBe(true);
    expect(boxOnCanvas(shown[0], moved).x).toBeLessThan(0);
    // The least: the focus ends near the panel's edge, not centred.
    expect(boxOnCanvas(focus, moved).x + 220).toBeGreaterThan(580 - 120);
  });

  it('T6: a node partly in sight is not pushed further out when partly is given, and is when it is not', () => {
    const before = frame(cover());
    const after = frame(cover(1016));
    // Cut at the left before: in sight from canvas 0 to 120. The node at 900 ends at 1120 of 1016.
    const partly = [box(0, 100, 120, 120)];
    const shown = [box(400, 100), box(900, 300)];
    expect(run({ before, after, shown, partly })).toEqual(still);
    expect(run({ before, after, shown })).toEqual({ ...still, x: -(1120 - 1016 + 12) });
  });

  it('T7: a panel or the console that closes moves nothing on the screen', () => {
    const camera = { x: 30, y: -20, zoom: 0.8 };
    const shown = [box(20, 40), box(600, 200), box(1000, 500), box(60, 600)];
    // A left panel closes: the canvas moves 340 px left.
    const fromLeft = { before: frame(cover(1036), { x: 404, y: 76 }), after: frame(cover()) };
    const inLeft = shown.filter(node => inFreeArea(freeArea(fromLeft.before.cover), boxOnCanvas(node, camera)));
    expect(inLeft).toHaveLength(shown.length);
    expect(run({ ...fromLeft, camera, shown: inLeft })).toEqual({ ...camera, x: camera.x + 340 });
    // A right panel closes.
    const fromRight = { before: frame(cover(1016)), after: frame(cover()) };
    const inRight = shown.filter(node => inFreeArea(freeArea(fromRight.before.cover), boxOnCanvas(node, camera)));
    expect(run({ ...fromRight, camera, shown: inRight })).toEqual(camera);
    // The console closes.
    const fromLow = { before: frame(cover(1376, 624)), after: frame(cover()) };
    const inLow = shown.filter(node => inFreeArea(freeArea(fromLow.before.cover), boxOnCanvas(node, camera)));
    expect(inLow.length).toBeGreaterThan(0);
    expect(run({ ...fromLow, camera, shown: inLow })).toEqual(camera);
  });

  it('T8: a change of the window\'s own size keeps the centre and the zoom', () => {
    const camera = { x: 100, y: 60, zoom: 1 };
    const big = cover(1376, 824, { corners: [] });
    expect(run({ before: frame(big), after: frame({ ...big, width: 960, height: 624 }), camera, windowResized: true }))
      .toEqual({ x: camera.x - 208, y: camera.y - 100, zoom: 1 });
  });
});

describe('the minimap', () => {
  it('is no limit to the panel rule, shown or folded, as it gives way itself; a box that does not yield is', () => {
    const before = frame(cover());
    const after = cover(1016);
    const noMinimap = { ...after, corners: [after.corners[0]] };
    // Clear of the minimap before; after a right dock its box lies on the node.
    const shown = [box(700, 600)];
    expect(overlaps(shown[0], after.corners[1])).toBe(true);
    expect(run({ before, after: frame(after), shown })).toEqual(still);
    expect(run({ before, after: frame(noMinimap), shown })).toEqual(still);
    // The same box as an overlay that stays where it is: the node is moved off it, up by the least.
    const staying = { ...after, corners: [after.corners[0], { ...after.corners[1], yields: false }] };
    const clear = run({ before, after: frame(staying), shown });
    expect(clear).toEqual({ x: 0, y: -(600 + 120 - (659 - 12)), zoom: 1 });
  });
});
