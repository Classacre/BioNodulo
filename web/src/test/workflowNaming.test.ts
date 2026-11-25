import { describe, expect, it } from 'vitest';
import type { Workflow, WorkflowNode } from '../types';
import { distinctWorkflowName, isUntitledWorkflowName, resolveWorkflowName, suggestWorkflowName } from '../utils/workflowNaming';

function node(id: string, category: string, tools: string[] = []): WorkflowNode {
  return {
    id,
    type: id,
    position: [0, 0],
    params: {},
    node_info: {
      id,
      display_name: id,
      category,
      requires_external_tools: tools,
    },
  };
}

function workflow(partial: Partial<Workflow>): Workflow {
  return {
    version: '2.0',
    app: 'BioNodulo',
    name: '',
    description: '',
    nodes: [],
    edges: [],
    groups: [],
    outputs: {},
    ...partial,
  };
}

describe('workflow naming i18n', () => {
  it('returns generated workflow names from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');
    await setLanguage('es');

    expect(i18n.t('workflowNaming.categories.Alignment')).toBe('alineación');
    expect(suggestWorkflowName(workflow({
      nodes: [
        node('bwa', 'Alignment', ['BWA']),
        node('samtools', 'Alignment', ['samtools']),
      ],
    }))).toBe('BWA + samtools alineación');
    expect(suggestWorkflowName(workflow({
      nodes: [
        node('custom', 'Custom', []),
      ],
    }))).toBe('flujo de trabajo de custom');
    expect(resolveWorkflowName(workflow({ name: '', nodes: [] }))).toBe('Flujo de trabajo sin título');
    expect(resolveWorkflowName(workflow({ name: '', nodes: [] }))).not.toBe('Workflow sin título');
    expect(i18n.t('workflowNaming.fallbackCategory')).toBe('flujo de trabajo');
    expect(i18n.t('workflowNaming.categoryWorkflow', { category: 'custom' })).toBe('flujo de trabajo de custom');
  });

  it('recognizes canonical untitled workflow names for display fallbacks', () => {
    expect(isUntitledWorkflowName('')).toBe(true);
    expect(isUntitledWorkflowName('Untitled')).toBe(true);
    expect(isUntitledWorkflowName('Untitled Workflow')).toBe(true);
    expect(isUntitledWorkflowName('new workflow')).toBe(true);
    expect(isUntitledWorkflowName('RNA-seq QC')).toBe(false);
  });

  it.each([true, false, 'samtools', { samtools: true }])('opens untitled workflows with historical external-tool metadata: %s', requiresTools => {
    const imported = node('imported', 'Alignment');
    imported.node_info = { ...imported.node_info, requires_external_tools: requiresTools } as unknown as WorkflowNode['node_info'];
    expect(resolveWorkflowName(workflow({ name: 'Untitled', nodes: [imported] }))).toBe('alignment workflow');
  });
});

describe('distinctWorkflowName', () => {
  it('keeps a name no open tab has, and numbers one that is taken', () => {
    expect(distinctWorkflowName('My QC flow', ['Other'])).toBe('My QC flow');
    expect(distinctWorkflowName('My QC flow', ['my qc flow '])).toBe('My QC flow (2)');
    expect(distinctWorkflowName('My QC flow', ['My QC flow', 'My QC flow (2)'])).toBe('My QC flow (3)');
    // A copy of a numbered name counts on from its number.
    expect(distinctWorkflowName('QC (2)', ['QC', 'QC (2)'])).toBe('QC (3)');
  });
});
