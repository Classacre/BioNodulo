import { describe, expect, it } from 'vitest';
import { arrangeNodes } from '../components/canvas/model/arrange';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { packLayout } from '../utils/packLayout';

// The session's 160-node graph: 40 chains of three nodes and 40 single nodes.
function sessionGraph() {
  const items: { id: string; width: number; height: number }[] = [];
  const edges: { from: string; to: string }[] = [];
  for (let chain = 0; chain < 40; chain += 1) {
    items.push({ id: `s_${chain}`, width: 220, height: 130 }, { id: `d1_${chain}`, width: 220, height: 90 }, { id: `d2_${chain}`, width: 220, height: 90 });
    edges.push({ from: `s_${chain}`, to: `d1_${chain}` }, { from: `d1_${chain}`, to: `d2_${chain}` });
  }
  for (let single = 0; single < 40; single += 1) items.push({ id: `m_${single}`, width: 220, height: 160 });
  return { items, edges };
}

function bounds(positions: Map<string, { x: number; y: number }>, items: { id: string; width: number; height: number }[]) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const item of items) {
    const p = positions.get(item.id)!;
    minX = Math.min(minX, p.x); minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + item.width); maxY = Math.max(maxY, p.y + item.height);
  }
  return { width: maxX - minX, height: maxY - minY };
}

function overlaps(positions: Map<string, { x: number; y: number }>, items: { id: string; width: number; height: number }[]): boolean {
  return items.some((a, i) => items.slice(i + 1).some(b => {
    const pa = positions.get(a.id)!; const pb = positions.get(b.id)!;
    return pa.x < pb.x + b.width && pb.x < pa.x + a.width && pa.y < pb.y + b.height && pb.y < pa.y + a.height;
  }));
}

describe('packed arrange', () => {
  it('lays 40 three-node chains and 40 single nodes out as a block, not a strip', () => {
    const { items, edges } = sessionGraph();
    for (const aspect of [16 / 9, 1440 / 900, 1024 / 700, 1]) {
      const positions = packLayout(items, edges, { aspect });
      const box = bounds(positions, items);
      expect(positions.size).toBe(160);
      // The block has about the shape that was asked for, within what whole rows allow.
      expect(box.width / box.height / aspect, `aspect ${aspect}`).toBeGreaterThan(0.7);
      expect(box.width / box.height / aspect, `aspect ${aspect}`).toBeLessThan(1.45);
      expect(overlaps(positions, items)).toBe(false);
    }
  });

  it('keeps each chain in one row, left to right, and puts the single nodes after the chains', () => {
    const { items, edges } = sessionGraph();
    const positions = packLayout(items, edges, { aspect: 16 / 10 });
    for (let chain = 0; chain < 40; chain += 1) {
      const [s, d1, d2] = [`s_${chain}`, `d1_${chain}`, `d2_${chain}`].map(id => positions.get(id)!);
      expect(s.x).toBeLessThan(d1.x);
      expect(d1.x).toBeLessThan(d2.x);
    }
    const lowestChain = Math.max(...items.filter(item => !item.id.startsWith('m_')).map(item => positions.get(item.id)!.y + item.height));
    const highestSingle = Math.min(...items.filter(item => item.id.startsWith('m_')).map(item => positions.get(item.id)!.y));
    expect(highestSingle).toBeGreaterThan(lowestChain);
  });

  it('picks the row width that leaves the nodes largest in the frame', () => {
    const { items, edges } = sessionGraph();
    // What a fit leaves of a 960 x 624 canvas: four chains to a row fit larger than five.
    const frame = 874 / 542;
    const zoom = (box: { width: number; height: number }) => Math.min(874 / box.width, 542 / box.height);
    const chosen = bounds(packLayout(items, edges, { aspect: frame }), items);
    // Four chains, each on the next free column of the grid (300 apart): 80 between two.
    expect(chosen.width).toBe(4 * 820 + 3 * 80);
    // No other number of chains to a row does better; a frame taller than wide takes fewer.
    for (const aspect of [0.4, 0.8, 1.2, 2.4, 4]) {
      expect(zoom(bounds(packLayout(items, edges, { aspect }), items)), `aspect ${aspect}`).toBeLessThanOrEqual(zoom(chosen) + 1e-9);
    }
    expect(bounds(packLayout(items, edges, { aspect: 0.8 }), items).width).toBeLessThan(chosen.width);
  });

  it('lays the single nodes out in rows of even length', () => {
    const { items, edges } = sessionGraph();
    const positions = packLayout(items, edges, { aspect: 1024 / 700 });
    const rows = new Map<number, number>();
    for (const item of items.filter(candidate => candidate.id.startsWith('m_'))) {
      const { y } = positions.get(item.id)!;
      rows.set(y, (rows.get(y) ?? 0) + 1);
    }
    const lengths = [...rows.values()];
    expect(lengths.reduce((sum, length) => sum + length, 0)).toBe(40);
    // Not full rows and one node left over: the last row is short by less than the number of rows.
    expect(Math.max(...lengths) - Math.min(...lengths)).toBeLessThan(lengths.length);
    expect(Math.min(...lengths)).toBeGreaterThan(1);

    // Seven nodes that fit five to a row make two rows either way: four and three, not five and two.
    const seven = Array.from({ length: 7 }, (_, index) => ({ id: `n${index}`, width: 200, height: 100 }));
    const placed = packLayout(seven, [], { aspect: 6 });
    const perRow = new Map<number, number>();
    for (const item of seven) perRow.set(placed.get(item.id)!.y, (perRow.get(placed.get(item.id)!.y) ?? 0) + 1);
    expect([...perRow.values()]).toEqual([4, 3]);
  });

  it('stands every node on one grid of columns and lines up the tops of a chain, whatever the widths and heights', () => {
    // The live look's 32 nodes: four copies of String -> String Operations -> Debug, String -> Debug and three
    // single nodes, each as wide as its labels and as tall as its fields.
    const items: { id: string; width: number; height: number }[] = [];
    const edges: { from: string; to: string }[] = [];
    for (let copy = 0; copy < 4; copy += 1) {
      items.push(
        { id: `s${copy}`, width: 220, height: 128 }, { id: `u${copy}`, width: 300, height: 113 }, { id: `d${copy}`, width: 260, height: 123 },
        { id: `t${copy}`, width: 220, height: 128 }, { id: `e${copy}`, width: 260, height: 123 },
        { id: `m${copy}`, width: 240, height: 186 }, { id: `n${copy}`, width: 200, height: 90 }, { id: `q${copy}`, width: 320, height: 200 },
      );
      edges.push({ from: `s${copy}`, to: `u${copy}` }, { from: `u${copy}`, to: `d${copy}` }, { from: `t${copy}`, to: `e${copy}` });
    }
    for (const aspect of [1440 / 900, 1024 / 700]) {
      const positions = packLayout(items, edges, { aspect });
      expect(overlaps(positions, items)).toBe(false);
      // The widest node is 320 px: columns every 400 px, the same in every row.
      const columns = new Set(items.map(item => positions.get(item.id)!.x));
      for (const x of columns) expect(x % 400, `x ${x}`).toBe(0);
      for (let copy = 0; copy < 4; copy += 1) {
        const tops = [`s${copy}`, `u${copy}`, `d${copy}`].map(id => positions.get(id)!.y);
        expect(new Set(tops).size, `chain ${copy}`).toBe(1);
        expect(positions.get(`t${copy}`)!.y).toBe(positions.get(`e${copy}`)!.y);
      }
    }
  });

  it('keeps a column clear when a taller node of another column holds a line up', () => {
    // n0 -> n1 -> n2 and n0 -> n3: n3 and n1 share a column, n2 (300 high) shares n1's line. Taking the
    // highest top of a line for every node of it lifted n1 into n3.
    const items = [
      { id: 'n0', width: 260, height: 200 }, { id: 'n1', width: 260, height: 200 },
      { id: 'n2', width: 260, height: 300 }, { id: 'n3', width: 260, height: 80 },
    ];
    const edges = [{ from: 'n0', to: 'n1' }, { from: 'n1', to: 'n2' }, { from: 'n0', to: 'n3' }];
    const positions = packLayout(items, edges);
    expect(overlaps(positions, items)).toBe(false);
    const [n1, n3] = [positions.get('n1')!, positions.get('n3')!];
    expect(n1.x).toBe(n3.x);
    // Dagre's 40 px between two nodes of one column, kept.
    expect(Math.abs(n1.y - n3.y)).toBeGreaterThanOrEqual(80 + 40);
    // n1 and n2 still share a line.
    expect(positions.get('n2')!.y).toBe(n1.y);
  });

  it('never makes nodes overlap, in random trees and forests of mixed sizes', () => {
    // A seeded generator (mulberry32), so a failure can be replayed.
    let seed = 20261210;
    const random = () => {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    const between = (low: number, high: number) => low + Math.floor(random() * (high - low + 1));
    for (let trial = 0; trial < 300; trial += 1) {
      const count = between(4, 13);
      const tall = trial % 2 === 0 ? 300 : 460;
      const items = Array.from({ length: count }, (_, index) => ({ id: `n${index}`, width: between(220, 360), height: between(60, tall) }));
      const edges: { from: string; to: string }[] = [];
      // Each node but the first hangs from an earlier one; one in eight starts a part of its own.
      for (let index = 1; index < count; index += 1) {
        if (random() < 0.125) continue;
        edges.push({ from: `n${between(0, index - 1)}`, to: `n${index}` });
      }
      for (const aspect of [1440 / 900, 1024 / 700]) {
        const positions = packLayout(items, edges, { aspect });
        expect(positions.size).toBe(count);
        expect(overlaps(positions, items), `trial ${trial}, aspect ${aspect}`).toBe(false);
      }
    }
  });

  it('places a lone node at the origin and returns nothing for nothing', () => {
    expect(packLayout([{ id: 'a', width: 100, height: 50 }], [])).toEqual(new Map([['a', { x: 0, y: 0 }]]));
    expect(packLayout([], []).size).toBe(0);
  });

  it('arranges the top-level nodes where they started, leaving frames, their nodes and pinned nodes in place', () => {
    const node = (id: string, x: number, y: number, extra: Partial<WorkflowNode> = {}): WorkflowNode => ({
      id, type: 'trim', position: [x, y], params: {}, ...extra,
    });
    const nodes = [
      node('a', 500, 300), node('b', 900, 700), node('c', 2000, 50),
      node('pinned', 40, 40, { ui: { pinned: true } }),
      { id: 'g', type: 'group', position: [0, 900], params: {} } as WorkflowNode,
      node('child', 30, 950, { parentId: 'g' }),
    ];
    const edges: WorkflowEdge[] = [{ id: 'e', from: { node: 'a', output: 'o' }, to: { node: 'b', input: 'i' } }];
    const arranged = arrangeNodes(nodes, edges, () => ({ width: 200, height: 100 }), 1.6);
    const at = (id: string) => arranged.find(n => n.id === id)!.position;

    expect(Math.min(at('a')[0], at('c')[0])).toBe(500);
    expect(Math.min(at('a')[1], at('c')[1])).toBe(50);
    expect(at('a')[1]).toBe(at('b')[1]);
    expect(at('a')[0]).toBeLessThan(at('b')[0]);
    for (const id of ['pinned', 'g', 'child']) expect(at(id)).toEqual(nodes.find(n => n.id === id)!.position);
  });
});
