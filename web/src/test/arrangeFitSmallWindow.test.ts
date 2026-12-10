// Arrange followed by its fit, for the 160-node graph of the hands-on session,
// with the node sizes the editor measures and the canvas of the two window
// sizes the look-at specs use. The covers are what the live page reported:
// the zoom buttons bottom left, the minimap bottom right (it is smaller in
// the smaller window) and the status island along the bottom edge.
import { getViewportForBounds } from '@xyflow/react';
import { describe, expect, it } from 'vitest';
import { arrangeNodes } from '../components/canvas/model/arrange';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { FIT_ALL, fitPadding, type Box, type FrameCover, type Sides } from '../utils/cameraPolicy';

/** Measured in the editor: String, Debug and Math nodes as the session graph has them. */
const SIZE: Record<string, { width: number; height: number }> = {
  string_primitive: { width: 220, height: 118 },
  debug: { width: 220, height: 140 },
  math: { width: 220, height: 186 },
};

/** 40 chains String -> Debug -> Debug and 40 single Math nodes, as one long column. */
function sessionGraph(): { nodes: WorkflowNode[]; edges: WorkflowEdge[] } {
  const nodes: WorkflowNode[] = [];
  const edges: WorkflowEdge[] = [];
  const link = (from: string, to: string): WorkflowEdge => ({ id: `${from}-${to}`, from: { node: from, output: 'value' }, to: { node: to, input: 'value' } });
  for (let i = 0; i < 40; i += 1) {
    nodes.push(
      { id: `s${i}`, type: 'string_primitive', position: [0, i * 200], params: {} },
      { id: `d${i}`, type: 'debug', position: [290, i * 200], params: {} },
      { id: `e${i}`, type: 'debug', position: [580, i * 200], params: {} },
    );
    edges.push(link(`s${i}`, `d${i}`), link(`d${i}`, `e${i}`));
  }
  for (let i = 0; i < 40; i += 1) nodes.push({ id: `m${i}`, type: 'math', position: [870, i * 200], params: {} });
  return { nodes, edges };
}

/** The status island's top lies 42.5 px above the canvas's bottom edge; a fit keeps 12 px more. */
const ISLAND = 42.5 + 12;

/** The canvas of a 1024 x 700 window: 960 x 624 beside the 64 px rail, below the 76 px tab bar. */
const SMALL: FrameCover = {
  width: 960, height: 624,
  edges: { top: 0, right: 0, bottom: ISLAND, left: 0 },
  corners: [{ x: 15, y: 479, width: 26, height: 130 }, { x: 793.5, y: 495, width: 151.5, height: 114 }],
};
/** The canvas of a 1440 x 900 window. */
const LARGE: FrameCover = {
  width: 1376, height: 824,
  edges: { top: 0, right: 0, bottom: ISLAND, left: 0 },
  corners: [{ x: 15, y: 679, width: 26, height: 130 }, { x: 1159, y: 657, width: 202, height: 152 }],
};

const px = (sides: Sides) => ({ top: `${sides.top}px`, right: `${sides.right}px`, bottom: `${sides.bottom}px`, left: `${sides.left}px` });
const overlaps = (a: Box, b: Box) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

function boundsOf(boxes: readonly Box[]): Box {
  const x = Math.min(...boxes.map(b => b.x));
  const y = Math.min(...boxes.map(b => b.y));
  return { x, y, width: Math.max(...boxes.map(b => b.x + b.width)) - x, height: Math.max(...boxes.map(b => b.y + b.height)) - y };
}

/** Where a fit with `padding` puts `boxes` on the canvas. */
function fitted(cover: FrameCover, padding: Sides, boxes: readonly Box[]) {
  const view = getViewportForBounds(boundsOf(boxes), cover.width, cover.height, 0.1, FIT_ALL.maxZoom, px(padding));
  return {
    zoom: view.zoom,
    boxes: boxes.map(b => ({ x: b.x * view.zoom + view.x, y: b.y * view.zoom + view.y, width: b.width * view.zoom, height: b.height * view.zoom })),
  };
}

/** Arrange as the canvas does it (the block takes the shape a plain fit leaves), then the fit after it. */
function arrangeAndFit(cover: FrameCover) {
  const { nodes, edges } = sessionGraph();
  const plain = fitPadding(cover, FIT_ALL.padding);
  const aspect = (cover.width - plain.left - plain.right) / (cover.height - plain.top - plain.bottom);
  const arranged = arrangeNodes(nodes, edges, node => SIZE[node.type], aspect);
  const boxes = arranged.map(node => ({ x: node.position[0], y: node.position[1], ...SIZE[node.type] }));
  const padding = fitPadding(cover, FIT_ALL.padding, boxes);
  return { boxes, block: boundsOf(boxes), plain, padding, view: fitted(cover, padding, boxes), withoutCorners: fitted(cover, plain, boxes) };
}

/** The canvas minus what lies along its edges: where the nodes may be. */
function freeCanvas(cover: FrameCover): Box {
  const { edges } = cover;
  return { x: edges.left, y: edges.top, width: cover.width - edges.left - edges.right, height: cover.height - edges.top - edges.bottom };
}

describe('Arrange and its fit, 160 nodes', () => {
  for (const [name, cover] of [['1024 x 700', SMALL], ['1440 x 900', LARGE]] as const) {
    it(`shows every node, none under an overlay, and fills the free canvas at ${name}`, () => {
      const { boxes, view } = arrangeAndFit(cover);
      const free = freeCanvas(cover);
      for (const box of view.boxes) {
        expect(box.x).toBeGreaterThanOrEqual(free.x);
        expect(box.y).toBeGreaterThanOrEqual(free.y);
        expect(box.x + box.width).toBeLessThanOrEqual(free.x + free.width);
        expect(box.y + box.height).toBeLessThanOrEqual(free.y + free.height);
        for (const corner of cover.corners) expect(overlaps(box, corner)).toBe(false);
      }
      expect(view.boxes).toHaveLength(boxes.length);
      // The fit leaves React Flow's tenth (a twenty-second of the canvas per
      // side), so a block can fill at most about 91 % of the free canvas in
      // the direction that limits it.
      const shown = boundsOf(view.boxes);
      const share = Math.max(shown.width / free.width, shown.height / free.height);
      expect(share).toBeGreaterThanOrEqual(0.85);
    });

    it(`gives up next to no zoom to the corner overlays at ${name}`, () => {
      const { view, withoutCorners } = arrangeAndFit(cover);
      expect(view.zoom / withoutCorners.zoom).toBeGreaterThan(0.99);
    });
  }

  it('needs a zoom of about 0.2 at 1024 x 700: the block is as wide as the canvas leaves beside the zoom buttons', () => {
    const { block, plain, padding, view, withoutCorners } = arrangeAndFit(SMALL);
    // Five chains to a row on one grid of columns 300 apart (820 wide, the
    // next one three columns on), eight rows of them, then the Math nodes in
    // rows of 14, 14 and 12.
    expect(block.width).toBe(5 * 820 + 4 * 80);
    expect(block.height).toBe(8 * 200 + 3 * (186 + 60) - 60);
    // A plain fit is limited by the width: 874 of 960 px for 4420 flow units.
    expect(plain.left + plain.right).toBe(86);
    expect(withoutCorners.zoom).toBeCloseTo(874 / 4420, 6);
    // The bottom left Math nodes would lie under the zoom buttons, so the left
    // padding becomes 15 + 26 + 8: 868 px for 4420 flow units.
    expect(padding.left).toBe(49);
    expect(view.zoom).toBeCloseTo(868 / 4420, 6);
    // No packing with this spacing does much better: the area the nodes take
    // with their gaps, filled perfectly into the canvas a fit leaves, would need
    // a zoom of at most about 0.226.
    const cells = 40 * ((220 + 60) * (118 + 60) + 2 * (220 + 60) * (140 + 60)) + 40 * (220 + 60) * (186 + 60);
    const ceiling = Math.sqrt((960 - 86) * (624 - plain.top - plain.bottom) / cells);
    expect(ceiling).toBeLessThan(0.23);
    expect(view.zoom / ceiling).toBeGreaterThan(0.85);
  });

  it('moves a block up, at the same size, when that alone clears the minimap', () => {
    const { padding, view, withoutCorners, plain } = arrangeAndFit(LARGE);
    // At 1440 x 900 the block is limited by its width and leaves height to
    // spare; centred, its second row of Math nodes would reach under the
    // minimap. Taken up to the top padding it clears it without shrinking.
    const centred = withoutCorners.boxes.some(box => overlaps(box, LARGE.corners[1]));
    expect(centred).toBe(true);
    expect(view.zoom).toBeCloseTo(withoutCorners.zoom, 6);
    expect(padding.bottom).toBeGreaterThan(plain.bottom);
    expect(Math.min(...view.boxes.map(box => box.y))).toBeCloseTo(plain.top, 0);
  });
});
