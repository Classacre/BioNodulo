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

  it('is smaller than the allowance snippet placement makes for whole groups, and sized as drawn for notes and resized nodes', () => {
    expect(newNodeSize(node(debug), debug).height).toBeLessThan(snippetNodeSize(node(debug), debug).height);
    const note = { id: 'note', display_name: 'Note', category: 'utils', visual_only: true } as NodeMetadata;
    expect(newNodeSize(node(note), note)).toEqual({ width: NODE_NOTE_WIDTH, height: estimateNodeHeight(node(note), note, []) });
    expect(newNodeSize(node(debug, { width: 300, height: 500 }), debug)).toEqual({ width: 300, height: 500 });
  });
});
