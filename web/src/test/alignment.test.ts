import { describe, expect, it } from 'vitest';
import { alignRects, distributeRects, type AlignRect } from '../components/canvas/alignment';

const rects: AlignRect[] = [
  { id: 'a', x: 10, y: 0, width: 100, height: 40 },
  { id: 'b', x: 200, y: 50, width: 60, height: 80 },
  { id: 'c', x: 90, y: 300, width: 200, height: 20 },
];

function applied(moves: Map<string, { x: number; y: number }>, from = rects): AlignRect[] {
  return from.map(rect => ({ ...rect, ...moves.get(rect.id) }));
}

describe('align', () => {
  it('gives three nodes the same left edge, the left-most one', () => {
    const moved = applied(alignRects(rects, 'left'));
    expect(moved.map(rect => rect.x)).toEqual([10, 10, 10]);
    expect(moved.map(rect => rect.y)).toEqual([0, 50, 300]);
  });

  it('lines up right edges, tops and bottoms on the outermost one', () => {
    expect(applied(alignRects(rects, 'right')).map(rect => rect.x + rect.width)).toEqual([290, 290, 290]);
    expect(applied(alignRects(rects, 'top')).map(rect => rect.y)).toEqual([0, 0, 0]);
    expect(applied(alignRects(rects, 'bottom')).map(rect => rect.y + rect.height)).toEqual([320, 320, 320]);
  });

  it('puts centres on one vertical line (centerH) or one horizontal line (centerV), the middle of them all', () => {
    expect(applied(alignRects(rects, 'centerH')).map(rect => rect.x + rect.width / 2)).toEqual([150, 150, 150]);
    expect(applied(alignRects(rects, 'centerV')).map(rect => rect.y + rect.height / 2)).toEqual([160, 160, 160]);
  });

  it('returns only what moves, and never moves a pinned node, which still counts as an edge', () => {
    const pinned = [{ ...rects[0], x: 0, locked: true }, rects[1], rects[2]];
    const moves = alignRects(pinned, 'left');
    expect(moves.has('a')).toBe(false);
    expect(applied(moves, pinned).map(rect => rect.x)).toEqual([0, 0, 0]);
    expect(alignRects([rects[0], { ...rects[1], x: 10 }], 'left').size).toBe(0);
    expect(alignRects([rects[0]], 'left').size).toBe(0);
  });
});

describe('distribute', () => {
  it('equalises the horizontal gaps between three nodes, the outer two staying', () => {
    const row: AlignRect[] = [
      { id: 'a', x: 0, y: 0, width: 100, height: 40 },
      { id: 'b', x: 120, y: 10, width: 50, height: 40 },
      { id: 'c', x: 400, y: 20, width: 100, height: 40 },
    ];
    const moved = applied(distributeRects(row, 'h'), row);
    const sorted = [...moved].sort((p, q) => p.x - q.x);
    const gaps = sorted.slice(1).map((rect, index) => rect.x - (sorted[index].x + sorted[index].width));
    expect(gaps[0]).toBeCloseTo(gaps[1], 0);
    expect(moved.find(rect => rect.id === 'a')!.x).toBe(0);
    expect(moved.find(rect => rect.id === 'c')!.x).toBe(400);
    expect(moved.map(rect => rect.y)).toEqual([0, 10, 20]);
  });

  it('equalises vertical gaps in the order the nodes have', () => {
    const column: AlignRect[] = [
      { id: 'top', x: 0, y: 0, width: 50, height: 50 },
      { id: 'low', x: 0, y: 500, width: 50, height: 50 },
      { id: 'mid', x: 0, y: 60, width: 50, height: 100 },
      { id: 'mid2', x: 0, y: 200, width: 50, height: 50 },
    ];
    const moved = applied(distributeRects(column, 'v'), column).sort((p, q) => p.y - q.y);
    expect(moved.map(rect => rect.id)).toEqual(['top', 'mid', 'mid2', 'low']);
    const gaps = moved.slice(1).map((rect, index) => rect.y - (moved[index].y + moved[index].height));
    for (const gap of gaps) expect(gap).toBeCloseTo(gaps[0], 0);
  });

  it('needs three nodes that may move', () => {
    expect(distributeRects(rects.slice(0, 2), 'h').size).toBe(0);
    expect(distributeRects([...rects.slice(0, 2), { ...rects[2], locked: true }], 'h').size).toBe(0);
  });
});
