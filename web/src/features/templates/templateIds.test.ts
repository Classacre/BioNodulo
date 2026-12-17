import { describe, expect, it } from 'vitest';
import type { Workflow } from '../../types';
import { remapTemplateWorkflow } from './templateIds';

function template(): Workflow {
  return {
    id: 'template', name: 'Template', app: 'bionodulo', version: '2.0', groups: [], parameters: [],
    nodes: [
      { id: 'reads', type: 'input_fastq', position: [40, 60], params: {}, parentId: 'phase' },
      { id: 'phase', type: 'group', position: [0, 0], params: {}, ui: { title: 'Phase', width: 600, height: 400 } },
      { id: 'qc', type: 'fastqc', position: [300, 60], params: {}, parentId: 'phase' },
      { id: 'note', type: 'note', position: [0, 500], params: { text: 'About' } },
    ],
    edges: [{ id: 'e1', from: { node: 'reads', output: 'reads' }, to: { node: 'qc', input: 'reads' } }],
    outputs: { report: 'qc' },
  };
}

describe('a template opened into a tab', () => {
  it('gets fresh node ids of the form every added node gets, and leaves the template as it was', () => {
    const source = template();
    const opened = remapTemplateWorkflow(source);
    for (const [index, node] of opened.nodes.entries()) {
      expect(node.id).toMatch(new RegExp(`^${source.nodes[index].type}_[0-9a-z]{8}$`));
    }
    expect(new Set(opened.nodes.map(node => node.id)).size).toBe(4);
    expect(source).toEqual(template());
    expect(remapTemplateWorkflow(template()).nodes[0].id).not.toBe(opened.nodes[0].id);
  });

  it('keeps its frame with its children, its links and its named outputs, also with the frame listed after its members', () => {
    const opened = remapTemplateWorkflow(template());
    const [reads, phase, qc, note] = opened.nodes;
    expect([reads.parentId, qc.parentId, note.parentId]).toEqual([phase.id, phase.id, undefined]);
    expect(opened.edges).toEqual([{ id: 'e1', from: { node: reads.id, output: 'reads' }, to: { node: qc.id, input: 'reads' } }]);
    expect(opened.outputs).toEqual({ report: qc.id });
  });
});
