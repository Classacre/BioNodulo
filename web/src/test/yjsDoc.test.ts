import { describe, expect, it } from 'vitest';
import * as Y from 'yjs';
import { comparedEntry, createWorkflowDoc, docContentId, docToWorkflow, roomContentId, workflowToDoc } from '../collab/yjsDoc';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import type { Workflow, WorkflowNode } from '../types';

describe('collaboration workflow document serialization', () => {
  it('preserves workflow parameters across Yjs round trips', () => {
    const workflow: Workflow = {
      id: 'wf-params',
      version: '2.0',
      app: 'bionodulo',
      name: 'Parameterized collaboration',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
      parameters: [
        {
          name: 'sample_id',
          type: 'STRING',
          required: true,
          default: 'S1',
          description: 'Sample identifier',
        },
      ],
    };

    const doc = workflowToDoc(workflow, createWorkflowDoc(Y.Doc));
    const roundTripped = docToWorkflow(doc);

    expect(roundTripped.parameters).toEqual(workflow.parameters);
  });

  it('preserves id-less edges across Yjs round trips', () => {
    // Templates can carry edges with no id. The doc used to skip them (a Yjs
    // map key must be a non-empty string), so loading the official Biopython
    // template in a collab session lost its four preview links and the run
    // failed validation with "missing required input 'file'".
    const workflow: Workflow = {
      id: 'wf-idless-edges',
      version: '2.0',
      app: 'bionodulo',
      name: 'Template with id-less edges',
      description: '',
      nodes: [
        { id: 'blast_001', type: 'bp_blast', position: [0, 0], params: {} },
        { id: 'view_001', type: 'text_preview', position: [1, 0], params: {} },
      ],
      edges: [
        { from: { node: 'blast_001', output: 'blast_xml' }, to: { node: 'view_001', input: 'file' } } as Workflow['edges'][number],
      ],
      outputs: {},
      parameters: [],
    };

    const roundTripped = docToWorkflow(workflowToDoc(workflow, createWorkflowDoc(Y.Doc)));

    expect(roundTripped.edges).toHaveLength(1);
    expect(roundTripped.edges[0].id).toBe('blast_001:blast_xml->view_001:file');
    expect(roundTripped.edges[0].to).toEqual({ node: 'view_001', input: 'file' });
  });

  it('uses the active locale for collaborative workflow name fallbacks', async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    const emptyDoc = createWorkflowDoc(Y.Doc);
    expect(docToWorkflow(emptyDoc).name).toBe('Sin título');

    const unnamedWorkflow: Workflow = {
      id: 'wf-empty-name',
      version: '2.0',
      app: 'bionodulo',
      name: '',
      description: '',
      nodes: [],
      edges: [],
      outputs: {},
      parameters: [],
    };

    expect(docToWorkflow(workflowToDoc(unnamedWorkflow, createWorkflowDoc(Y.Doc))).name).toBe('Sin título');
  });
});

describe('nodes without a usable position', () => {
  const node = (id: string, more: Record<string, unknown> = {}) => ({ id, type: 'fastqc', params: {}, ...more }) as unknown as WorkflowNode;
  const holding = (...nodes: WorkflowNode[]) => node('s', { type: 'subgraph', position: [0, 0], params: { workflow: { nodes, edges: [] } } });
  const workflow = (nodes: WorkflowNode[], more: Partial<Workflow> = {}): Workflow => ({
    id: 'wf', version: '2.0', app: 'bionodulo', name: 'Received', description: '', nodes, edges: [], outputs: {}, parameters: [], ...more,
  });
  /** A room as another editor may have written it: its nodes as they are, unchecked. */
  function roomHolding(...nodes: WorkflowNode[]): Y.Doc {
    const doc = workflowToDoc(workflow([]), createWorkflowDoc(Y.Doc));
    for (const item of nodes) doc.getMap('nodes').set(item.id, item);
    return doc;
  }
  const innerOf = (of: WorkflowNode) => (of.params.workflow as Workflow).nodes;

  it.each([
    ['a short list', [5], [0, 0]], ['no number', [NaN, 0], [0, 0]], ['none', undefined, [0, 0]],
    ['x and y', { x: 5, y: 6 }, [5, 6]], ['number texts', ['5', '6'], [5, 6]],
  ])('are read from a room with finite numbers: %s', (_what, position, read) => {
    const doc = roomHolding(node('a', { position }), holding(node('b', { position })));
    const [a, s] = docToWorkflow(doc).nodes;
    expect(a.position).toEqual(read);
    expect(innerOf(s)[0].position).toEqual(read);
  });

  it('inside a subgraph are the same in the tab made from the room as in the room', () => {
    const doc = roomHolding(holding(node('a'), node('b', { position: [900, 40] }), node('c'), holding(node('d'))));
    const tab = normalizeWorkflow(docToWorkflow(doc));
    expect(innerOf(tab.nodes[0]).every(item => item.position.every(Number.isFinite))).toBe(true);
    expect(roomContentId(tab)).toBe(docContentId(doc, tab));
  });

  it('get the places in the room that they get in the tab, at every level', () => {
    const received = workflow([node('a'), holding(node('b'), node('c')), node('f', { type: 'group' }), node('m', { parentId: 'f' })]);
    const doc = workflowToDoc(received, createWorkflowDoc(Y.Doc));
    const tab = normalizeWorkflow(received);
    const stored = doc.getMap('nodes');
    for (const item of tab.nodes) {
      expect((stored.get(item.id) as WorkflowNode).position).toEqual(item.position);
      expect(comparedEntry('nodes', stored.get(item.id))).toBe(comparedEntry('nodes', item));
    }
    expect(docContentId(doc, tab)).toBe(roomContentId(tab));
    // Handed over once more it changes nothing.
    let writes = 0;
    doc.on('update', () => { writes += 1; });
    workflowToDoc(tab, doc);
    workflowToDoc(received, doc);
    expect(writes).toBe(0);
  });
});
