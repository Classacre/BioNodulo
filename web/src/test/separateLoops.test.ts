// The row for a step that the passes of two separate loops feed. The errors are
// the engine's own: tests/execution/test_a_step_fed_by_two_loops.py asserts
// that validation gives exactly those of the fixture both sides read.

import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, expect, it } from 'vitest';
import fixture from '../../../tests/fixtures/separate_loops.json';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import i18n, { setLanguage } from '../i18n';
import { publishEngineErrors, type EngineErrors } from '../features/issues/engineIssues';
import { engineIssuesAtom, issueSourcesAtom, issuesAtom, recheckGraph } from '../features/issues/issuesStore';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { Workflow } from '../types';

const store = getDefaultStore();
const catalogue = normalizeObjectInfo(rawMetadata);
const opened = (content: unknown) => ({ id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', outputs: {}, ...(content as object) }) as Workflow;

function rows(workflow: Workflow, node_errors: unknown) {
  store.set(issueSourcesAtom, { workflow, objectInfo: catalogue, resolveReport: null, localHost: false, hostChecks: false });
  recheckGraph(workflow, catalogue);
  publishEngineErrors(workflow, { node_errors: node_errors as EngineErrors['node_errors'] });
  return store.get(issuesAtom).filter(issue => issue.message.key === 'issues.separateLoops');
}

beforeEach(async () => { await setLanguage('en'); });
afterEach(async () => {
  store.set(engineIssuesAtom, { workflowId: null, found: [] });
  await setLanguage('en');
});

it('names the loops by their titles, on the step where they meet, in both languages', async () => {
  const found = rows(opened(fixture.workflow), fixture.node_errors);
  expect(found).toEqual([expect.objectContaining({ nodeId: 'n_4', title: 'Join both', kind: 'connection', severity: 'blocker' })]);
  const { key, values } = found[0].message;
  expect(i18n.t(key, values)).toBe('Values from the passes of these loops meet here: Each sample, For Each. The loops are not inside each other, '
    + "so no pass has all of the values. Link a value of the outer loop's pass to the inner loop, or link the output Results of one of the loops to this step instead.");
  await setLanguage('es');
  expect(i18n.t(key, values)).toContain('estos bucles: Each sample, For Each.');
});

it('tells two loops of one title apart by their ids', () => {
  const workflow = structuredClone(fixture.workflow);
  delete (workflow.nodes[0] as { ui?: unknown }).ui;
  expect(rows(opened(workflow), fixture.node_errors)[0].message.values).toEqual({ loops: 'For Each (n_1), For Each (n_3)' });
});

it('leads to the step inside a subgraph', () => {
  const around = opened({ nodes: [{ id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: fixture.workflow, input_ports: [], output_ports: [] } }], edges: [] });
  expect(rows(around, fixture.inside_a_subgraph)).toEqual([expect.objectContaining({ nodeId: 'n_4', path: ['sub'], title: 'Join both' })]);
});
