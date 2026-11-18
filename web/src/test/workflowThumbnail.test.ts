import { describe, expect, it } from 'vitest';
import type { NodeMetadata, Workflow, WorkflowNode } from '../types';
import { nodeColor } from '../utils/nodeColor';
import { findNodeCategory } from '../utils/nodeCategories';
import { renderWorkflowThumbnail } from '../utils/workflowThumbnail';

function svgOf(nodes: WorkflowNode[]): string {
  const workflow = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Thumb', nodes, edges: [] } as unknown as Workflow;
  const url = renderWorkflowThumbnail(workflow);
  return decodeURIComponent(url.slice(url.indexOf(',') + 1));
}

// A thumbnail stands for the canvas, so a node keeps the colour it has there.
describe('workflow thumbnail colours', () => {
  it('draws a node in its canvas colour when only the type is known', () => {
    const svg = svgOf([{ id: 'qc', type: 'fastqc', position: [0, 0], params: {} }]);

    expect(nodeColor({ id: 'fastqc' })).toBe('#ec4899');
    expect(svg).toContain('stroke="#ec4899"');
  });

  it('uses the category of the node metadata saved with the workflow', () => {
    const nodeInfo = { id: 'my_mapper', display_name: 'My mapper', category: 'Alignment' } as NodeMetadata;
    const svg = svgOf([{ id: 'map', type: 'my_mapper', position: [0, 0], params: {}, node_info: nodeInfo }]);

    expect(svg).toContain(`stroke="${findNodeCategory('Alignment')!.color}"`);
  });

  it('keeps a colour the user picked', () => {
    const svg = svgOf([{ id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { color: '#123456' } }]);

    expect(svg).toContain('stroke="#123456"');
    expect(svg).not.toContain('#ec4899');
  });
});
