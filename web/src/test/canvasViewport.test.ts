import { afterEach, describe, expect, it } from 'vitest';

import {
  DEFAULT_POSITION,
  newNodePosition,
  setCanvasPlacementReader,
  type CanvasPlacementReader,
} from '../state/canvasViewport';

/**
 * A node added from the library used to land at a fixed point near the flow
 * origin, so once you had panned anywhere it arrived off-screen behind the
 * graph: "i have to move to the centre and bring it to the back". It should
 * arrive where the user is looking.
 *
 * The screen-to-flow conversion itself is React Flow's `screenToFlowPosition`,
 * so what is left to test here is the centre and the fallback behaviour.
 * Keeping several additions apart is placement's job (placement.test.ts).
 */
afterEach(() => setCanvasPlacementReader(null));

function reader(visible: ReturnType<CanvasPlacementReader['visibleRect']>): CanvasPlacementReader {
  return { visibleRect: () => visible, occupiedRects: () => [], snapGrid: () => null };
}

describe('new node position', () => {
  it('is the centre of what the canvas shows once it has registered', () => {
    setCanvasPlacementReader(reader({ x: 3800, y: 1900, width: 400, height: 200 }));

    expect(newNodePosition()).toEqual([4000, 2000]);
  });

  it('is the same point every time: no random spread', () => {
    setCanvasPlacementReader(reader({ x: -100, y: -50, width: 200, height: 100 }));

    const positions = new Set(Array.from({ length: 8 }, () => newNodePosition().join(',')));

    expect([...positions]).toEqual(['0,0']);
  });

  it('falls back before the canvas mounts', () => {
    expect(newNodePosition()).toEqual(DEFAULT_POSITION);
  });

  it('falls back when the canvas has no size yet', () => {
    // A container measured before layout reports 0x0; placing a node at the
    // resulting NaN would lose it entirely.
    setCanvasPlacementReader(reader(null));
    expect(newNodePosition()).toEqual(DEFAULT_POSITION);

    setCanvasPlacementReader(reader({ x: Number.NaN, y: 0, width: 10, height: 10 }));
    expect(newNodePosition()).toEqual(DEFAULT_POSITION);
  });
});
