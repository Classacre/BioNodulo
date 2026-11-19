import { describe, expect, it } from 'vitest';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import type { Workflow } from '../types';
import { usableEdges, withEdgeIds } from '../utils/workflowEdges';

// Every tab update runs through normalizeWorkflow. When nothing needs fixing
// the arrays must come back as they went in, otherwise each edit hands every
// memo keyed on nodes or edges a new array and they all recompute.
function workflow(overrides: Partial<Workflow> = {}): Workflow {
  return {
    id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'Clean', description: '',
    nodes: [
      { id: 'a', type: 'fastqc', position: [0, 0], params: {} },
      { id: 'b', type: 'fastp', position: [300, 0], params: {} },
    ],
    edges: [{ id: 'e1', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'reads' } }],
    groups: [], outputs: {}, parameters: [],
    ...overrides,
  };
}

describe('normalizeWorkflow identity', () => {
  it('returns a clean workflow and its arrays unchanged', () => {
    const wf = workflow();
    const normalized = normalizeWorkflow(wf);

    expect(normalized).toBe(wf);
    expect(normalized.nodes).toBe(wf.nodes);
    expect(normalized.edges).toBe(wf.edges);
  });

  it('keeps the nodes array when only an edge had to be dropped', () => {
    const wf = workflow({
      edges: [
        { id: 'e1', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'reads' } },
        { id: 'ghost', from: { node: 'a', output: 'reads' }, to: { node: 'gone', input: 'reads' } },
      ],
    });
    const normalized = normalizeWorkflow(wf);

    expect(normalized).not.toBe(wf);
    expect(normalized.nodes).toBe(wf.nodes);
    expect(normalized.edges.map(edge => edge.id)).toEqual(['e1']);
  });

  it('still repairs what needs repairing', () => {
    const wf = workflow({
      id: undefined,
      parameters: undefined,
      nodes: [{ id: 'a', type: 'fastqc', position: [0, 0], params: {} }, null] as unknown as Workflow['nodes'],
      edges: [{ from: { node: 'a', output: 'x' }, to: { node: 'a', input: 'y' } }] as unknown as Workflow['edges'],
    });
    const normalized = normalizeWorkflow(wf);

    expect(normalized.id).toBeTruthy();
    expect(normalized.parameters).toEqual([]);
    expect(normalized.nodes.map(node => node.id)).toEqual(['a']);
    expect(normalized.edges[0].id).toBeTruthy();
  });
});

describe('edge helpers identity', () => {
  it('return the input array when nothing was dropped or renamed', () => {
    const wf = workflow();

    expect(usableEdges(wf)).toBe(wf.edges);
    expect(withEdgeIds(wf.edges)).toBe(wf.edges);
  });
});
