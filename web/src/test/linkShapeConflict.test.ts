// A link that names its two ends twice is read the same way by the editor and
// by the engine. The table is the same in tests/test_link_shape_conflict.py;
// write a case in both files or neither, so that the two readings cannot drift
// apart. Only a file made by a script holds both forms.
import { describe, expect, it } from 'vitest';
import type { Workflow } from '../types';
import { withReadableLinks } from '../utils/workflowEdges';

const nodes = [
  { id: 'a', type: 'fastqc', position: [0, 0] as [number, number], params: {} },
  { id: 'b', type: 'fastp', position: [1, 0] as [number, number], params: {} },
  { id: 'x', type: 'fastqc', position: [2, 0] as [number, number], params: {} },
  { id: 'y', type: 'fastp', position: [3, 0] as [number, number], params: {} },
];

type Ends = { source: string; sourcePort: string; target: string; targetPort: string };

/** Each case: the link as a file holds it, and the two ends both sides must name. */
const BOTH_FORMS: [name: string, edge: Record<string, unknown>, ends: Ends][] = [
  ['complete and flat names of other steps',
    { from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' }, source: 'x', target: 'y' },
    { source: 'a', sourcePort: 'out', target: 'b', targetPort: 'in' }],
  ['complete and a flat source only',
    { from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' }, source: 'x' },
    { source: 'a', sourcePort: 'out', target: 'b', targetPort: 'in' }],
  ['complete and flat ports only',
    { from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' }, source_output: 'other_out', target_input: 'other_in' },
    { source: 'a', sourcePort: 'out', target: 'b', targetPort: 'in' }],
  ['complete at one end only',
    { from: { node: 'a', output: 'out' }, to: { node: 'b' }, source: 'x', target_input: 'in' },
    { source: 'x', sourcePort: 'out', target: 'b', targetPort: 'in' }],
  ['complete at one end only, the other end flat',
    { from: { node: 'a' }, to: { node: 'b', input: 'in' }, source: 'x', source_output: 'xo' },
    { source: 'x', sourcePort: 'xo', target: 'b', targetPort: 'in' }],
];

/** The six shapes a workflow writes when it names its ends once; they must read exactly as before. */
const ONE_FORM: [name: string, edge: Record<string, unknown>][] = [
  ['editor', { from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } }],
  ['source/target', { source: 'a', source_output: 'out', target: 'b', target_input: 'in' }],
  ['from_node/to_node', { from_node: 'a', from_output: 'out', to_node: 'b', to_input: 'in' }],
  ['source_node/target_node', { source_node: 'a', output: 'out', target_node: 'b', input: 'in' }],
  ['camelCase', { fromNode: 'a', fromOutput: 'out', toNode: 'b', toInput: 'in' }],
  ['source_port/target_port', { source: 'a', source_port: 'out', target: 'b', target_port: 'in' }],
];

const read = (edge: Record<string, unknown>) =>
  withReadableLinks({ name: 'w', nodes, edges: [{ id: 'e1', ...edge }] } as unknown as Workflow);

describe('a link that names its two ends twice', () => {
  it.each(BOTH_FORMS)('%s', (_name, edge, ends) => {
    const { workflow, dropped } = read(edge);

    expect(dropped).toBe(0);
    expect(workflow.edges[0].from).toEqual({ node: ends.source, output: ends.sourcePort });
    expect(workflow.edges[0].to).toEqual({ node: ends.target, input: ends.targetPort });
  });

  it('names its ends once after the editor has read it', () => {
    const [, edge] = BOTH_FORMS[0];
    const { workflow } = read({ ...edge, order: 2 });

    expect(workflow.edges[0]).toEqual({
      id: 'e1', order: 2, from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' },
    });
  });

  it('is left as it is when it carries the editor s form alone', () => {
    const edge = { id: 'e1', order: 1, from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } };
    const workflow = { name: 'w', nodes, edges: [edge] } as unknown as Workflow;

    expect(withReadableLinks(workflow).workflow).toBe(workflow);
  });
});

describe('a link that names its ends once', () => {
  it.each(ONE_FORM)('%s reads exactly as before', (_name, edge) => {
    const { workflow, dropped } = read(edge);

    expect(dropped).toBe(0);
    expect(workflow.edges[0].from).toEqual({ node: 'a', output: 'out' });
    expect(workflow.edges[0].to).toEqual({ node: 'b', input: 'in' });
  });
});
