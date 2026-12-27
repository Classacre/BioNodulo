import { describe, expect, it } from 'vitest';
import { TakenByOthers } from '../features/workflow/takenByOthers';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';

const step = (id: string, params: Record<string, unknown> = {}, type = 'fastqc'): WorkflowNode => ({ id, type, position: [0, 0], params });
const link = (from: string, to: string): WorkflowEdge => ({ id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } });
const workflow = (nodes: WorkflowNode[], edges: WorkflowEdge[] = []) => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', nodes, edges, outputs: {} }) as Workflow & { id: string };
const group = (...inside: WorkflowNode[]) => step('g', { workflow: { nodes: inside, edges: [] } }, 'subgraph');

describe('what others in a session take out of a workflow', () => {
  it.each([
    ['a step', workflow([step('a'), step('b')]), workflow([step('a')]), true],
    ['a link', workflow([step('a'), step('b')], [link('a', 'b')]), workflow([step('a'), step('b')]), true],
    ['a step inside a group', workflow([group(step('a'), step('b'))]), workflow([group(step('a'))]), true],
    ['nothing, when a value changed', workflow([step('a', { v: 1 })]), workflow([step('a', { v: 2 })]), false],
    ['nothing, when a step came', workflow([step('a')]), workflow([step('a'), step('b')]), false],
  ])('is %s', (_what, before, after, lost) => {
    const taken = new TakenByOthers();
    taken.note('wf', before, after);
    expect(taken.lostBy(after).lost).toBe(lost);
    // Said once.
    expect(taken.lostBy(after).lost).toBe(false);
  });

  it('is not lost by a save made before it arrived, or after it was put back, but by the one that lacks it', () => {
    const taken = new TakenByOthers();
    const [whole, less] = [workflow([step('a'), step('b')]), workflow([step('a')])];
    taken.note('wf', whole, less);
    expect(taken.lostBy(whole).lost).toBe(false);
    const save = taken.lostBy(less);
    expect(save.lost).toBe(true);
    save.giveBack();
    expect(taken.lostBy(less).lost).toBe(true);
  });

  it('is forgotten with the tab', () => {
    const taken = new TakenByOthers();
    taken.note('wf', workflow([step('a')]), workflow([]));
    taken.retain(new Set(['another']));
    expect(taken.lostBy(workflow([])).lost).toBe(false);
  });
});
