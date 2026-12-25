import { describe, expect, it } from 'vitest';
import type { Workflow } from '../types';
import { usableEdges, withEdgeIds, withReadableLinks } from '../utils/workflowEdges';

/**
 * A malformed edge must cost that edge, not the editor.
 *
 * Edges are `{ from: {node, output}, to: {node, input} }`. A workflow carrying
 * anything else -- `{source, target}` from an importer, or an edge whose node
 * was deleted -- reached the canvas and threw on `edge.from.node`, unmounting
 * the editor and leaving a blank page. That is how a workflow generated from a
 * paper white-screened the app, and adding a tab re-rendered straight back
 * into it.
 */

const nodes = [
  { id: 'a', type: 'fastqc', position: [0, 0] as [number, number], params: {} },
  { id: 'b', type: 'fastp', position: [1, 0] as [number, number], params: {} },
];

describe('workflow edge sanitising', () => {
  it('keeps a well-formed edge', () => {
    const edges = [{ id: 'e1', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'reads' } }];

    expect(usableEdges({ nodes, edges } as Partial<Workflow>)).toHaveLength(1);
  });

  it('drops a {source, target} edge instead of throwing', () => {
    // The shape an importer or an AI-generated workflow produces.
    const edges = [{ id: 'e1', source: 'a', target: 'b' }] as unknown as Workflow['edges'];

    expect(usableEdges({ nodes, edges } as Partial<Workflow>)).toEqual([]);
  });

  it('drops an edge whose node no longer exists', () => {
    const edges = [
      { id: 'e1', from: { node: 'a', output: 'reads' }, to: { node: 'ghost', input: 'reads' } },
    ];

    expect(usableEdges({ nodes, edges } as Partial<Workflow>)).toEqual([]);
  });

  it('keeps the good edges alongside the bad', () => {
    // Partial data must degrade, not take the whole graph with it.
    const edges = [
      { id: 'good', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'reads' } },
      { id: 'bad', source: 'a', target: 'b' },
      { id: 'ghost', from: { node: 'a', output: 'reads' }, to: { node: 'nope', input: 'x' } },
    ] as unknown as Workflow['edges'];

    const kept = usableEdges({ nodes, edges } as Partial<Workflow>);

    expect(kept.map(e => e.id)).toEqual(['good']);
  });

  it('survives edges that are not objects at all', () => {
    const edges = [null, undefined, 'nonsense', 42] as unknown as Workflow['edges'];

    expect(() => usableEdges({ nodes, edges } as Partial<Workflow>)).not.toThrow();
    expect(usableEdges({ nodes, edges } as Partial<Workflow>)).toEqual([]);
  });

  it('treats a missing edges array as empty', () => {
    expect(usableEdges({ nodes } as Partial<Workflow>)).toEqual([]);
  });
});

/** The engine reads a link in several spellings (edge_ref in workflow/graph.py); a workflow being opened keeps them all. */
describe('the forms of a link the engine reads', () => {
  const read = (edge: unknown) => withReadableLinks({ name: 'w', nodes, edges: [edge] } as unknown as Workflow);

  it.each<[string, Record<string, unknown>]>([
    ['source and target', { source: 'a', source_output: 'reads', target: 'b', target_input: 'in' }],
    ['from_node and to_node', { from_node: 'a', from_output: 'reads', to_node: 'b', to_input: 'in' }],
    ['source_node and target_node', { source_node: 'a', output: 'reads', target_node: 'b', input: 'in' }],
    ['camel case', { fromNode: 'a', fromOutput: 'reads', toNode: 'b', toInput: 'in' }],
    ['ports named as ports', { source: 'a', source_port: 'reads', target: 'b', target_port: 'in' }],
    ['plain ids under from and to', { from: 'a', output: 'reads', to: 'b', input: 'in' }],
    ['a flat start and a nested end', { source: 'a', source_output: 'reads', to: { node: 'b', input: 'in' } }],
    ['a nested start and a flat end', { from: { node: 'a', output: 'reads' }, target: 'b', target_input: 'in' }],
    ['nested nodes and flat ports', { from: { node: 'a' }, output: 'reads', to: { node: 'b' }, input: 'in' }],
    ['a flat start beside another nested one, which the engine reads second', {
      source: 'a', source_output: 'reads', from: { node: 'b', output: 'other' }, target: 'b', target_input: 'in',
    }],
    ['empty names beside the ones that count', { source: '', from_node: 'a', from_output: null, output: 'reads', target: 'b', to_input: 'in' }],
  ])('%s', (_form, edge) => {
    const link = { from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'in' } };
    const { workflow, dropped } = read({ id: 'e1', ...edge });

    expect(dropped).toBe(0);
    expect(workflow.edges).toEqual([{ id: 'e1', ...link }]);
    expect(read(edge).workflow.edges).toEqual([link]);
    expect(read({ id: 7, ...edge }).workflow.edges).toEqual([link]);
  });

  it('a number is a name too, zero included', () => {
    const inside = { nodes: [{ id: 0, type: 'debug' }, { id: 1, type: 'debug' }], edges: [{ source: 0, output: 0, target: 1, input: 'in' }] };
    const { workflow, dropped } = withReadableLinks({
      name: 'w', nodes: [{ id: 's', type: 'subgraph', params: { workflow: inside } }], edges: [],
    } as unknown as Workflow);

    expect(dropped).toBe(0);
    expect((workflow.nodes[0].params.workflow as Workflow).edges).toEqual([{ from: { node: '0', output: '0' }, to: { node: '1', input: 'in' } }]);
  });

  it.each<[string, unknown]>([
    ['without its output', { source: 'a', target: 'b', target_input: 'in' }],
    ['without its input', { source: 'a', source_output: 'reads', target: 'b' }],
    ['without an end', { source: 'a', source_output: 'reads', target_input: 'in' }],
    ['to a node that is not there', { source: 'a', source_output: 'reads', target: 'gone', target_input: 'in' }],
    ['with node and port in one name, which the engine takes for an id', { source: 'a.reads', target: 'b.in' }],
    ['that is no object', 'a-b'],
  ])('leaves out and counts one %s', (_what, edge) => {
    const { workflow, dropped } = read(edge);
    expect(dropped).toBe(1);
    expect(workflow.edges).toEqual([]);
  });

  it('leaves a link in the form of the editor alone', () => {
    const workflow = { name: 'w', nodes, edges: [
      { id: 'e1', order: 1, from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'in' } },
    ] } as unknown as Workflow;
    expect(withReadableLinks(workflow).workflow).toBe(workflow);
  });

  // The other ends such a link names are dropped, so that what the editor
  // saves names its ends once: src/test/linkShapeConflict.test.ts holds the
  // reading itself against the engine's.
  it('keeps the form of the editor and drops the other ends a link names beside it', () => {
    const workflow = { name: 'w', nodes, edges: [
      { id: 'e1', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'in' }, source: 'b', target: 'a' },
    ] } as unknown as Workflow;
    expect(withReadableLinks(workflow).workflow.edges).toEqual([
      { id: 'e1', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'in' } },
    ]);
  });
});

/**
 * An edge without an id rendered fine locally, but `workflowToDoc` keys the
 * Yjs collab doc by edge id and silently skipped id-less edges -- so a
 * template loaded inside a collab session lost its preview links and the run
 * failed validation with "missing required input 'file'". The normaliser
 * assigns an id at the state boundary instead.
 */
describe('workflow edge id assignment', () => {
  it('assigns an id to an edge that lacks one', () => {
    const edges = [
      { from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'reads' } },
    ] as unknown as Workflow['edges'];

    const result = withEdgeIds(edges);

    expect(result[0].id).toBeTruthy();
    expect(result[0].from).toEqual({ node: 'a', output: 'reads' });
  });

  it('keeps existing ids and never collides with them', () => {
    const edges = [
      { id: 'e_auto_1', from: { node: 'a', output: 'x' }, to: { node: 'b', input: 'x' } },
      { from: { node: 'a', output: 'y' }, to: { node: 'b', input: 'y' } },
      { from: { node: 'a', output: 'z' }, to: { node: 'b', input: 'z' } },
    ] as unknown as Workflow['edges'];

    const result = withEdgeIds(edges);

    expect(result[0].id).toBe('e_auto_1');
    expect(new Set(result.map(e => e.id)).size).toBe(3);
  });
});
