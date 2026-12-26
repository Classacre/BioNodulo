import { describe, expect, it } from 'vitest';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { idsInUse, withOwnIds } from '../utils/stepIds';
import { convertSelectionToSubgraph, unpackSubgraph } from '../utils/subgraph';

function node(id: string, x = 0, y = 0): WorkflowNode {
  return { id, type: 'python_code', position: [x, y], params: {} };
}

// source -> [a -> b] -> sink, with a second wire source2 -> b so the input
// boundary has two distinct outside sources.
function makeLevel() {
  const nodes = [node('source'), node('source2'), node('a', 100, 0), node('b', 300, 0), node('sink')];
  const edges: WorkflowEdge[] = [
    { id: 'e-sa', from: { node: 'source', output: 'out' }, to: { node: 'a', input: 'in' } },
    { id: 'e-s2b', from: { node: 'source2', output: 'out' }, to: { node: 'b', input: 'in' } },
    { id: 'e-ab', from: { node: 'a', output: 'result' }, to: { node: 'b', input: 'data' } },
    { id: 'e-bs', from: { node: 'b', output: 'result' }, to: { node: 'sink', input: 'in' } },
  ];
  return { nodes, edges };
}

describe('convertSelectionToSubgraph', () => {
  it('requires at least two selected nodes', () => {
    const { nodes, edges } = makeLevel();
    expect(convertSelectionToSubgraph(nodes, edges, ['a'], 'Sub')).toBeNull();
    expect(convertSelectionToSubgraph(nodes, edges, [], 'Sub')).toBeNull();
  });

  it('replaces the selection with a subgraph node at the selection centroid', () => {
    const { nodes, edges } = makeLevel();
    const result = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const sub = result.nodes.find(n => n.type === 'subgraph')!;
    expect(sub.position).toEqual([200, 0]);
    expect(result.nodes.map(n => n.id).sort()).toEqual(['sink', 'source', 'source2', sub.id].sort());
    expect(result.nodes.some(n => n.id === 'a')).toBe(false);
    expect(result.nodes.some(n => n.id === 'b')).toBe(false);
  });

  it('synthesizes one port per unique outside source -> inside slot pair, named in__N__S / out__N__S', () => {
    const { nodes, edges } = makeLevel();
    const result = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const sub = result.nodes.find(n => n.type === 'subgraph')!;
    const inputPorts = sub.params.input_ports as { name: string; innerNodeId: string; innerSlot: string }[];
    const outputPorts = sub.params.output_ports as { name: string; innerNodeId: string; innerSlot: string }[];

    expect(inputPorts.map(p => p.name).sort()).toEqual(['in__a__in', 'in__b__in']);
    expect(inputPorts.find(p => p.name === 'in__a__in')).toMatchObject({ innerNodeId: 'a', innerSlot: 'in' });
    expect(outputPorts.map(p => p.name)).toEqual(['out__b__result']);
    expect(outputPorts[0]).toMatchObject({ innerNodeId: 'b', innerSlot: 'result' });
  });

  it('moves internal edges into the embedded workflow and retargets boundary edges', () => {
    const { nodes, edges } = makeLevel();
    const result = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const sub = result.nodes.find(n => n.type === 'subgraph')!;
    const inner = sub.params.workflow as { nodes: WorkflowNode[]; edges: WorkflowEdge[] };

    expect(inner.nodes.map(n => n.id).sort()).toEqual(['a', 'b']);
    expect(inner.edges.map(e => e.id)).toEqual(['e-ab']);

    const sa = result.edges.find(e => e.id === 'e-sa')!;
    expect(sa.to).toEqual({ node: sub.id, input: 'in__a__in' });
    const bs = result.edges.find(e => e.id === 'e-bs')!;
    expect(bs.from).toEqual({ node: sub.id, output: 'out__b__result' });
    // Internal edge is gone from the parent level.
    expect(result.edges.some(e => e.id === 'e-ab')).toBe(false);
  });

  it('synthesizes node_info so the parent canvas renders the port handles', () => {
    const { nodes, edges } = makeLevel();
    const result = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const sub = result.nodes.find(n => n.type === 'subgraph')!;
    expect(sub.node_info?.return_names).toEqual(['out__b__result']);
    expect(Object.keys(sub.node_info?.input_types?.required ?? {}).sort()).toEqual(['in__a__in', 'in__b__in']);
  });
});

describe('unpackSubgraph', () => {
  it('is the inverse of convert: nodes, edges and boundary wiring are restored', () => {
    const { nodes, edges } = makeLevel();
    const converted = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const subId = converted.nodes.find(n => n.type === 'subgraph')!.id;
    const restored = unpackSubgraph(converted.nodes, converted.edges, subId)!;

    expect(restored.nodes.map(n => n.id).sort()).toEqual(['a', 'b', 'sink', 'source', 'source2']);
    const byId = new Map(restored.edges.map(e => [e.id, e]));
    expect(byId.get('e-sa')!.to).toEqual({ node: 'a', input: 'in' });
    expect(byId.get('e-s2b')!.to).toEqual({ node: 'b', input: 'in' });
    expect(byId.get('e-ab')).toBeDefined();
    expect(byId.get('e-bs')!.from).toEqual({ node: 'b', output: 'result' });
  });

  it('puts the nodes where they were, or, when the subgraph node was moved, as far from there as it is', () => {
    const { nodes, edges } = makeLevel();
    const { nodes: made, edges: outside, subgraphId } = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const spots = (level: WorkflowNode[]) => unpackSubgraph(level, outside, subgraphId)!.nodes.filter(n => 'ab'.includes(n.id)).map(n => n.position);
    expect(spots(made)).toEqual([[100, 0], [300, 0]]);
    expect(spots(made.map(n => (n.id === subgraphId ? { ...n, position: [n.position[0] + 40, 500] } : n)))).toEqual([[140, 500], [340, 500]]);
  });

  it('brings the steps of a muted or bypassed subgraph out muted or bypassed, a note left out', () => {
    const { nodes, edges } = makeLevel();
    const made = convertSelectionToSubgraph([...nodes, { ...node('n'), type: 'note' }], edges, ['a', 'b', 'n'], 'Sub')!;
    for (const flag of ['muted', 'bypassed'] as const) {
      const off = made.nodes.map(n => (n.type === 'subgraph' ? { ...n, ui: { ...n.ui, [flag]: true } } : n));
      const flags = unpackSubgraph(off, made.edges, made.subgraphId)!.nodes.map(n => [n.id, Boolean(n.ui?.[flag])]);
      expect(Object.fromEntries(flags)).toEqual({ source: false, source2: false, sink: false, a: true, b: true, n: false });
    }
  });

  it('hands a value set on the subgraph node for a port to the step behind it, unless a link feeds the port', () => {
    const { nodes, edges } = makeLevel();
    const made = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const withValues = made.nodes.map(n => (n.type === 'subgraph' ? { ...n, params: { ...n.params, in__a__in: 'x', in__b__in: 'y' } } : n));
    const out = unpackSubgraph(withValues, made.edges.filter(edge => edge.id !== 'e-sa'), made.subgraphId)!;
    expect(out.nodes.filter(n => 'ab'.includes(n.id)).map(n => n.params)).toEqual([{ in: 'x' }, {}]);
  });

  it('returns null for non-subgraph nodes or a missing embedded workflow', () => {
    const { nodes, edges } = makeLevel();
    expect(unpackSubgraph(nodes, edges, 'a')).toBeNull();
    const hollow: WorkflowNode = { id: 'hollow', type: 'subgraph', position: [0, 0], params: {} };
    expect(unpackSubgraph([hollow], [], 'hollow')).toBeNull();
  });

  it('drops parent edges that reference ports without a mapping', () => {
    const { nodes, edges } = makeLevel();
    const converted = convertSelectionToSubgraph(nodes, edges, ['a', 'b'], 'Sub')!;
    const sub = converted.nodes.find(n => n.type === 'subgraph')!;
    // Add a dangling edge into a port that does not exist.
    const withDangling = {
      nodes: converted.nodes,
      edges: [...converted.edges, { id: 'e-bad', from: { node: 'source', output: 'out' }, to: { node: sub.id, input: 'in__nope__nope' } }],
    };
    const restored = unpackSubgraph(withDangling.nodes, withDangling.edges, sub.id)!;
    expect(restored.edges.some(e => e.id === 'e-bad')).toBe(false);
  });
});

describe('a Retry step that lists steps', () => {
  const retry = (value: unknown): WorkflowNode => ({ id: 'retry', type: 'retry', position: [0, 0], params: { only_retry_specific_nodes: value } });
  const link = (from: string, to: string): WorkflowEdge => ({ id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } });
  const listed = (nodes: WorkflowNode[]) => nodes.find(n => n.id === 'retry')!.params.only_retry_specific_nodes;

  it.each([
    ['a', (id: string) => `a, ${id}`],
    ['x,a', (id: string) => `x,a, ${id}`],
    [['a', 'b'], (id: string) => ['a', 'b', id]],
  ])('%s: also lists the subgraph the step went into, and is as it was after unpacking', (value, withGroup) => {
    const nodes = [retry(value), node('a'), node('b'), node('x')];
    const made = convertSelectionToSubgraph(nodes, [link('retry', 'a')], ['a', 'b'], 'Sub')!;
    expect(listed(made.nodes)).toEqual(withGroup(made.subgraphId));
    expect(listed(unpackSubgraph(made.nodes, made.edges, made.subgraphId)!.nodes)).toEqual(value);
  });

  it('and is copied with the subgraph lists the copy of the step once that is unpacked', () => {
    const nodes = [retry('a'), node('a'), node('b')];
    const made = convertSelectionToSubgraph(nodes, [link('retry', 'a')], ['a', 'b'], 'Sub')!;
    const copy = withOwnIds(made, idsInUse(made.nodes));
    const out = unpackSubgraph(copy.nodes, copy.edges, copy.ids.get(made.subgraphId)!)!;
    const [step] = out.edges.map(edge => edge.to.node);
    expect(step).not.toBe('a');
    expect(out.nodes.find(n => n.type === 'retry')!.params.only_retry_specific_nodes).toBe(step);
  });

  it.each([['x'], [''], [undefined]])('%s: stays as it is when it lists none of the steps', value => {
    const made = convertSelectionToSubgraph([retry(value), node('a'), node('b'), node('x')], [], ['a', 'b'], 'Sub')!;
    expect(listed(made.nodes)).toEqual(value);
    expect(listed(unpackSubgraph(made.nodes, made.edges, made.subgraphId)!.nodes)).toEqual(value);
  });

  it('that lists the subgraph by its own name lists every step that came out of it, notes left out', () => {
    const made = convertSelectionToSubgraph([node('a'), { ...node('n'), type: 'note' }, node('b')], [], ['a', 'n', 'b'], 'Sub')!;
    for (const [value, after] of [[made.subgraphId, 'a, b'], [`x, ${made.subgraphId}`, 'x, a, b'], [[made.subgraphId, 'x'], ['a', 'b', 'x']]] as const) {
      expect(listed(unpackSubgraph([retry(value), node('x'), ...made.nodes], [], made.subgraphId)!.nodes)).toEqual(after);
    }
  });

  it('inside the subgraph follows a step that gets another id on the way out', () => {
    const made = convertSelectionToSubgraph([retry('a,b'), node('a'), node('b')], [link('retry', 'a')], ['retry', 'a', 'b'], 'Sub')!;
    const out = unpackSubgraph([node('a'), ...made.nodes], made.edges, made.subgraphId)!;
    const other = out.ids.get('a')!;
    expect(other).toMatch(/^python_code_[0-9a-f]{8}$/);
    expect(listed(out.nodes)).toBe(`${other},b`);
    expect(out.edges.map(edge => edge.to.node)).toEqual([other]);
  });
});

describe('a subgraph whose steps have the ids of steps outside, as copies made before had', () => {
  it('gives those steps ids of their own, the same ones each time, and keeps links apart that had one id', () => {
    const inside = [node('a'), node('b')];
    const edges: WorkflowEdge[] = [{ id: 'ab', from: { node: 'a', output: 'result' }, to: { node: 'b', input: 'data' } }];
    const copy: WorkflowNode = {
      ...node('copy'), type: 'subgraph',
      params: { workflow: { nodes: inside, edges }, input_ports: [{ name: 'in1', innerNodeId: 'A', innerSlot: 'in' }, { name: 'in2', innerNodeId: 'a', innerSlot: 'in' }], output_ports: [] },
    };
    const level = [node('src'), node('A'), node('b'), copy];
    const outside: WorkflowEdge[] = [
      { id: 'ab', from: { node: 'A', output: 'result' }, to: { node: 'b', input: 'data' } },
      { id: 'sc', from: { node: 'src', output: 'out' }, to: { node: 'copy', input: 'in2' } },
      { id: 'lost', from: { node: 'src', output: 'out' }, to: { node: 'copy', input: 'in1' } },
    ];
    const out = unpackSubgraph(level, outside, 'copy')!;
    const [a, b] = [out.ids.get('a')!, out.ids.get('b')!];
    // Ids that differ in upper and lower case alone would share a folder.
    expect(new Set(out.nodes.map(n => n.id.toLowerCase())).size).toBe(5);
    expect(out.edges.map(edge => `${edge.from.node}->${edge.to.node}`)).toEqual(['A->b', `src->${a}`, `${a}->${b}`]);
    expect(new Set(out.edges.map(edge => edge.id)).size).toBe(3);
    expect(out.lostLinks).toBe(1);
    expect(unpackSubgraph(level, outside, 'copy')).toEqual(out);
  });
});
