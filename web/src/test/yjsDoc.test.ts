import { describe, expect, it } from 'vitest';
import * as Y from 'yjs';
import { createWorkflowDoc, docToWorkflow, workflowToDoc } from '../collab/yjsDoc';
import type { Workflow } from '../types';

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
      groups: [],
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
      groups: [],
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
      groups: [],
      outputs: {},
      parameters: [],
    };

    expect(docToWorkflow(workflowToDoc(unnamedWorkflow, createWorkflowDoc(Y.Doc))).name).toBe('Sin título');
  });
});
