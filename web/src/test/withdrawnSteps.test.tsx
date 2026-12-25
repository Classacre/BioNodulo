// A step whose type was withdrawn, as a row of the issue list. The sentences
// are the engine's own: tests/test_withdrawn_steps.py asserts that validation
// writes exactly those of the fixture both sides read.
import { cleanup, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import fixture from '../../../tests/fixtures/withdrawn_steps.json';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import IssuesPanel from '../features/issues/IssuesPanel';
import NodeIssueMark from '../features/issues/NodeIssueMark';
import { publishEngineErrors } from '../features/issues/engineIssues';
import { blockerCountAtom, engineIssuesAtom, issueSourcesAtom, issuesAtom, recheckGraph } from '../features/issues/issuesStore';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();
const catalogue = normalizeObjectInfo(rawMetadata);
const deepvariant = /^No conda channel has the program run_deepvariant: .* was installed by hand\.$/;
const eprimer = /^eprimer32 starts the program primer32_core.* Use EMBOSS eprimer3 instead\.$/;

const workflow: Workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', edges: [], outputs: {},
  nodes: fixture.workflow.nodes.map(node => ({ position: [0, 0], ...node })) as unknown as WorkflowNode[],
};

function show(open: Workflow, objectInfo: ObjectInfo = catalogue) {
  store.set(issueSourcesAtom, { workflow: open, objectInfo, resolveReport: null, localHost: false, hostChecks: false });
  recheckGraph(open, objectInfo);
}
const withdrawn = () => store.get(issuesAtom).filter(issue => issue.kind === 'withdrawn');

describe('a withdrawn step', () => {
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

  it('is a warning with its reason, on the step itself also inside a subgraph, and those of one reason stand together', () => {
    const blockersBefore = store.get(blockerCountAtom);
    expect(publishEngineErrors(workflow, { warnings: fixture.warnings })).toEqual([]);
    expect(withdrawn().map(({ nodeId, path, severity, detail }) => [[...path ?? [], nodeId].join('/'), severity, detail])).toEqual([
      ['primers', 'warning', expect.stringMatching(eprimer)],
      ['call_a', 'warning', expect.stringMatching(deepvariant)],
      ['call_b', 'warning', expect.stringMatching(deepvariant)],
      ['calling/call_c', 'warning', expect.stringMatching(deepvariant)],
    ]);
    expect(store.get(blockerCountAtom)).toBe(blockersBefore);
  });

  it('stands in a section of its own, which gives one reason once and leads to every step', async () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    render(<IssuesPanel onClose={() => {}} />);
    const section = screen.getByRole('region', { name: /Withdrawn steps/ });
    expect(within(section).getByRole('heading')).toHaveTextContent('Withdrawn steps4');
    const rows = within(section).getAllByRole('listitem');
    expect(rows.map(row => row.querySelector('.issue-message')?.textContent)).toEqual([
      'This step was withdrawn and may not run.', 'This step was withdrawn and may not run.',
      'This step was withdrawn for the same reason.', 'This step was withdrawn for the same reason.',
    ]);
    expect(within(section).getAllByText(deepvariant)).toHaveLength(1);
    // Not cut after a few lines, as what a run said is: the panel is where the whole reason stands.
    expect(within(section).getByText(deepvariant)).not.toHaveClass('issue-detail');
    expect(within(section).getByText('In Calling')).toBeInTheDocument();
    expect(within(section).getAllByRole('button', { name: /Locate/ })).toHaveLength(4);
    cleanup();
    await setLanguage('es');
    render(<IssuesPanel onClose={() => {}} />);
    expect(within(screen.getByRole('region', { name: /Pasos retirados/ })).getAllByText('Este paso se ha retirado por el mismo motivo.')).toHaveLength(2);
  });

  it('says that the run will stop there when it can only fail, in its row and on its node', async () => {
    const { warnings } = fixture.always_fails;
    const open = { ...workflow, nodes: fixture.always_fails.workflow.nodes.map(node => ({ position: [0, 0], ...node })) as unknown as WorkflowNode[] };
    show(open);
    expect(publishEngineErrors(open, { warnings })).toEqual([]);
    const reason = 'iHS cannot give a right result: vcflib 1.0.13 to 1.0.15 lose the second haplotype of every sample, so it crashes.';
    const stops = 'This step was withdrawn and always fails. The run will stop here, unless the workflow goes on after a failed step.';
    expect(withdrawn().map(({ nodeId, severity, message }) => [nodeId, severity, message.key])).toEqual([
      ['scan', 'warning', 'issues.withdrawnFails'], ['call_a', 'warning', 'issues.withdrawn'],
    ]);
    render(<IssuesPanel onClose={() => {}} />);
    const [row] = within(screen.getByRole('region', { name: /Withdrawn steps/ })).getAllByRole('listitem');
    expect(within(row).getByText(stops)).toBeInTheDocument();
    // The engine's own sentence about it is not repeated behind the reason.
    expect(within(row).getByText(reason)).toBeInTheDocument();
    cleanup();
    const { container } = render(<NodeIssueMark nodeId="scan" />);
    expect(container.querySelector<HTMLElement>('.bio-node-issue-mark')?.title).toBe(`${stops} ${reason}`);
    cleanup();
    await setLanguage('es');
    render(<IssuesPanel onClose={() => {}} />);
    expect(screen.getByText(/^Este paso se ha retirado y siempre falla\. La ejecución se detendrá aquí/)).toBeInTheDocument();
  });

  it('is marked on its node, and on the subgraph node that holds it, with the reason in the name of the mark', () => {
    // Without inputs to fill: a step with an empty one names that first, as what stops the run.
    show(workflow, { ...catalogue, deepvariant: { ...catalogue.deepvariant, input_types: {} } });
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    for (const nodeId of ['call_b', 'calling', 'calling.call_c']) {
      const { container, unmount } = render(<NodeIssueMark nodeId={nodeId} />);
      const mark = container.querySelector<HTMLElement>('.bio-node-issue-mark');
      expect(mark?.dataset.severity).toBe('warning');
      expect(mark?.title).toMatch(/^This step was withdrawn and may not run\. No conda channel /);
      unmount();
    }
  });

  it('is gone with its step, says no more than the engine did, and is left out for a step that is not there', () => {
    publishEngineErrors(workflow, { warnings: fixture.warnings });
    show({ ...workflow, nodes: workflow.nodes.filter(node => node.id === 'primers') });
    expect(withdrawn().map(issue => issue.nodeId)).toEqual(['primers']);

    show(workflow);
    publishEngineErrors(workflow, { warnings: [
      "Node 'call_a' (deepvariant) was withdrawn", "Node 'gone' (deepvariant) was withdrawn: x", "Self-loop on node 'call_a'",
    ] });
    expect(withdrawn()).toEqual([expect.objectContaining({ nodeId: 'call_a' })]);
    expect(withdrawn()[0].detail).toBeUndefined();
  });
});
