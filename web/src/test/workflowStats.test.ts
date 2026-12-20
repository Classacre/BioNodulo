import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useWorkflowSummary } from '../components/layout/status-island/WorkflowStats';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import type { Workflow, WorkflowNode } from '../types';

function node(id: string, type: string): WorkflowNode {
  return { id, type, position: [0, 0], params: {} };
}

describe('workflow summary', () => {
  it('counts frames as groups, not as nodes', () => {
    const workflow = {
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'Stats',
      nodes: [node('frame', 'group'), node('a', 'fastqc'), node('b', 'multiqc'), node('n', 'note'), node('r', 'reroute')],
      edges: [],
    } as unknown as Workflow;
    const { result } = renderHook(() => useWorkflowSummary(workflow));
    expect(result.current.nodes).toBe(2);
    expect(result.current.groups).toBe(1);
    expect(result.current.categories.reduce((sum, bucket) => sum + bucket.count, 0)).toBe(2);
  });

  it('counts the groups of a workflow of an older build once, as the frames it opens with', () => {
    const workflow = normalizeWorkflow({
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'Stats', nodes: [node('a', 'fastqc')], edges: [],
      groups: [{ id: 'g', name: 'Old', position: [0, 0], width: 100, height: 100, color: '#fff', collapsed: false }],
    } as unknown as Workflow);
    const { result } = renderHook(() => useWorkflowSummary(workflow));
    expect(result.current).toMatchObject({ nodes: 1, groups: 1 });
  });
});
