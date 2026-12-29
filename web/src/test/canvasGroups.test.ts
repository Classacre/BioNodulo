import { describe, expect, it } from 'vitest';
import { applyDeletion, deletionPlan, settleFrames } from '../components/canvas/model/groups';
import { isFlagOn, withFlag } from '../components/canvas/model/nodeFlags';
import type { WorkflowNode } from '../types';

const SIZE = { width: 200, height: 80 };
const sizeOf = () => SIZE;

function node(id: string, x: number, y: number, extra: Partial<WorkflowNode> = {}): WorkflowNode {
  return { id, type: 'trim', position: [x, y], params: {}, ...extra };
}

function frame(id: string, x: number, y: number, width: number, height: number): WorkflowNode {
  return { id, type: 'group', position: [x, y], params: {}, ui: { title: 'Frame', width, height } };
}

const byId = (nodes: WorkflowNode[], id: string) => nodes.find(candidate => candidate.id === id)!;

describe('deleting with group frames', () => {
  const nodes = [
    frame('g', 0, 0, 600, 300),
    node('a', 30, 60, { parentId: 'g' }),
    node('b', 300, 60, { parentId: 'g', ui: { pinned: true } }),
    node('c', 900, 0),
  ];

  it('removes a frame selected alone and lets its nodes go free where they are', () => {
    const plan = deletionPlan(nodes, new Set(['g']));
    expect([...plan.gone]).toEqual(['g']);
    expect([...plan.released].sort()).toEqual(['a', 'b']);
    const after = applyDeletion(nodes, plan.gone);
    expect(after.map(n => n.id)).toEqual(['a', 'b', 'c']);
    expect(after.every(n => !n.parentId)).toBe(true);
    expect(byId(after, 'a').position).toEqual([30, 60]);
  });

  it('takes the nodes along when one of them is selected with the frame, except a pinned one', () => {
    const plan = deletionPlan(nodes, new Set(['g', 'a']));
    expect([...plan.gone].sort()).toEqual(['a', 'g']);
    expect([...plan.released]).toEqual(['b']);
    expect(plan.keptPinned).toEqual([]);
    expect(applyDeletion(nodes, plan.gone).map(n => [n.id, n.parentId ?? null])).toEqual([['b', null], ['c', null]]);
  });

  it('keeps a selected pinned node and reports it', () => {
    const plan = deletionPlan(nodes, new Set(['b', 'c']));
    expect([...plan.gone]).toEqual(['c']);
    expect(plan.keptPinned).toEqual(['b']);
  });
});

describe('dropping nodes in and out of a frame', () => {
  const start = [frame('g', 0, 0, 400, 200), node('a', 30, 56, { parentId: 'g' }), node('b', 160, 56, { parentId: 'g' })];

  it('lets a node dropped with less than half of it on the frame leave the frame', () => {
    const moved = start.map(n => (n.id === 'a' ? { ...n, position: [310, 56] as [number, number] } : n));
    const after = settleFrames(moved, new Set(['a']), sizeOf);
    // 90 of its 200 px width are still on the frame: less than half.
    expect(byId(after, 'a').parentId).toBeUndefined();
    expect(byId(after, 'g').ui).toEqual(start[0].ui);
  });

  it('keeps a node dropped at least half on the frame in it, and grows the frame around its nodes', () => {
    // 180 of its 200 px width are on the frame.
    const moved = start.map(n => (n.id === 'a' ? { ...n, position: [220, 100] as [number, number] } : n));
    const after = settleFrames(moved, new Set(['a']), sizeOf);
    expect(byId(after, 'a').parentId).toBe('g');
    const g = byId(after, 'g');
    // The node's right edge 420 plus the 30 px padding; its bottom 180 plus 30.
    expect(g.position).toEqual([0, 0]);
    expect(g.ui).toMatchObject({ width: 450, height: 210 });
  });

  it('grows a frame up and left with room for its label, and never shrinks it', () => {
    const moved = start.map(n => (n.id === 'b' ? { ...n, position: [-20, -10] as [number, number] } : n));
    const g = byId(settleFrames(moved, new Set(['b']), sizeOf), 'g');
    expect(g.position).toEqual([-50, -66]);
    expect(g.ui).toMatchObject({ width: 450, height: 266 });
  });

  it('changes nothing for nodes outside any frame', () => {
    const loose = [node('x', 0, 0)];
    expect(settleFrames(loose, new Set(['x']), sizeOf)).toEqual(loose);
  });
});

describe('mute and bypass flags', () => {
  it('reads a flag a template set in meta as on, and switching it off clears both places', () => {
    const fromTemplate = { ...node('a', 0, 0), meta: { muted: true, note: 'kept' } } as WorkflowNode;
    expect(isFlagOn(fromTemplate, 'muted')).toBe(true);
    const off = withFlag(fromTemplate, 'muted', false);
    expect(isFlagOn(off, 'muted')).toBe(false);
    expect(off.ui?.muted).toBe(false);
    expect((off as { meta?: unknown }).meta).toEqual({ note: 'kept' });
  });

  it('turns bypass off when mute goes on and the other way round, as a node either passes data on or stops it', () => {
    const bypassed = { ...node('a', 0, 0, { ui: { bypassed: true } }), meta: { bypassed: true } } as WorkflowNode;
    const muted = withFlag(bypassed, 'muted', true);
    expect([isFlagOn(muted, 'muted'), isFlagOn(muted, 'bypassed')]).toEqual([true, false]);
    const back = withFlag(muted, 'bypassed', true);
    expect([isFlagOn(back, 'muted'), isFlagOn(back, 'bypassed')]).toEqual([false, true]);
  });

  it('leaves pin and output to ui alone', () => {
    const pinned = withFlag(node('a', 0, 0), 'pinned', true);
    expect(pinned.ui).toEqual({ pinned: true });
    expect(isFlagOn({ ...node('b', 0, 0), meta: { pinned: true } } as WorkflowNode, 'pinned')).toBe(false);
  });
});
