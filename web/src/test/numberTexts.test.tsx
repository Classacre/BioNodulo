// A number field that holds a text its step refuses, as a row of the issue
// list. The sentences are the engine's own: tests/test_number_texts.py asserts
// that validation writes exactly those of the fixture both sides read.
import { act, cleanup, render, renderHook, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../tests/fixtures/number_texts.json';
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
const workflow: Workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', edges: [], outputs: {},
  nodes: fixture.workflow.nodes.map(node => ({ position: [0, 0], ...node })) as unknown as WorkflowNode[],
};

function show(open: Workflow) {
  store.set(issueSourcesAtom, { workflow: open, objectInfo: catalogue, resolveReport: null, localHost: false, hostChecks: false });
  recheckGraph(open, catalogue);
}
const values = () => store.get(issuesAtom).filter(issue => issue.message.key === 'issues.textForNumber');

describe('a text in a number field', () => {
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

  it('is a warning that leads to the field, also inside a subgraph, and stops nothing', () => {
    const blockersBefore = store.get(blockerCountAtom);
    expect(publishEngineErrors(workflow, { warnings: fixture.warnings })).toEqual([]);
    expect(values().map(({ nodeId, path, input, severity, kind }) => [[...path ?? [], nodeId].join('/'), input, severity, kind])).toEqual([
      ['joining/inner', 'min_overlap', 'warning', 'value'],
      ['join', 'phred_offset', 'warning', 'value'],
    ]);
    expect(store.get(blockerCountAtom)).toBe(blockersBefore);
  });

  it('is said in the words of the editor, in both languages, and marked on its node', async () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    render(<IssuesPanel onClose={() => {}} />);
    const section = screen.getByRole('region', { name: /Values/ });
    expect(within(section).getAllByText(/^(Phred offset|Min overlap) holds a text where this step takes a number, and the step refuses it\. The run will stop here, unless/i)).toHaveLength(2);
    cleanup();
    const { container } = render(<NodeIssueMark nodeId="join" />);
    expect(container.querySelector<HTMLElement>('.bio-node-issue-mark')?.dataset.severity).toBe('warning');
    cleanup();
    await setLanguage('es');
    render(<IssuesPanel onClose={() => {}} />);
    expect(screen.getAllByText(/contiene un texto donde este paso espera un número, y el paso lo rechaza/)).toHaveLength(2);
  });

  it('goes away when the number was entered again', () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    const corrected = { ...workflow, nodes: workflow.nodes.map(node => (node.id === 'join' ? { ...node, params: { ...node.params, phred_offset: 33 } } : node)) };
    show(corrected);
    expect(values().filter(({ nodeId }) => nodeId === 'join')).toEqual([]);
  });

  it('is listed by the check of a workflow that finds nothing else', async () => {
    const { result } = renderHook(() => useWorkflow());
    clientMocks.apiPost.mockResolvedValueOnce({ valid: true, errors: [], warnings: [fixture.warnings[1]], node_errors: {}, graph_errors: [] });
    await act(async () => { await expect(result.current.validate(workflow)).resolves.toMatchObject({ valid: true }); });
    expect(values().map(({ nodeId, input }) => [nodeId, input])).toEqual([['join', 'phred_offset']]);
  });
});
