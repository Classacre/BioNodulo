// The rule for what floats over the canvas, as pure functions over boxes in
// canvas pixels: where the minimap goes, where the resting status pill slides
// to, and when the island steps aside for a field being typed in.
import { describe, expect, it } from 'vitest';
import {
  FRAME_HEADER, islandPlace, islandYields, minimapBox, minimapPlace, type MinimapInput, type MinimapPlace,
} from '../features/layout/canvasOverlayRule';
import type { Box } from '../utils/cameraPolicy';
import { overlaps } from '../utils/canvasFreeArea';

const box = (x: number, y: number, width = 220, height = 120): Box => ({ x, y, width, height });

describe('where the minimap goes', () => {
  const canvas = { width: 1016, height: 824, insetRight: 0, size: { width: 200, height: 150 } };
  const bottom = minimapBox(canvas, 'bottom');
  const top = minimapBox(canvas, 'top');
  const place = (over: Partial<MinimapInput>) => minimapPlace({ ...canvas, focus: [], nodes: [], keepOffNodes: false, ...over });
  const underBottom = box(bottom.x + 20, bottom.y - 40);
  const underTop = box(top.x - 30, top.y + 20);

  it('takes the top corner when a node lies under the bottom one and the top one is free', () => {
    expect(place({ nodes: [underBottom] })).toBe('top');
    expect(place({ nodes: [underBottom], keepOffNodes: true })).toBe('top');
  });

  it('stays in its bottom corner while that is free', () => {
    expect(place({ nodes: [box(100, 100)] })).toBe('bottom');
    expect(place({ nodes: [underTop] })).toBe('bottom');
  });

  it('keeps its bottom corner over nodes the person moved there when no corner is free, unless the focus is there', () => {
    expect(place({ nodes: [underBottom, underTop] })).toBe('bottom');
    expect(place({ nodes: [underBottom, underTop], focus: [underTop] })).toBe('bottom');
    expect(place({ nodes: [underBottom, underTop], focus: [underBottom] })).toBe('folded');
  });

  it('folds away when both corners lie over nodes just after the canvas changed', () => {
    expect(place({ nodes: [underBottom, underTop], keepOffNodes: true })).toBe('folded');
  });

  it('never lies over the focus, also where it is not one of the nodes', () => {
    expect(place({ focus: [underBottom] })).toBe('top');
    expect(place({ focus: [underBottom, underTop] })).toBe('folded');
    expect(place({ current: 'top', focus: [underTop] })).toBe('bottom');
  });

  it('stays in the corner it is in while that corner is free', () => {
    expect(place({ current: 'top' })).toBe('top');
    expect(place({ current: 'bottom' })).toBe('bottom');
    expect(place({ current: 'top', nodes: [box(100, 100)] })).toBe('top');
    // The top corner is taken now: back to the free bottom one.
    expect(place({ current: 'top', nodes: [underTop] })).toBe('bottom');
    expect(place({ current: 'folded' })).toBe('bottom');
  });

  it('counts a frame by its header only', () => {
    // A frame whose body covers the bottom corner and whose header lies above it.
    const frame = { x: bottom.x - 100, y: bottom.y - 200, width: 500, height: 600 };
    expect(overlaps(frame, bottom)).toBe(true);
    const header = { ...frame, height: FRAME_HEADER };
    expect(overlaps(header, bottom)).toBe(false);
    expect(place({ nodes: [header] })).toBe('bottom');
  });

  it('gives the same answer again when its answer is fed back as where it is (no oscillation)', () => {
    const answers = new Set<MinimapPlace>();
    const lefts = [];
    for (let x = top.x - 240; x <= top.x + top.width; x += 40) lefts.push(x);
    const tops = [];
    for (let y = -100; y <= canvas.height; y += 40) tops.push(y);
    for (const keepOffNodes of [false, true]) {
      for (const ax of lefts) for (const ay of tops) for (const bx of lefts) for (const by of [top.y, bottom.y - 60]) {
        const nodes = [box(ax, ay, 120, 80), box(bx, by, 120, 80)];
        for (const focus of [[], [nodes[0]]]) {
          for (const current of ['bottom', 'top', 'folded'] as const) {
            const first = place({ nodes, focus, keepOffNodes, current });
            answers.add(first);
            expect(place({ nodes, focus, keepOffNodes, current: first })).toBe(first);
            const shown = first === 'folded' ? null : minimapBox(canvas, first);
            if (shown) expect(focus.some(item => overlaps(item, shown))).toBe(false);
          }
        }
      }
    }
    expect([...answers].sort()).toEqual(['bottom', 'folded', 'top']);
  });
});

describe('where the resting status pill slides', () => {
  // A canvas 1000 px wide: the zoom buttons end at 41, the minimap's bottom corner starts at 785.
  const band = { left: 49, right: 777 };
  const pill = { x: 440, y: 780, width: 120, height: 30 };
  const slide = (over: Partial<Parameters<typeof islandPlace>[0]>) =>
    islandPlace({ pill, shift: 0, band, nodes: [], focus: [], ...over });
  const at = (shift: number): Box => ({ ...pill, x: pill.x + shift });

  it('stays where it is while it covers no node', () => {
    expect(slide({ nodes: [box(100, 600)] })).toBe(0);
    expect(slide({ shift: -200, nodes: [box(100, 600)] })).toBe(-200);
    // Its own place is free, and so is the middle: it keeps its place.
    expect(slide({ shift: 180, nodes: [] })).toBe(180);
  });

  it('slides to the side that has room, 8 px clear of the node', () => {
    // A node under the middle, room on its left only (another node fills the right).
    const node = box(430, 700, 200, 140);
    const right = box(640, 700, 140, 140);
    const shift = slide({ nodes: [node, right] });
    expect(at(shift).x + pill.width).toBe(node.x - 8);
    expect([node, right].some(item => overlaps(item, at(shift)))).toBe(false);
  });

  it('takes the nearer side when both have room, and the side it was on in a tie', () => {
    // 98 px to its left, 158 px to its right.
    const offCentre = box(470, 700, 120, 140);
    expect(at(slide({ nodes: [offCentre] })).x + pill.width).toBe(470 - 8);
    // 168 px either way: the side of the current shift wins, the left one from the middle.
    const centred = box(400, 700, 200, 140);
    expect(slide({ nodes: [centred], shift: 0 })).toBe(-168);
    expect(slide({ nodes: [centred], shift: 20 })).toBe(168);
    expect(slide({ nodes: [centred], shift: -20 })).toBe(-168);
  });

  it('never slides over the focus, even when that is the only room', () => {
    const node = box(430, 700, 200, 140);
    const right = box(640, 700, 140, 140);
    const selected = box(300, 770, 100, 40);
    expect(slide({ nodes: [node, right], focus: [selected] })).toBe(0);
  });

  it('keeps its place when nothing in the band is free', () => {
    const wide = box(0, 700, 1000, 140);
    expect(slide({ nodes: [wide] })).toBe(0);
    expect(slide({ nodes: [wide], shift: 60 })).toBe(60);
  });

  it('never leaves the band: past the zoom buttons on the left, before the minimap\'s corner on the right', () => {
    // Room left of the node only below the zoom buttons' end: refused, so it slides right.
    const node = box(150, 700, 400, 140);
    const shift = slide({ nodes: [node] });
    expect(at(shift).x).toBe(550 + 8);
    // Room right of the node only inside the minimap's corner: refused, so it slides left.
    const other = box(380, 700, 340, 140);
    const left = slide({ nodes: [other] });
    expect(at(left).x + pill.width).toBe(380 - 8);
    // Neither: it keeps its place.
    expect(slide({ nodes: [box(120, 700, 640, 140)] })).toBe(0);
  });

  it('gives the same answer again when its answer is fed back (no oscillation)', () => {
    for (let x = 0; x <= 1000; x += 40) {
      for (const width of [80, 200, 360]) {
        const nodes = [box(x, 700, width, 140), box(1000 - x, 760, 120, 80)];
        for (const shift of [0, -200, 150]) {
          const first = slide({ nodes, shift });
          expect(slide({ nodes, shift: first })).toBe(first);
        }
      }
    }
  });
});

describe('the island and a field being typed in', () => {
  const pill = box(440, 780, 136, 30);

  it('steps aside for a field it covers, or where a message would open it', () => {
    expect(islandYields(box(420, 790, 180, 24), pill)).toBe(true);
    // 150 px up from its bottom, 360 px across its middle: where the peek card of a message goes.
    expect(islandYields(box(340, 700, 120, 24), pill)).toBe(true);
    expect(islandYields(box(340, 600, 120, 24), pill)).toBe(false);
    expect(islandYields(box(40, 790, 120, 24), pill)).toBe(false);
    expect(islandYields(null, pill)).toBe(false);
    expect(islandYields(box(420, 790, 180, 24), null)).toBe(false);
  });
});
