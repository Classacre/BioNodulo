import { describe, expect, it } from 'vitest';
import { findSnippetPlacement, placementBounds, placementOverlaps, snippetNodeSize, type PlacementRect } from '../utils/snippetPlacement';
import type { NodeMetadata, WorkflowNode } from '../types';
import { NODE_WIDTH } from '../utils/nodeLayout';
import { estimateNodeHeight } from '../utils/workflowThumbnail';

const visible = { x: -600, y: -300, width: 1500, height: 1000 };
const existing = [
  { x: -390, y: 0, width: 260, height: 120 },
  { x: 0, y: 0, width: 220, height: 280 },
  { x: 440, y: 0, width: 220, height: 280 },
];
const size = { width: 1050, height: 280 };
const at = (position: { x: number; y: number }, dimensions = size): PlacementRect => ({ ...position, width: dimensions.width, height: dimensions.height });

describe('collision-aware snippet placement', () => {
  it('centers the entire snippet in an empty panned/zoomed viewport', () => {
    const position = findSnippetPlacement([], size, visible);
    expect(position).toEqual({ x: -375, y: 60, needsReveal: false });
    expect(position.x + size.width / 2).toBe(visible.x + visible.width / 2);
  });

  it('finds a visible gap for the actual three-node audit layout without moving existing nodes', () => {
    const before = structuredClone(existing);
    const position = findSnippetPlacement(existing, size, visible);
    expect(existing.some(rect => placementOverlaps(at(position), rect))).toBe(false);
    expect(position.needsReveal).toBe(false);
    expect(position.x).toBeGreaterThanOrEqual(visible.x + 24);
    expect(position.x + size.width).toBeLessThanOrEqual(visible.x + visible.width - 24);
    expect(position.y).toBeGreaterThanOrEqual(visible.y + 24);
    expect(position.y + size.height).toBeLessThanOrEqual(visible.y + visible.height - 24);
    expect(findSnippetPlacement(existing, size, visible)).toEqual(position);
    expect(existing).toEqual(before);
  });

  it('treats earlier insertions as obstacles and keeps the same internal bounding box', () => {
    const first = findSnippetPlacement(existing, size, visible);
    const second = findSnippetPlacement([...existing, at(first)], size, visible);
    expect(placementOverlaps(at(first), at(second))).toBe(false);
    expect(existing.some(rect => placementOverlaps(at(second), rect))).toBe(false);
  });

  it('uses a collision-free fallback and requests reveal when the group cannot fit', () => {
    const crowded = { x: -100, y: -100, width: 200, height: 150 };
    const position = findSnippetPlacement(existing, size, crowded);
    expect(position.needsReveal).toBe(true);
    expect(existing.some(rect => placementOverlaps(at(position), rect))).toBe(false);
    expect(Number.isFinite(position.x) && Number.isFinite(position.y)).toBe(true);
  });

  it('checks all obstacles even when the nearest-candidate search is bounded', () => {
    const many = Array.from({ length: 40 }, (_, index) => ({ x: index * 300, y: index * 120,
      width: 260, height: 300 }));
    const position = findSnippetPlacement(many, size, visible);
    expect(many.some(rect => placementOverlaps(at(position), rect))).toBe(false);
  });

  it('does not confuse an original negative bounding-box origin with the desired placement', () => {
    const bounds = placementBounds(existing);
    expect(bounds).toEqual({ x: -390, y: 0, width: 1050, height: 280 });
    const position = findSnippetPlacement(existing, bounds, visible);
    expect(existing.some(rect => placementOverlaps(at(position, bounds), rect))).toBe(false);
    expect(placementBounds([])).toEqual({ x: 0, y: 0, width: 0, height: 0 });
  });
});

describe('the gap search beside what lies over the view', () => {
  it('keeps the overlay gap from an overlay and the node gap from nodes', () => {
    const view = { x: 0, y: 0, width: 400, height: 300 };
    const overlay = { x: 0, y: 0, width: 400, height: 150 };
    const size = { width: 100, height: 100 };
    // The lowest spot in view (176) is 26 px below the overlay: clear by 8, not by the 40 kept between nodes.
    expect(findSnippetPlacement([], size, view, { overlays: [overlay], overlayGap: 8 })).toMatchObject({ y: 176, needsReveal: false });
    expect(findSnippetPlacement([], size, view, { overlays: [overlay] }).y).not.toBe(176);
  });
  it('ranks the free spots by a point it is given instead of the middle of the view', () => {
    const view = { x: 0, y: 0, width: 1000, height: 600 };
    const size = { width: 100, height: 100 };
    const existing = [{ x: 300, y: 150, width: 400, height: 300 }];
    const towards = { x: 800, y: 400 };
    const near = findSnippetPlacement(existing, size, view, { towards });
    const middle = findSnippetPlacement(existing, size, view);
    expect(Math.hypot(near.x - towards.x, near.y - towards.y)).toBeLessThan(Math.hypot(middle.x - towards.x, middle.y - towards.y));
    expect(near).toMatchObject({ x: 800, y: 400, needsReveal: false });
    expect(existing.some(rect => placementOverlaps(at(near, size), rect))).toBe(false);
  });
});

describe('snippet node bounds', () => {
  const node: WorkflowNode = { id: 'note', type: 'note', position: [0, 0], params: { text: 'A'.repeat(600) } };

  it('uses unscaled live DOM size instead of zoomed or estimated dimensions', () => {
    expect(snippetNodeSize(node, undefined, { width: 400, height: 700 })).toEqual({ width: 400, height: 700 });
  });

  it('honors user size, collapse, reroutes and long metadata-free notes', () => {
    expect(snippetNodeSize({ ...node, ui: { width: 300, height: 900 } })).toEqual({ width: 300, height: 900 });
    expect(snippetNodeSize({ ...node, ui: { width: 300, height: 900, collapsed: true } })).toEqual({ width: 300, height: 32 });
    expect(snippetNodeSize({ ...node, type: 'reroute' })).toEqual({ width: 20, height: 20 });
    expect(snippetNodeSize(node).height).toBeGreaterThan(350);
    expect(snippetNodeSize(node, undefined, { width: Infinity, height: NaN }).height).toBeGreaterThan(350);
  });

  it('sizes an unseen ordinary node as the editor estimates its body draws it', () => {
    const meta = { id: 'example', input_types: { required: {
      table: { type: 'TABLE', forceInput: true }, text: { type: 'STRING' }, options: { type: 'JSON' },
    } }, return_types: ['STRING'] } as NodeMetadata;
    const unseen = { ...node, type: 'example', params: { text: 'Hello', options: '{}' } };
    expect(snippetNodeSize(unseen, meta)).toEqual({ width: NODE_WIDTH, height: estimateNodeHeight(unseen, meta, []) });
  });
});
