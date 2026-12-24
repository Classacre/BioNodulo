// The row for nodes wired in a circle: the engine names them by id, the editor
// by the titles the canvas shows, in the order they are linked.

import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { GraphError, NodeError } from '@bionodulo/contract';
import i18n, { setLanguage } from '../i18n';
import { publishEngineErrors } from '../features/issues/engineIssues';
import { engineIssuesAtom, issueSourcesAtom, issuesAtom, issuesForNodeAtomFamily, recheckGraph } from '../features/issues/issuesStore';
import type { ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';

const store = getDefaultStore();
const objectInfo = {
  sorter: { display_name: 'Sort reads', input_types: {} },
  filter: { display_name: 'Filter reads', input_types: {} },
} as unknown as ObjectInfo;

const node = (id: string, type: string, more: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type, position: [0, 0], params: {}, ...more } as WorkflowNode
);
const link = (from: string, to: string): WorkflowEdge => (
  { id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } }
);
const ring: Pick<Workflow, 'nodes' | 'edges'> = {
  nodes: [node('n_1', 'sorter'), node('n_2', 'filter'), node('n_3', 'sorter', { ui: { title: 'Behind it' } } as Partial<WorkflowNode>)],
  edges: [link('n_1', 'n_2'), link('n_2', 'n_1'), link('n_2', 'n_3')],
};
const workflow = (content: Pick<Workflow, 'nodes' | 'edges'> = ring): Workflow => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Ring', outputs: {}, ...content }
);
const engineText = "Cycle detected: Workflow contains a cycle. Remaining nodes: {'n_1', 'n_2', 'n_3'}";
const cycle = (...ids: string[]): GraphError & NodeError => ({ code: 'cycle', message: engineText, ...(ids.length ? { node_ids: ids } : {}) });

function show(wf: Workflow) {
  store.set(issueSourcesAtom, { workflow: wf, objectInfo, resolveReport: null, localHost: false, hostChecks: false });
  recheckGraph(wf, objectInfo);
}
const rows = () => store.get(issuesAtom);
const texts = () => rows().map(issue => `${issue.title}: ${i18n.t(issue.message.key, issue.message.values)}`);

beforeEach(() => {
  store.set(engineIssuesAtom, { workflowId: null, found: [] });
  show(workflow());
});
afterEach(async () => { await setLanguage('en'); });

describe('nodes wired in a circle', () => {
  it('are named by their titles in link order, in both languages, on the first of them', async () => {
    publishEngineErrors(workflow(), { graph_errors: [cycle('n_1', 'n_2')] });

    expect(texts()).toEqual(['Sort reads: Wired in a circle: Sort reads → Filter reads → Sort reads. Remove one of the links between them.']);
    expect(rows()).toEqual([expect.objectContaining({ nodeId: 'n_1', kind: 'connection', severity: 'blocker' })]);
    expect(rows()[0]).not.toHaveProperty('path');
    expect(store.get(issuesForNodeAtomFamily('n_1'))).toHaveLength(1);
    expect(texts()[0]).not.toMatch(/n_\d|Behind it/);

    await setLanguage('es');
    expect(texts()).toEqual(['Sort reads: Conexión en círculo: Sort reads → Filter reads → Sort reads. Quita uno de los enlaces entre ellos.']);
  });

  it('carry the titles the person gave them', () => {
    const named = workflow({ ...ring, nodes: [node('n_1', 'sorter', { ui: { title: 'By name' } } as Partial<WorkflowNode>), ...ring.nodes.slice(1)] });
    show(named);
    publishEngineErrors(named, { graph_errors: [cycle('n_1', 'n_2')] });
    expect(texts()[0]).toContain('By name → Filter reads → By name');
  });

  it('a link from a node to itself names it twice', () => {
    publishEngineErrors(workflow(), { graph_errors: [cycle('n_2')] });
    expect(texts()[0]).toContain('Filter reads → Filter reads.');
  });

  it('inside a loop are a row of the loop, which any edit of the workflow takes away', () => {
    const looped = workflow({ ...ring, nodes: [...ring.nodes, node('loop', 'sorter', { ui: { title: 'Each sample' } } as Partial<WorkflowNode>)] });
    show(looped);
    publishEngineErrors(looped, { node_errors: { loop: [cycle('n_1', 'n_2')] } });
    expect(rows()).toEqual([expect.objectContaining({ nodeId: 'loop', title: 'Each sample' })]);
    expect(texts()[0]).toContain('Sort reads → Filter reads → Sort reads');

    show({ ...looped, edges: looped.edges.filter(edge => edge.id !== 'n_2-n_1') });
    expect(rows()).toEqual([]);
  });

  it('inside a subgraph within a subgraph are a row of the outer one, by their own titles', () => {
    const inner = node('inner', 'subgraph', { params: { workflow: ring } });
    const nested = workflow({ nodes: [node('outer', 'subgraph', { params: { workflow: { nodes: [inner], edges: [] } }, ui: { title: 'Clean up' } } as Partial<WorkflowNode>)], edges: [] });
    show(nested);
    publishEngineErrors(nested, { node_errors: { outer: [cycle('outer/inner/n_1', 'outer/inner/n_2')] } });
    expect(rows()).toEqual([expect.objectContaining({ nodeId: 'outer', title: 'Clean up' })]);
    expect(texts()[0]).toContain('Sort reads → Filter reads → Sort reads');
  });

  it('go when any node changes, though the row leads to the first of them', () => {
    publishEngineErrors(workflow(), { graph_errors: [cycle('n_1', 'n_2')] });
    show(workflow({ ...ring, nodes: ring.nodes.map(item => ({ ...item, position: [9, 9] as [number, number] })) }));
    expect(rows()).toHaveLength(1);
    show(workflow({ ...ring, nodes: ring.nodes.map(item => (item.id === 'n_2' ? { ...item, params: { depth: 3 } } : item)) }));
    expect(rows()).toEqual([]);
  });

  it.each([
    ['the engine does not say which they are', cycle()],
    ['one of them is not in the workflow', cycle('n_1', 'gone')],
    ['one of them is not in the subgraph', cycle('n_1/n_2')],
  ])('keep the text of the engine when %s', (_what, error) => {
    publishEngineErrors(workflow(), { graph_errors: [error] });
    expect(texts()).toEqual([`: ${engineText}`]);
    expect(rows()[0].nodeId).toBeUndefined();
  });
});
