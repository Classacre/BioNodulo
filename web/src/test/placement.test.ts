import { afterEach, describe, expect, it } from 'vitest';
import { createCanvasPlacementReader, findFreePosition, NODE_GAP, newNodeSize } from '../features/canvasInput/placement';
import type { NodeMetadata, WorkflowNode } from '../types';
import {
  NODE_FIELD_ROW_H, NODE_FIELDS_PAD, NODE_HEADER_H, NODE_NOTE_WIDTH, NODE_PIN_H, NODE_TEXT_FIELD_H, NODE_WIDTH,
} from '../utils/nodeLayout';
import { placementOverlaps, snippetNodeSize, type PlacementRect } from '../utils/snippetPlacement';
import { estimateNodeHeight } from '../utils/workflowThumbnail';

const size = { width: 220, height: 100 };
const visible: PlacementRect = { x: 0, y: 0, width: 1200, height: 800 };
const rectAt = (point: { x: number; y: number }): PlacementRect => ({ ...point, ...size });
const intersects = (a: PlacementRect, b: PlacementRect) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

describe('findFreePosition', () => {
  it('returns a free desired point unchanged', () => {
    const occupied = [{ x: 600, y: 400, width: 220, height: 120 }];

    expect(findFreePosition({ x: 100, y: 100 }, size, occupied, visible)).toEqual({ x: 100, y: 100 });
  });

  it('gives three adds at one point three rectangles that do not intersect', () => {
    const occupied: PlacementRect[] = [];
    for (let add = 0; add < 3; add += 1) {
      occupied.push(rectAt(findFreePosition({ x: 300, y: 200 }, size, occupied, visible)));
    }

    expect(occupied[0]).toMatchObject({ x: 300, y: 200 });
    for (const [index, a] of occupied.entries()) {
      for (const b of occupied.slice(index + 1)) expect(intersects(a, b), JSON.stringify([a, b])).toBe(false);
    }
  });

  it('steps right by the width and the gap, then down a row at the right edge of the view', () => {
    const narrow: PlacementRect = { x: 0, y: 0, width: 760, height: 800 };
    const occupied: PlacementRect[] = [];
    const placed = Array.from({ length: 4 }, () => {
      const at = findFreePosition({ x: 40, y: 40 }, size, occupied, narrow);
      occupied.push(rectAt(at));
      return at;
    });

    const column = size.width + NODE_GAP;
    const row = size.height + NODE_GAP;
    expect(placed).toEqual([
      { x: 40, y: 40 }, { x: 40 + column, y: 40 }, { x: 40, y: 40 + row }, { x: 40 + column, y: 40 + row },
    ]);
  });

  it('keeps the gap snippet placement keeps from a node beside the desired point', () => {
    const neighbour = { x: 300, y: 100, width: 220, height: 100 };
    const at = findFreePosition({ x: 100, y: 100 }, size, [neighbour], visible);

    expect(placementOverlaps(rectAt(at), neighbour)).toBe(false);
    expect(at.y).toBe(100);
  });

  it('snaps to the grid, also after stepping aside', () => {
    expect(findFreePosition({ x: 107, y: 93 }, size, [], visible, { grid: 20 })).toEqual({ x: 100, y: 100 });

    const at = findFreePosition({ x: 107, y: 93 }, size, [rectAt({ x: 100, y: 100 })], visible, { grid: 20 });
    expect(at.x % 20).toBe(0);
    expect(at.y % 20).toBe(0);
    expect(placementOverlaps(rectAt(at), rectAt({ x: 100, y: 100 }))).toBe(false);
  });

  it('finds the gap nearest the point when there is no room to the right or below in view', () => {
    // The point is low in the view, right next to a node: no column to the
    // right and no row below fits, but there is room just left of it.
    const view: PlacementRect = { x: 0, y: 0, width: 1000, height: 700 };
    const occupied = [
      { x: 20, y: 120, width: 220, height: 120 },
      { x: 720, y: 300, width: 220, height: 200 },
    ];
    const at = findFreePosition({ x: 600, y: 420 }, { width: 220, height: 230 }, occupied, view);
    const rect = { ...at, width: 220, height: 230 };

    expect(occupied.some(other => placementOverlaps(rect, other))).toBe(false);
    expect(rect.x + rect.width).toBeLessThanOrEqual(view.width);
    expect(rect.y + rect.height).toBeLessThanOrEqual(view.height);
    expect(Math.hypot(at.x - 600, at.y - 420)).toBeLessThan(200);
  });

  it('lets snippet placement choose when the view has no free spot left', () => {
    const small: PlacementRect = { x: 0, y: 0, width: 300, height: 160 };
    const occupied = [{ x: 0, y: 0, width: 300, height: 160 }];
    const at = findFreePosition({ x: 20, y: 20 }, size, occupied, small);

    expect(occupied.some(rect => placementOverlaps(rectAt(at), rect))).toBe(false);
  });

  it('rounds a point it leaves where it was asked for', () => {
    expect(findFreePosition({ x: 10.4, y: 19.6 }, size, [], null)).toEqual({ x: 10, y: 20 });
  });
});

describe('a node asked for at a point near the edge of the view or an overlay', () => {
  const inView = (at: { x: number; y: number }, view = visible, box = size) => at.x >= view.x + 8 && at.y >= view.y + 8
    && at.x + box.width <= view.x + view.width - 8 && at.y + box.height <= view.y + view.height - 8;

  it('P1: lands whole in view, 8 in from the edge, at the nearest such point', () => {
    expect(findFreePosition({ x: -50, y: 300 }, size, [], visible)).toEqual({ x: 8, y: 300 });
    expect(findFreePosition({ x: 1100, y: 300 }, size, [], visible)).toEqual({ x: 1200 - 8 - 220, y: 300 });
    expect(findFreePosition({ x: 400, y: -30 }, size, [], visible)).toEqual({ x: 400, y: 8 });
    expect(findFreePosition({ x: 400, y: 760 }, size, [], visible)).toEqual({ x: 400, y: 800 - 8 - 100 });
  });

  it('P2: beside an overlay, moves 8 clear of it to the nearer side that stays in view', () => {
    const view = { x: 0, y: 0, width: 1000, height: 600 };
    const minimap = { x: 800, y: 450, width: 180, height: 130 };
    // Below and right of the minimap leave the view; above (78 up) is nearer than left (128 across).
    const at = findFreePosition({ x: 700, y: 420 }, size, [], view, { overlays: [minimap] });
    expect(at).toEqual({ x: 700, y: 450 - 8 - 100 });
    expect(placementOverlaps(rectAt(at), minimap, 8)).toBe(false);
    expect(inView(at, view)).toBe(true);
  });

  it('P3: a box wider than the view keeps its left 8 in', () => {
    const wide = { width: 1300, height: 100 };
    expect(findFreePosition({ x: 300, y: 200 }, wide, [], visible).x).toBe(8);
    expect(findFreePosition({ x: -300, y: 200 }, wide, [], visible).x).toBe(8);
  });

  it('P4: on a grid, the point is snapped and then kept inside on the grid', () => {
    const at = findFreePosition({ x: 1107, y: 93 }, size, [], visible, { grid: 20 });
    expect(at).toEqual({ x: 960, y: 100 });
    expect(inView(at)).toBe(true);
    expect(findFreePosition({ x: -7, y: 3 }, size, [], visible, { grid: 20 })).toEqual({ x: 20, y: 20 });
  });

  it('P5: when the spot is taken, goes to the gap nearest the point, not the one nearest the middle of the view', () => {
    // The bottom right of the view is taken, the middle and the top right are free; the point is beside the minimap.
    const view = { x: 0, y: 0, width: 1376, height: 770 };
    const minimap = { x: 1161, y: 609, width: 200, height: 150 };
    const occupied = [{ x: 1000, y: 300, width: 376, height: 470 }, { x: 0, y: 0, width: 220, height: 100 }];
    const at = findFreePosition({ x: 1130, y: 680 }, size, occupied, view, { overlays: [minimap] });
    expect(occupied.some(rect => placementOverlaps(rectAt(at), rect))).toBe(false);
    expect(placementOverlaps(rectAt(at), minimap, 8)).toBe(false);
    expect(inView(at, view)).toBe(true);
    // The point, moved clear of the minimap, is (1130, 501): the top-right gap is about 340 away, the middle 580.
    expect(Math.hypot(at.x - 1130, at.y - 501)).toBeLessThan(400);
  });

  it('P6: with no view known, keeps the point', () => {
    expect(findFreePosition({ x: -500, y: 2000 }, size, [], null)).toEqual({ x: -500, y: 2000 });
  });
});

describe('the canvas placement reader', () => {
  afterEach(() => document.body.replaceChildren());
  function host(insets: { left?: number; right?: number } = {}): HTMLElement {
    const element = document.createElement('div');
    element.style.setProperty('--left-panel-inset', `${insets.left ?? 0}px`);
    element.style.setProperty('--right-panel-inset', `${insets.right ?? 0}px`);
    element.getBoundingClientRect = () => ({ left: 100, top: 50, right: 1100, bottom: 650, width: 1000, height: 600 }) as DOMRect;
    document.body.append(element);
    return element;
  }
  const nodes: WorkflowNode[] = [
    { id: 'a', type: 'debug', position: [10, 20], params: {} },
    { id: 'frame', type: 'group', position: [0, 0], params: {}, ui: { width: 800, height: 600 } },
    { id: 'b', type: 'debug', position: [400, 20], params: {} },
  ];

  it('sees the canvas minus the panels docked over it, in flow coordinates', () => {
    const element = host({ left: 300, right: 100 });
    const reader = createCanvasPlacementReader({
      host: () => element,
      // A view at 50 %, panned so the canvas's top-left corner is the flow origin.
      screenToFlow: ({ x, y }) => ({ x: (x - 100) * 2, y: (y - 50) * 2 }),
      nodes: () => nodes, objectInfo: () => ({}), measured: () => undefined, snapGrid: () => null,
    });

    expect(reader.visibleRect()).toEqual({ x: 600, y: 0, width: 1200, height: 1200 });
  });

  it('sees the minimap and the zoom buttons over the view, and a new node does not land under them', () => {
    const element = host();
    const overlay = (className: string, box: { left: number; top: number; width: number; height: number }) => {
      const child = document.createElement('div');
      child.className = className;
      child.getBoundingClientRect = () => ({ ...box, right: box.left + box.width, bottom: box.top + box.height }) as DOMRect;
      element.append(child);
    };
    overlay('react-flow__minimap', { left: 900, top: 500, width: 180, height: 130 });
    overlay('react-flow__controls', { left: 110, top: 520, width: 30, height: 120 });
    const reader = createCanvasPlacementReader({
      host: () => element, screenToFlow: ({ x, y }) => ({ x: x - 100, y: y - 50 }),
      nodes: () => [], objectInfo: () => ({}), measured: () => undefined, snapGrid: () => null,
    });

    const overlays = reader.overlayRects!();
    // Each with the 6 px a reveal counts as under it.
    expect(overlays).toEqual([
      { x: 794, y: 444, width: 192, height: 142 },
      { x: 4, y: 464, width: 42, height: 132 },
    ]);
    expect(reader.occupiedRects()).toEqual([]);
    // Three adds at the bottom right of the view keep clear of the minimap, and stay in view.
    const visibleRect = reader.visibleRect()!;
    const placed: PlacementRect[] = [];
    for (let add = 0; add < 3; add += 1) {
      placed.push(rectAt(findFreePosition({ x: 560, y: 400 }, size, placed, visibleRect, { overlays })));
    }
    for (const rect of placed) {
      expect(intersects(rect, overlays[0]), JSON.stringify(rect)).toBe(false);
      expect(rect.y + rect.height <= visibleRect.y + visibleRect.height && rect.y >= visibleRect.y, JSON.stringify(rect)).toBe(true);
    }
  });

  it('finds the gap beside an overlay when stepping finds none, as at 1024 px with the Nodes panel open', () => {
    // Measured live: the view right of the panel, the minimap, and a Debug node 140 high in the middle of the view.
    const view: PlacementRect = { x: 340, y: 0, width: 620, height: 570 };
    const minimap = { x: 794, y: 495, width: 152, height: 114 };
    const node = { width: 220, height: 140 };
    const drawn: PlacementRect[] = [{ x: 540, y: 215, ...node }];
    for (let add = 0; add < 2; add += 1) {
      drawn.push({ ...findFreePosition({ x: 540, y: 215 }, node, drawn, view, { overlays: [minimap] }), ...node });
    }
    for (const [index, rect] of drawn.entries()) {
      expect(rect.y >= view.y && rect.y + rect.height <= view.y + view.height, JSON.stringify(rect)).toBe(true);
      expect(intersects(rect, minimap), JSON.stringify(rect)).toBe(false);
      for (const other of drawn.slice(index + 1)) expect(intersects(rect, other), JSON.stringify([rect, other])).toBe(false);
    }
  });

  it('comes close to an overlay, as to the edge of the view, rather than leave the view', () => {
    const narrow: PlacementRect = { x: 0, y: 0, width: 620, height: 560 };
    const minimap = { x: 454, y: 452, width: 150, height: 108 };
    const placed: PlacementRect[] = [];
    for (let add = 0; add < 3; add += 1) {
      placed.push(rectAt(findFreePosition({ x: 200, y: 190 }, size, placed, narrow, { overlays: [minimap] })));
    }
    expect(placed[1]).toMatchObject({ x: 200, y: 190 + size.height + NODE_GAP });
    for (const rect of placed) {
      expect(intersects(rect, minimap), JSON.stringify(rect)).toBe(false);
      expect(rect.y >= narrow.y && rect.y + rect.height <= narrow.y + narrow.height, JSON.stringify(rect)).toBe(true);
    }
  });

  it('counts every node but a group frame as taken, at its measured size where there is one', () => {
    const reader = createCanvasPlacementReader({
      host: () => null, screenToFlow: point => point, nodes: () => nodes, objectInfo: () => ({}),
      measured: id => (id === 'a' ? { width: 260, height: 90 } : undefined),
      snapGrid: () => 20,
    });

    const rects = reader.occupiedRects();
    expect(rects).toHaveLength(2);
    expect(rects[0]).toEqual({ x: 10, y: 20, width: 260, height: 90 });
    expect(rects[1]).toMatchObject({ x: 400, y: 20, width: 220 });
    expect(reader.visibleRect()).toBeNull();
    expect(reader.snapGrid()).toBe(20);
  });
});

describe('the size of a node not drawn yet', () => {
  const debug = {
    id: 'debug', display_name: 'Debug', category: 'utils',
    input_types: {
      required: { value: { type: '*' } },
      optional: {
        label: { type: 'STRING', default: '' },
        log_level: { type: 'STRING', default: 'info', options: ['info', 'warn'] },
        show_type: { type: 'BOOLEAN', default: true },
        note: { type: 'STRING', default: '', multiline: true },
      },
    },
    return_types: ['STRING'],
  } as unknown as NodeMetadata;
  const node = (meta: NodeMetadata, ui?: WorkflowNode['ui']): WorkflowNode => ({ id: 'n', type: meta.id, position: [0, 0], params: {}, ui });

  it('counts the header, the port rows side by side and the fields as the node body draws them', () => {
    // One input row beside one output row; three one-line fields and one text box of one line.
    const fields = 3 * NODE_FIELD_ROW_H + NODE_TEXT_FIELD_H;
    expect(newNodeSize(node(debug), debug)).toEqual({
      width: NODE_WIDTH, height: NODE_HEADER_H + 2 + NODE_PIN_H + fields + NODE_FIELDS_PAD + 2,
    });
    expect(newNodeSize(node(debug), debug).height).toBe(estimateNodeHeight(node(debug), debug, []));
  });

  it('is the size snippet placement gives a node it has not measured, and sized as drawn for notes and resized nodes', () => {
    expect(snippetNodeSize(node(debug), debug)).toEqual(newNodeSize(node(debug), debug));
    const note = { id: 'note', display_name: 'Note', category: 'utils', visual_only: true } as NodeMetadata;
    expect(newNodeSize(node(note), note)).toEqual({ width: NODE_NOTE_WIDTH, height: estimateNodeHeight(node(note), note, []) });
    expect(newNodeSize(node(debug, { width: 300, height: 500 }), debug)).toEqual({ width: 300, height: 500 });
  });
});
