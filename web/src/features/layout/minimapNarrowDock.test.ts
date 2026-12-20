// Where the two minimap rules meet in a narrow window: a template opened whole
// and fitted to the canvas, then Runs opened over the right side. The numbers
// are measured in the browser at 1024 x 700 (canvas pixels): the canvas, the
// width Runs covers, the compact minimap as drawn, and the nine nodes of the
// browser spec's workflow (three rows of String -> String Operations -> Debug)
// as they lie once Runs is open and again after Fit view.
import { describe, expect, it } from 'vitest';
import type { Box } from '../../utils/cameraPolicy';
import { overlaps } from '../../utils/canvasFreeArea';
import { canvasChrome } from './canvasOverlays';
import { minimapBox, minimapPlace, type MinimapInput } from './canvasOverlayRule';

const canvas = { width: 960, height: 624, insetRight: 380, size: { width: 151.5, height: 114 } };

const rows = (lefts: number[], tops: number[], width: number, heights: number[]): Box[] =>
  tops.flatMap(y => lefts.map((x, column) => ({ x, y, width, height: heights[column] })));

/** Runs has just opened: the view kept for the change leaves the right column under both corners. */
const afterRunsOpened = rows([4, 227, 451], [28, 252, 475], 117, [63, 95, 75]);
const [topRight, bottomRight] = [afterRunsOpened[2], afterRunsOpened[8]];
/** After Fit view: the fit leaves the minimap's bottom corner free; the top corner keeps a node. */
const afterFit = rows([49, 242, 436], [28, 221, 414], 101, [54, 82, 64]);

const place = (nodes: readonly Box[], over: Partial<MinimapInput> = {}) =>
  minimapPlace({ ...canvas, focus: [], nodes, keepOffNodes: true, ...over });

describe('the minimap beside Runs in a narrow window', () => {
  const bottom = minimapBox(canvas, 'bottom');
  const top = minimapBox(canvas, 'top');
  const under = (corner: Box, nodes: readonly Box[]) => nodes.filter(node => overlaps(node, corner));

  it('has room on this canvas: the size rule hides nothing', () => {
    expect(canvasChrome({ freeWidth: canvas.width - canvas.insetRight, height: canvas.height, insetLeft: 0, showMinimap: true, canvasEmpty: false }))
      .toMatchObject({ crowded: false, low: false, short: false, compact: true });
  });

  it('takes its corners left of Runs, where the measured nodes lie under both', () => {
    expect(bottom).toEqual({ x: 413.5, y: 495, width: 151.5, height: 114 });
    expect(top).toEqual({ x: 413.5, y: 15, width: 151.5, height: 114 });
    expect(under(bottom, afterRunsOpened)).toEqual([bottomRight]);
    expect(under(top, afterRunsOpened)).toEqual([topRight]);
    expect(under(bottom, afterFit)).toEqual([]);
    expect(under(top, afterFit)).toEqual([afterFit[2]]);
  });

  it('folds away just after Runs opened, with nodes under both corners', () => {
    expect(place(afterRunsOpened)).toBe('folded');
  });

  it('takes the top corner when only the bottom one lies over a node', () => {
    expect(place(afterRunsOpened.filter(node => node !== topRight))).toBe('top');
  });

  it('comes back to its bottom corner once a fit has left no node under it', () => {
    expect(place(afterFit)).toBe('bottom');
  });

  it('keeps its bottom corner over nodes the person moved there, but never over what they work on', () => {
    expect(place(afterRunsOpened, { keepOffNodes: false })).toBe('bottom');
    expect(place(afterRunsOpened, { keepOffNodes: false, focus: [bottomRight] })).toBe('folded');
  });
});
