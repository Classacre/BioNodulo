// A setting that names a step or a folder which is not there, as a row of the
// issue list. The sentences are the engine's own:
// tests/test_steps_named_by_other_steps.py asserts that validation writes
// exactly those of the fixture both sides read.
import { act, cleanup, render, renderHook, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../tests/fixtures/names_without_a_step.json';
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
const named = () => store.get(issuesAtom).filter(issue => issue.message.key.startsWith('issues.noSuch'));

describe('a setting that names a step which is not there', () => {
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
    expect(named().map(({ nodeId, path, input, severity, kind, message }) => [[...path ?? [], nodeId].join('/'), input, severity, kind, message.values?.names])).toEqual([
      ['lost', 'only_retry_specific_nodes', 'warning', 'value', 'spades_001, kraken2_001'],
      ['design/inner', 'value', 'warning', 'value', 'e1/fe_pairs/'],
    ]);
    expect(store.get(blockerCountAtom)).toBe(blockersBefore);
  });

  it('says in both languages what to do, and is marked on its node', async () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    render(<IssuesPanel onClose={() => {}} />);
    const section = screen.getByRole('region', { name: /Values/ });
    expect(within(section).getByText(/names spades_001, kraken2_001, and there is no such step beside this one.*open the template again\.$/)).toBeInTheDocument();
    expect(within(section).getByText(/names the folder e1\/fe_pairs\/, and this workflow has no such group or loop.*Open the template again/)).toBeInTheDocument();
    cleanup();
    const { container } = render(<NodeIssueMark nodeId="lost" />);
    expect(container.querySelector<HTMLElement>('.bio-node-issue-mark')?.dataset.severity).toBe('warning');
    cleanup();
    await setLanguage('es');
    render(<IssuesPanel onClose={() => {}} />);
    expect(screen.getByText(/indica spades_001, kraken2_001, y junto a este paso no hay ninguno con ese nombre/)).toBeInTheDocument();
    expect(screen.getByText(/indica la carpeta e1\/fe_pairs\/, y este flujo de trabajo no tiene ese grupo o bucle/)).toBeInTheDocument();
  });

  it('goes away when a step with the name is there, without an edit of the Retry step', () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    show({ ...workflow, nodes: [...workflow.nodes, { ...workflow.nodes[0], id: 'spades_001' }] });
    expect(named()).toEqual([]);
  });

  it('is listed by the check of a workflow that finds nothing else', async () => {
    const { result } = renderHook(() => useWorkflow());
    clientMocks.apiPost.mockResolvedValueOnce({ valid: true, errors: [], warnings: [fixture.warnings[0]], node_errors: {}, graph_errors: [] });
    await act(async () => { await expect(result.current.validate(workflow)).resolves.toMatchObject({ valid: true }); });
    expect(named().map(({ nodeId }) => nodeId)).toEqual(['lost']);
  });
});
