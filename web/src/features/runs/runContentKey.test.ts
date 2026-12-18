import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../../types';
import { runContentKey } from './foreignContent';

const step = (id: string, params: Record<string, unknown> = {}, x = 0): WorkflowNode => ({ id, type: 'fastqc', position: [x, 0], params });
const note = (id: string, text: string): WorkflowNode => ({ id, type: 'note', position: [0, 0], params: { text } });
const link = (from: string, to: string): WorkflowEdge => ({ id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } });
const content = (nodes: WorkflowNode[], edges: WorkflowEdge[] = [], id = 'wf'): Pick<Workflow, 'id' | 'nodes' | 'edges'> => ({ id, nodes, edges });

afterEach(() => vi.restoreAllMocks());

describe('the content key of a run', () => {
  it('is the same for the same steps, values and links, whatever objects hold them', () => {
    const a = content([step('x', { threads: 2 }), step('y')], [link('x', 'y')]);
    const b = content([step('x', { threads: 2 }), step('y')], [link('x', 'y')]);
    expect(runContentKey(a)).toBe(runContentKey(b));
    // A room hands values back with their keys in another order.
    expect(runContentKey(content([step('x', { b: 1, a: 2 })]))).toBe(runContentKey(content([step('x', { a: 2, b: 1 })])));
  });

  it('does not change for a move, a note\'s text or a link list with the same links', () => {
    const start = content([step('x'), note('n', 'first')], [link('x', 'x')]);
    const key = runContentKey(start);
    expect(runContentKey(content([step('x', {}, 400), note('n', 'second')], [link('x', 'x')]))).toBe(key);
  });

  it('changes for a value, a step, a link, a flag or another workflow', () => {
    const key = runContentKey(content([step('x'), step('y')], [link('x', 'y')]));
    expect(runContentKey(content([step('x', { threads: 4 }), step('y')], [link('x', 'y')]))).not.toBe(key);
    expect(runContentKey(content([step('x')], [link('x', 'y')]))).not.toBe(key);
    expect(runContentKey(content([step('x'), step('y')]))).not.toBe(key);
    expect(runContentKey(content([step('x'), { ...step('y'), ui: { muted: true } }], [link('x', 'y')]))).not.toBe(key);
    expect(runContentKey(content([step('x'), step('y')], [link('x', 'y')], 'other'))).not.toBe(key);
    // A muted note stops what reads through it: its flag counts, its text does not.
    expect(runContentKey(content([step('x'), step('y'), { ...note('n', 'a'), ui: { muted: true } }], [link('x', 'y')]))).not.toBe(key);
  });

  it('writes again only the nodes an edit replaced, and the links only when their list is another one', () => {
    const nodes = Array.from({ length: 50 }, (_, index) => step(`n${index}`, { index }));
    const edges = [link('n0', 'n1')];
    runContentKey(content(nodes, edges));

    const written = vi.spyOn(JSON, 'stringify');
    const edited = nodes.map(node => (node.id === 'n7' ? { ...node, params: { index: 70 } } : node));
    runContentKey(content(edited, edges));
    // The edited node and the workflow id; the 49 others and the links come from before.
    expect(written).toHaveBeenCalledTimes(2);
  });
});
