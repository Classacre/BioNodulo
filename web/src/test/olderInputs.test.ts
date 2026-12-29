import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { underTodaysNames, type TwoValues } from '../features/workflow/olderInputs';
import type { NodeMetadata, ObjectInfo, OlderInput, WorkflowEdge, WorkflowNode } from '../types';

const fixture = JSON.parse(readFileSync(resolve(__dirname, '../../../tests/fixtures/older_inputs.json'), 'utf8')) as {
  step: { inputs: Record<string, { default?: unknown; multiple?: boolean }>; older: Record<string, OlderInput> };
  cases: Array<{ name: string; given: Record<string, unknown>; gets: Record<string, unknown>; two: Array<[string, unknown, unknown]> }>;
};

const typeOf = (id: string, inputs: Record<string, object>, older?: Record<string, OlderInput>): NodeMetadata => ({
  id, display_name: id, category: 'x',
  input_types: { optional: Object.fromEntries(Object.entries(inputs).map(([name, spec]) => [name, { type: 'STRING', ...spec }])) },
  ...(older ? { older_inputs: older } : {}),
});
const catalogue: ObjectInfo = {
  step: typeOf('step', fixture.step.inputs, fixture.step.older),
  samtools_view: typeOf('samtools_view', { alignment: {} }, { sam: { now: 'alignment' } }),
  other: typeOf('other', { sam: {} }),
};

const node = (id: string, type = 'step', params: Record<string, unknown> = {}): WorkflowNode => ({ id, type, position: [0, 0], params });
const edge = (id: string, target: string, input: string): WorkflowEdge => ({
  id, from: { node: 'source', output: 'bam' }, to: { node: target, input },
});
function settle<T extends { nodes: WorkflowNode[]; edges: WorkflowEdge[] }>(graph: T) {
  const before = JSON.stringify(graph);
  const told: TwoValues[] = [];
  const settled = underTodaysNames(graph, catalogue, two => told.push(two));
  expect(JSON.stringify(graph)).toBe(before);
  // Once: what is settled holds one value, and nothing is said about it again.
  const again: TwoValues[] = [];
  expect(underTodaysNames(settled, catalogue, two => again.push(two))).toBe(settled);
  expect(again).toEqual([]);
  return { settled, told };
}
const inputsOf = (edges: WorkflowEdge[]) => edges.map(link => [link.id, link.to.input]);

describe('a value under an older name of an input', () => {
  it.each(fixture.cases)('$name', ({ given, gets, two }) => {
    const { settled, told } = settle({ nodes: [node('s', 'step', given)], edges: [] });
    const { params } = settled.nodes[0];
    const today = Object.fromEntries(Object.entries(params)
      .filter(([name, value]) => name in fixture.step.inputs && value !== null && String(value).trim() !== ''));
    expect(today).toEqual(gets);
    expect(told.map(({ input, counts, other }) => [input, counts, other])).toEqual(two);
  });

  it('leaves a workflow alone that holds nothing there', () => {
    const graph = {
      nodes: [node('a', 'step', { strand: '2', strandness: '0', expr: '' }), node('b', 'other', { sam: 'x' }), node('c', 'unknown', { strandness: '2' })],
      edges: [edge('1', 'b', 'sam')],
    };
    expect(settle(graph).settled).toBe(graph);
  });

  it('keeps the parameter on the node when the older one was kept there', () => {
    const kept = { ...node('s', 'step', { strandness: '2' }), ui: { shownParams: ['mode', 'strandness'] } };
    expect(settle({ nodes: [kept], edges: [] }).settled.nodes[0].ui?.shownParams).toEqual(['mode', 'strand']);
  });

  it('leaves the default a person chooses afterwards', () => {
    const { settled } = settle({ nodes: [node('s', 'step', { strand: '0', strandness: '2' })], edges: [] });
    const chosen = { ...settled, nodes: [{ ...settled.nodes[0], params: { ...settled.nodes[0].params, strand: '0' } }] };
    expect(settle(chosen).settled).toBe(chosen);
  });
});

describe('a link into an older name of an input', () => {
  it('goes into the input, and no other link changes', () => {
    const graph = {
      nodes: [node('source', 'samtools_view'), node('view', 'samtools_view'), node('other', 'other')],
      edges: [edge('old', 'view', 'sam'), edge('other', 'other', 'sam'), edge('unknown', 'view', 'bam'), edge('missing', 'absent', 'sam')],
    };
    const { settled, told } = settle(graph);
    expect(inputsOf(settled.edges)).toEqual([['old', 'alignment'], ['other', 'sam'], ['unknown', 'bam'], ['missing', 'sam']]);
    expect(settled.edges[0].from).toBe(graph.edges[0].from);
    expect(settled.edges[1]).toBe(graph.edges[1]);
    expect(told).toEqual([]);
  });

  it('is left out where the input has a link or a value of its own, as the run left it out', () => {
    const linked = settle({ nodes: [node('s', 'step', {})], edges: [edge('old', 's', 'expr'), edge('now', 's', 'filter')] });
    expect(inputsOf(linked.settled.edges)).toEqual([['now', 'filter']]);
    expect(linked.told).toMatchObject([{ input: 'filter', counts: undefined, other: undefined }]);
    const typed = settle({ nodes: [node('s', 'step', { filter: 'QUAL>30' })], edges: [edge('old', 's', 'expr')] });
    expect(typed.settled.edges).toEqual([]);
    expect(typed.told).toMatchObject([{ input: 'filter', counts: 'QUAL>30', other: undefined }]);
  });

  it('takes the place of the default', () => {
    const { settled, told } = settle({ nodes: [node('s', 'step', { strand: '0' })], edges: [edge('old', 's', 'strandness')] });
    expect(inputsOf(settled.edges)).toEqual([['old', 'strand']]);
    expect(told).toEqual([]);
  });

  it('beats a value typed under the older name, and a link into the input beats both', () => {
    const { settled, told } = settle({ nodes: [node('s', 'step', { expr: 'a' })], edges: [edge('now', 's', 'filter')] });
    expect(settled.nodes[0].params).toEqual({});
    expect(told).toMatchObject([{ input: 'filter', counts: undefined, other: 'a' }]);
  });

  it('keeps every link into an input that takes several', () => {
    const { settled } = settle({ nodes: [node('s')], edges: [edge('1', 's', 'read'), edge('2', 's', 'read')] });
    expect(inputsOf(settled.edges)).toEqual([['1', 'reads'], ['2', 'reads']]);
  });

  it('is not guessed for an id two nodes have', () => {
    const graph = { nodes: [node('twice', 'samtools_view'), node('twice', 'other')], edges: [edge('1', 'twice', 'sam')] };
    expect(settle(graph).settled).toBe(graph);
  });
});

describe('inside a subgraph', () => {
  const holder = (inner: { nodes: WorkflowNode[]; edges: WorkflowEdge[] }, input_ports: unknown[], output_ports: unknown[] = []): WorkflowNode => (
    node('sub', 'subgraph', { workflow: inner, input_ports, output_ports })
  );

  it('settles values, links and the ports that lead to an older name, whatever they are called outside', () => {
    const child = holder(
      { nodes: [node('v', 'samtools_view'), node('w', 'samtools_view'), node('s', 'step', { strandness: '1' })], edges: [edge('e', 'w', 'sam')] },
      [{ name: 'public_sam', inner_node_id: 'v', inner_slot: 'sam', type: 'SAM' }],
      [{ name: 'public_result', innerNodeId: 'v', innerSlot: 'sam', type: 'BAM' }],
    );
    const { settled } = settle({ nodes: [node('outer', 'subgraph', { workflow: { nodes: [child], edges: [] } })], edges: [] });
    const nested = (settled.nodes[0].params.workflow as { nodes: WorkflowNode[] }).nodes[0];
    const inner = nested.params.workflow as { nodes: WorkflowNode[]; edges: WorkflowEdge[] };
    expect(inputsOf(inner.edges)).toEqual([['e', 'alignment']]);
    expect(inner.nodes[2].params).toEqual({ strand: '1' });
    expect(nested.params.input_ports).toEqual([{ name: 'public_sam', inner_node_id: 'v', inner_slot: 'alignment', type: 'SAM' }]);
    expect(nested.params.output_ports).toBe(child.params.output_ports);
  });

  it('leaves a port into an older name where the input has a value of its own', () => {
    const child = holder({ nodes: [node('s', 'step', { filter: 'QUAL>30' })], edges: [] }, [{ name: 'p', innerNodeId: 's', innerSlot: 'expr' }]);
    const graph = { nodes: [child], edges: [] };
    expect(settle(graph).settled).toBe(graph);
  });

  it('drops a typed older value of an input that a port fills', () => {
    const child = holder({ nodes: [node('s', 'step', { expr: 'a' })], edges: [] }, [{ name: 'p', innerNodeId: 's', innerSlot: 'filter' }]);
    const { settled, told } = settle({ nodes: [child], edges: [] });
    expect((settled.nodes[0].params.workflow as { nodes: WorkflowNode[] }).nodes[0].params).toEqual({});
    expect(told).toMatchObject([{ input: 'filter', counts: undefined, other: 'a' }]);
  });
});
