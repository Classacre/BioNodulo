import { readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import type { Workflow } from '../../types';
import { everyLevel, everyStep } from '../../test/helpers/randomWorkflow';
import { remapTemplateWorkflow } from './templateIds';

function template(): Workflow {
  return {
    id: 'template', name: 'Template', app: 'bionodulo', version: '2.0', parameters: [],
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

const TEMPLATES = resolve(__dirname, '../../../../templates');
const shipped = readdirSync(TEMPLATES).filter(file => file.endsWith('.json'));
const read = (file: string) => JSON.parse(readFileSync(join(TEMPLATES, file), 'utf8')) as Workflow;

describe('a shipped template opened into a tab', () => {
  it.each(shipped)('%s: every id is there once, and each Retry step lists the steps it feeds', file => {
    const opened = remapTemplateWorkflow(read(file));
    const steps = everyStep(opened.nodes);
    expect(new Set(steps.map(({ node }) => node.id.toLowerCase())).size).toBe(steps.length);
    for (const { nodes, edges } of everyLevel(opened)) {
      for (const node of nodes) {
        if (node.type !== 'retry') continue;
        const fed = edges.filter(edge => edge.from.node === node.id && edge.from.output === 'passthrough').map(edge => edge.to.node);
        expect(fed.length).toBeGreaterThan(0);
        expect(String(node.params.only_retry_specific_nodes).split(',').map(id => id.trim())).toEqual(fed);
      }
    }
  });

  // The paired statistics pick the rows of a design loop by its folder in the run.
  it('robust_designer.json: each Filter Rows of the campaign names the folder of the loop it named in the template', () => {
    const template = read('robust_designer.json');
    const opened = remapTemplateWorkflow(template);
    const loops = (flow: Workflow) => everyStep(flow.nodes)
      .filter(({ node }) => node.type === 'filter_rows' && node.params.column === 'subgraph')
      .map(({ node }) => {
        const folder = String(node.params.value);
        const found = everyStep(flow.nodes).filter(step => folder === `${[...step.path, step.node.id].join('/')}/`);
        return found.map(step => [step.node.type, step.node.ui?.title, step.node.position]);
      });
    expect(loops(opened)).toEqual(loops(template));
    expect(loops(opened)).toHaveLength(9);
    expect(loops(opened).every(found => found.length === 1)).toBe(true);
  });
});
