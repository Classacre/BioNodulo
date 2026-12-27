// A link that brings another kind of data than its input takes, and what the
// engine says of a step inside a subgraph, as rows of the issue list. The
// sentences are the engine's own:
// tests/ux/test_running_again_says_what_it_does.py asserts that validation
// writes exactly those of the fixture both sides read.
import { act, cleanup, render, renderHook, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../tests/fixtures/link_types.json';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import IssuesPanel from '../features/issues/IssuesPanel';
import NodeIssueMark from '../features/issues/NodeIssueMark';
import { publishEngineErrors } from '../features/issues/engineIssues';
import { blockerCountAtom, engineIssuesAtom, issueSourcesAtom, issuesAtom, recheckGraph } from '../features/issues/issuesStore';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import type { Workflow, WorkflowNode } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const clientMocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()), ...clientMocks,
}));

const store = getDefaultStore();
const catalogue = normalizeObjectInfo(rawMetadata);
const workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', outputs: {},
  edges: fixture.workflow.edges,
  nodes: fixture.workflow.nodes.map(node => ({ position: [0, 0], ...node })) as unknown as WorkflowNode[],
} as Workflow;

function show(open: Workflow) {
  store.set(issueSourcesAtom, { workflow: open, objectInfo: catalogue, resolveReport: null, localHost: false, hostChecks: false });
  recheckGraph(open, catalogue);
}

let commands: TestCommands;
beforeEach(async () => {
  await setLanguage('en');
  commands = installTestCommands({ services: { getActiveWorkflow: () => workflow } });
  show(workflow);
});
afterEach(async () => {
  cleanup();
  commands.dispose();
  store.set(engineIssuesAtom, { workflowId: null, found: [] });
  store.set(issueSourcesAtom, { workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false });
  await setLanguage('en');
});

describe('a link whose types do not match', () => {
  const rows = () => store.get(issuesAtom).filter(issue => issue.message.key === 'issues.linkTypes');

  it('is a warning at the input, by the names on the screen, and stops nothing', () => {
    const before = store.get(blockerCountAtom);
    expect(publishEngineErrors(workflow, { warnings: fixture.warnings })).toEqual([]);
    expect(rows().map(({ nodeId, title, kind, severity, message }) => [nodeId, title, kind, severity, message.values])).toEqual([
      ['check', 'FastQC', 'connection', 'warning', { input: 'Reads', takes: 'FASTQ_LIST', source: 'Input GFF/GTF', brings: 'GFF_GTF' }],
      ['group', 'Quality', 'connection', 'warning', { input: 'Reads', takes: 'FASTQ_LIST', source: 'Input GFF/GTF', brings: 'GFF_GTF' }],
    ]);
    expect(store.get(blockerCountAtom)).toBe(before);
  });

  it('is marked on the step, with what is wrong', () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    render(<NodeIssueMark nodeId="check" />);
    const mark = screen.getByRole('img', { name: /^Reads takes FASTQ_LIST, but the link from Input GFF\/GTF/ });
    expect(mark.dataset.severity).toBe('warning');
  });

  it('is said in both languages', async () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    render(<IssuesPanel onClose={() => {}} />);
    expect(within(screen.getByRole('region', { name: /Connections/ })).getAllByText(/^Reads takes FASTQ_LIST, but the link from Input GFF\/GTF brings GFF_GTF\./)).toHaveLength(2);
    cleanup();
    await setLanguage('es');
    render(<IssuesPanel onClose={() => {}} />);
    expect(screen.getAllByText(/pero el enlace desde Input GFF\/GTF trae GFF_GTF/)).toHaveLength(2);
  });

  it('is listed by the check of a workflow that finds nothing else', async () => {
    const { result } = renderHook(() => useWorkflow());
    clientMocks.apiPost.mockResolvedValueOnce({ valid: true, errors: [], warnings: [fixture.warnings[0]], node_errors: {}, graph_errors: [] });
    await act(async () => { await expect(result.current.validate(workflow)).resolves.toMatchObject({ valid: true }); });
    expect(rows().map(({ nodeId }) => nodeId)).toEqual(['check']);
  });

  it('goes when the link is gone', () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    show({ ...workflow, edges: workflow.edges.slice(1) });
    expect(rows()).toEqual([]);
  });
});

describe('what the engine says of a step inside a subgraph', () => {
  const answer = (message: string) => publishEngineErrors(workflow, { node_errors: { group: [{ code: 'missing_required_input', message }] } });

  it('names the step and the input as the screen does and leads to the step', () => {
    answer("Subgraph 'group': Node 'inner' (fastqc) missing required input 'reads'");
    expect(store.get(engineIssuesAtom).found.map(({ issue }) => issue)).toEqual([expect.objectContaining({
      nodeId: 'inner', path: ['group'], input: 'reads', title: 'FastQC', severity: 'blocker',
      message: { key: 'issues.connect', values: { input: 'Reads' } },
    })]);
  });

  it('leaves the ids out of any other text', () => {
    const [issue] = answer("Subgraph 'group': Node 'inner' (fastqc) references unknown output port 'x'");
    expect(issue).toMatchObject({ nodeId: 'inner', path: ['group'], title: 'FastQC', message: { values: { text: "references unknown output port 'x'" } } });
  });

  it('keeps the text as it came when the step is not there', () => {
    const [issue] = answer("Subgraph 'group': Node 'gone' (fastqc) missing required input 'reads'");
    expect(issue.nodeId).toBe('group');
    expect(issue.message.values?.text).toContain("'gone'");
  });
});
