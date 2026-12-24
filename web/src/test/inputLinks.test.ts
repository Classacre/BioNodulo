import { describe, expect, it } from 'vitest';
import cases from '../../../tests/fixtures/gathering_inputs.json';
import { rowToWorkflow } from '../api/website';
import { storedContentId } from '../features/workflow/cloudSaveQueue';
import { normalizeWorkflow, workflowSaveKey } from '../features/workflow/openWorkflow';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { NodeMetadata, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { gathersLinks, inLinkOrder, inputGathers, joinInput } from '../utils/inputLinks';
import { deriveView, writeLevelBack, writeViewBack } from '../utils/subgraphView';

// The cases of the first group are the engine's too (tests/test_gathering_inputs.py).

function link(id: string, order?: number, to = { node: 'report', input: 'tables' }): WorkflowEdge {
  return { id, from: { node: id, output: 'file' }, to, ...(order === undefined ? {} : { order }) };
}
/** "id order" of each link, in the order of the list. */
const places = (edges: readonly WorkflowEdge[]) => edges.map(edge => `${edge.id}${edge.order === undefined ? '' : ` ${edge.order}`}`);
const ids = (edges: readonly WorkflowEdge[]) => edges.map(edge => edge.id);

function node(id: string, type = 'string_primitive', params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type, position: [0, 0], params };
}
function workflow(edges: WorkflowEdge[], extra: Partial<Workflow> = {}): Workflow {
  const names = new Set(edges.flatMap(edge => [edge.from.node, edge.to.node]));
  return {
    id: 'wf', version: '2.0', app: 'bionodulo', name: 'Report', description: '', nodes: [...names].map(name => node(name)),
    edges, outputs: {}, parameters: [], ...extra,
  };
}

describe('which inputs keep several links', () => {
  it.each(cases.map(entry => [entry.name, entry] as const))('%s', (_name, { spec, gathers }) => {
    for (const section of ['required', 'optional'] as const) {
      const info = normalizeObjectInfo({ step: { input: { [section]: { it: spec } }, output: [], output_name: [] } });
      const read = info.step?.input_types?.[section]?.it;
      expect(read).toBeDefined();
      expect(gathersLinks(read)).toBe(gathers);
      expect(inputGathers(node('n', 'step'), info.step, 'it')).toBe(gathers);
    }
  });

  it('is no input of a subgraph, a reroute, a panel, an unknown type or a node that is not there', () => {
    const meta = { id: 'x', display_name: 'X', category: '', input_types: { optional: { it: { type: 'FILE_LIST' } } } } as NodeMetadata;
    expect(inputGathers(node('n', 'x'), meta, 'it')).toBe(true);
    expect(inputGathers(node('n', 'x'), meta, 'other')).toBe(false);
    expect(inputGathers(node('n', 'subgraph'), meta, 'it')).toBe(false);
    expect(inputGathers(node('n', 'reroute'), meta, 'it')).toBe(false);
    expect(inputGathers(node('n', 'x'), null, 'it')).toBe(false);
    expect(inputGathers(undefined, meta, 'it')).toBe(false);
    expect(gathersLinks(undefined)).toBe(false);
  });
});

describe('the order of the links into one input', () => {
  it('is the order of the list while no link has a place, which each then gets', () => {
    expect(places(inLinkOrder([link('c'), link('a'), link('b')]))).toEqual(['c 0', 'a 1', 'b 2']);
  });

  it('puts links with a place in their order, equal ones by id, into the positions of that input', () => {
    const other = link('x', undefined, { node: 'other', input: 'in' });
    expect(places(inLinkOrder([link('b', 1), other, link('z', 0), link('a', 1)]))).toEqual(['z 0', 'x', 'a 1', 'b 1']);
  });

  it('puts a link without a place behind the links before it', () => {
    expect(places(inLinkOrder([link('a', 2), link('b', 3), link('new')]))).toEqual(['a 2', 'b 3', 'new 4']);
    expect(places(inLinkOrder([link('old'), link('drawn', 1)]))).toEqual(['old 0', 'drawn 1']);
    expect(places(inLinkOrder([link('b', 5), link('new'), link('a', 2)]))).toEqual(['a 2', 'b 5', 'new 6']);
  });

  it('reads anything but a number as no place', () => {
    const odd = { ...link('odd'), order: 'first' } as unknown as WorkflowEdge;
    expect(places(inLinkOrder([link('a', 3), odd]))).toEqual(['a 3', 'odd 4']);
  });

  it('hands back the same array when there is nothing to do, and on a second call', () => {
    const single = [link('a'), link('b', undefined, { node: 'other', input: 'in' })];
    expect(inLinkOrder(single)).toBe(single);
    const ordered = inLinkOrder([link('b'), link('a'), link('c', 0)]);
    expect(inLinkOrder(ordered)).toBe(ordered);
    // Only what changes is a new object.
    const kept = link('a', 0);
    expect(inLinkOrder([kept, link('b')])[0]).toBe(kept);
  });

  it('gives a joining link the place behind all others, and the first one a place too', () => {
    expect(places(joinInput([], link('first', 7)))).toEqual(['first 0']);
    expect(places(joinInput([link('old')], link('new')))).toEqual(['old 0', 'new 1']);
    expect(places(joinInput([link('a', 4), link('b', 9)], link('new', 1)))).toEqual(['a 4', 'b 9', 'new 10']);
    expect(places(joinInput([link('x', undefined, { node: 'other', input: 'in' })], link('new')))).toEqual(['x', 'new 0']);
  });
});

describe('a workflow that comes into a tab', () => {
  it('keeps the links of a stored file in their order, whatever happens to it afterwards', () => {
    const stored = workflow([link('zeta')]);
    const opened = normalizeWorkflow(stored);
    expect(opened.edges).toBe(stored.edges); // one link needs no place

    const drawn = normalizeWorkflow({ ...opened, nodes: [...opened.nodes, node('alpha')], edges: joinInput(opened.edges, link('alpha')) });
    expect(ids(drawn.edges)).toEqual(['zeta', 'alpha']);
    const reloaded = normalizeWorkflow(JSON.parse(JSON.stringify(drawn)) as Workflow);
    expect(reloaded.edges).toEqual(drawn.edges);
  });

  it('comes back as the same object the second time, also when two links meet in one input by its older name', () => {
    const three = normalizeWorkflow(workflow([link('c'), link('a'), link('b')]));
    expect(ids(three.edges)).toEqual(['c', 'a', 'b']);
    expect(normalizeWorkflow(three)).toBe(three);

    const renamed = normalizeWorkflow(workflow(
      [link('new', undefined, { node: 'sort', input: 'alignment' }), link('old', undefined, { node: 'sort', input: 'bam' })],
      { nodes: [node('new'), node('old'), node('sort', 'samtools_sort')] },
    ));
    expect(renamed.edges.map(edge => [edge.id, edge.to.input, edge.order])).toEqual([['new', 'alignment', 0], ['old', 'alignment', 1]]);
    expect(normalizeWorkflow(renamed)).toBe(renamed);
  });

  it('is not marked as changed for the places it gets', () => {
    const stored = workflow([link('c'), link('a'), link('b')]);
    const opened = normalizeWorkflow(stored);
    expect(workflowSaveKey(normalizeWorkflow(stored))).toBe(workflowSaveKey(opened));

    // A cloud row as it was stored, read back: the same content as the tab's saved state.
    const row = rowToWorkflow({ id: 'wf', name: 'Report', description: null, definition: JSON.parse(JSON.stringify(stored)) });
    const tab = normalizeWorkflow(row);
    expect(storedContentId(workflowSaveKey(row))).toBe(storedContentId(workflowSaveKey(tab)));
    const moved = normalizeWorkflow({ ...tab, edges: [tab.edges[1], tab.edges[0], tab.edges[2]].map((edge, order) => ({ ...edge, order })) });
    expect(storedContentId(workflowSaveKey(moved))).not.toBe(storedContentId(workflowSaveKey(tab)));
  });
});

describe('the level inside a subgraph', () => {
  const inner = (edges: WorkflowEdge[]): WorkflowNode => node('sub', 'subgraph', {
    workflow: { nodes: ['a', 'b', 'c', 'report'].map(id => node(id)), edges }, input_ports: [], output_ports: [],
  });
  const innerEdges = (nodes: WorkflowNode[]) => (nodes[0].params.workflow as { edges: WorkflowEdge[] }).edges;

  it('puts a link with a place at the end of the list into its place, when the edit is folded back', () => {
    const root = [inner([link('a', 0), link('c', 2)])];
    const back = writeLevelBack(root, [], ['sub'], ['a', 'b', 'c', 'report'].map(id => node(id)), [link('a', 0), link('c', 2), link('b', 1)]);
    expect(places(innerEdges(back.nodes))).toEqual(['a 0', 'b 1', 'c 2']);
  });

  it('keeps the order of links that never had a place, and the same list when nothing changes', () => {
    const root = [inner([link('c'), link('a'), link('b')])];
    const view = deriveView(root, [], ['sub'])!;
    const back = writeViewBack(root, [], ['sub'], view.nodes, view.edges);
    expect(places(innerEdges(back.nodes))).toEqual(['c 0', 'a 1', 'b 2']);
  });

  it('does the same at the root, for the history and the room, and hands the same list back otherwise', () => {
    const nodes = ['a', 'b', 'report'].map(id => node(id));
    const ordered = [link('a', 0), link('b', 1)];
    expect(writeViewBack(nodes, ordered, [], nodes, ordered).edges).toBe(ordered);
    expect(places(writeViewBack(nodes, ordered, [], nodes, [link('b', 1), link('a', 0)]).edges)).toEqual(['a 0', 'b 1']);
  });
});
