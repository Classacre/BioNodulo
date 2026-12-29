// Every node a tab holds has a place, whatever the file, the row or the stored
// tab it came from holds, and the nodes that have one stay where they are.
import { act, renderHook, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowRow } from '@bionodulo/contract';
import { rowToWorkflow } from '../api/website';
import { newNodeSize } from '../features/canvasInput/placement';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import { placeNodes } from '../features/workflow/placeNodes';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { getSetting, setSetting } from '../settings/store';
import { cloudConfigAtom } from '../state/appAtoms';
import { writeOpenWorkflows } from '../state/openWorkflows';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../types';
import { placementOverlaps, type PlacementRect } from '../utils/snippetPlacement';

const website = vi.hoisted(() => ({
  listCloudWorkflows: vi.fn(), getCloudWorkflow: vi.fn(), createCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(), submitCloudRun: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({ ...(await importOriginal<typeof import('../api/website')>()), ...website }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

/** A node as a file may hold it: `position` as given, or none. */
function node(id: string, more: Record<string, unknown> = {}): WorkflowNode {
  return { id, type: 'fastqc', params: {}, ...more } as unknown as WorkflowNode;
}
const workflow = (nodes: unknown[], more: Record<string, unknown> = {}): Workflow => ({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Received', description: '', edges: [], outputs: {}, parameters: [], ...more, nodes,
}) as unknown as Workflow;
const subgraph = (id: string, nodes: unknown[], more: Record<string, unknown> = {}) => node(id, {
  type: 'subgraph', params: { workflow: { nodes, edges: [] }, input_ports: [], output_ports: [] }, ...more,
});
const inner = (of: WorkflowNode) => (of.params.workflow as Workflow).nodes;

const places = (nodes: readonly WorkflowNode[]) => nodes.map(item => item.position);
const isFinitePlace = (position: unknown) => Array.isArray(position) && position.length === 2 && position.every(Number.isFinite);

function box(item: WorkflowNode): PlacementRect {
  const size = item.type === 'group' ? { width: item.ui?.width ?? 320, height: item.ui?.height ?? 200 } : newNodeSize(item, null);
  return { x: item.position[0], y: item.position[1], ...size };
}
function overlapping(nodes: readonly WorkflowNode[], gap = 40): string[] {
  const boxes = nodes.map(item => [item.id, box(item)] as const);
  return boxes.flatMap(([id, rect], at) => boxes.slice(at + 1).filter(([, other]) => placementOverlaps(rect, other, gap)).map(([other]) => `${id}/${other}`));
}

describe('a node without a usable position', () => {
  it.each([
    ['no position', undefined], ['a short list', [5]], ['a text in the list', ['x', 1]], ['null', null], ['no number', [NaN, 0]],
    ['nulls', [null, null]], ['an empty text', ['', '']], ['a truth value', [true, 1]], ['a plain text', '56'], ['one coordinate', { x: 1 }],
    ['a list in the list', [[1], [2]]], ['no end', [Infinity, 0]],
  ])('gets one: %s', (_what, position) => {
    const { workflow: placed, placed: count } = placeNodes(workflow([node('a', { position })]));
    expect(placed.nodes[0].position).toEqual([0, 0]);
    expect(count).toBe(1);
    expect(normalizeWorkflow(workflow([node('a', { position }), node('b', { position })])).nodes.every(item => isFinitePlace(item.position))).toBe(true);
  });

  it.each([
    ['number texts', ['5', ' 6.5 '], [5, 6.5]], ['x and y', { x: 5, y: 6 }, [5, 6]], ['x and y as texts', { x: '5', y: '-6' }, [5, -6]],
  ])('is none of the kind when it holds %s: they are read, and not counted', (_what, position, read) => {
    const { workflow: placed, placed: count } = placeNodes(workflow([node('a', { position })]));
    expect(placed.nodes[0].position).toEqual(read);
    expect(count).toBe(0);
  });

  it('goes below what has a place, in rows of four, in the order of the file, and overlaps nothing', () => {
    const kept = [node('k1', { position: [100, 50] }), node('k2', { position: [900, 400], params: { a: 1, b: 2, c: 3 } })];
    const missing = Array.from({ length: 9 }, (_, at) => node(`m${at}`, { params: Object.fromEntries(Array.from({ length: at % 5 }, (_v, i) => [`p${i}`, i])) }));
    const { workflow: placed, placed: count } = placeNodes(workflow([missing[0], ...kept, ...missing.slice(1)]));
    expect(count).toBe(9);
    // The nodes that have a place keep it, and their object.
    expect(placed.nodes[1]).toBe(kept[0]);
    expect(placed.nodes[2]).toBe(kept[1]);
    const set = placed.nodes.filter(item => item.id.startsWith('m'));
    expect(places(set).map(([x]) => x)).toEqual([100, 440, 780, 1120, 100, 440, 780, 1120, 100]);
    expect(new Set(places(set).map(([, y]) => y)).size).toBe(3);
    expect(Math.min(...places(set).map(([, y]) => y))).toBeGreaterThan(400);
    expect(overlapping(placed.nodes)).toEqual([]);
  });

  it('keeps clear of a wider node, and of a frame and a note', () => {
    const placed = placeNodes(workflow([
      node('wide', { ui: { width: 900 } }), node('next'), node('frame', { type: 'group' }), node('note', { type: 'note', params: { text: 'long '.repeat(200) } }),
      node('dot', { type: 'reroute' }), node('last'),
    ])).workflow.nodes;
    expect(overlapping(placed)).toEqual([]);
  });

  it('is as tall as the catalogue says when that is handed over, its linked parameters included', () => {
    const meta = {
      id: 'tall', display_name: 'Tall', category: 'qc', return_names: ['out'], return_types: ['FILE'],
      input_types: { required: {}, optional: Object.fromEntries(Array.from({ length: 20 }, (_, i) => [`p${i}`, { type: 'INT', default: 1 }])) },
    } as unknown as NodeMetadata;
    const edges = Array.from({ length: 20 }, (_, i) => ({ id: `e${i}`, from: { node: 'src', output: 'out' }, to: { node: 'a', input: `p${i}` } }));
    const catalog = { tall: meta } as unknown as ObjectInfo;
    const placed = placeNodes(workflow(['a', 'b', 'c', 'd', 'e'].map(id => node(id, { type: 'tall' })), { edges: [...edges, null, { id: 'broken' }] }), catalog).workflow.nodes;
    const height = newNodeSize(placed[0], meta, Array.from({ length: 20 }, (_, i) => `p${i}`)).height;
    expect(height).toBeGreaterThan(newNodeSize(placed[0], meta).height + 60);
    expect(placed[4].position[1]).toBeGreaterThanOrEqual(height);
  });

  it('gets a place inside a subgraph and inside that one\'s, and all are counted together', () => {
    const deep = subgraph('deep', [node('x'), node('y')]);
    const { workflow: placed, placed: count } = placeNodes(workflow([subgraph('s', [node('a', { position: [7, 8] }), deep], { position: [0, 0] })]));
    expect(count).toBe(3);
    const [a, second] = inner(placed.nodes[0]);
    expect(a.position).toEqual([7, 8]);
    expect(second.position[1]).toBeGreaterThan(8);
    expect(places(inner(second))).toEqual([[0, 0], [340, 0]]);
    expect(placed.nodes[0].params.input_ports).toEqual([]);
  });

  it('is told apart by where it stands, not by its id', () => {
    const placed = placeNodes(workflow([node('same', { position: [10, 10] }), node('same'), node('same')])).workflow.nodes;
    expect(new Set(places(placed).map(String)).size).toBe(3);
    expect(placed[0].position).toEqual([10, 10]);
  });

  it('in a ring of links is placed like any other', () => {
    const edges = ['ab', 'bc', 'ca'].map(([from, to]) => ({ id: from, from: { node: from, output: 'o' }, to: { node: to, input: 'i' } }));
    expect(places(placeNodes(workflow([node('a'), node('b'), node('c')], { edges })).workflow.nodes)).toEqual([[0, 0], [340, 0], [680, 0]]);
  });
});

describe('a frame without a place', () => {
  it('goes around the nodes in it, once those have theirs, and covers no other node', () => {
    const placed = placeNodes(workflow([
      node('frame', { type: 'group', ui: { title: 'QC' } }), node('in1', { parentId: 'frame' }), node('out1'), node('in2', { parentId: 'frame' }), node('out2'),
    ])).workflow.nodes;
    const [frame, in1, out1, in2, out2] = placed;
    for (const member of [in1, in2]) {
      const [outer, held] = [box(frame), box(member)];
      expect(held.x).toBeGreaterThanOrEqual(outer.x + 30);
      expect(held.y).toBeGreaterThanOrEqual(outer.y + 56);
      expect(held.x + held.width).toBeLessThanOrEqual(outer.x + outer.width - 30);
      expect(held.y + held.height).toBeLessThanOrEqual(outer.y + outer.height - 30);
      expect(member.parentId).toBe('frame');
    }
    expect(frame.ui?.title).toBe('QC');
    expect(overlapping([frame, out1, out2], 0)).toEqual([]);
    expect(overlapping([in1, in2, out1, out2])).toEqual([]);
  });

  it('beside another one does not touch it', () => {
    const placed = placeNodes(workflow([
      node('f1', { type: 'group' }), node('f2', { type: 'group' }), node('a', { parentId: 'f1' }), node('b', { parentId: 'f2' }), node('c'),
    ])).workflow.nodes;
    expect(overlapping(placed.filter(item => item.type === 'group' || item.id === 'c'), 0)).toEqual([]);
  });

  it('goes around nodes that have a place, and an empty one or one that names itself stands in a row', () => {
    const placed = placeNodes(workflow([
      node('f', { type: 'group' }), node('a', { position: [500, 500], parentId: 'f' }), node('empty', { type: 'group' }),
      node('x', { type: 'group', parentId: 'y' }), node('y', { type: 'group', parentId: 'x' }),
    ])).workflow.nodes;
    expect(placed[0].position).toEqual([470, 444]);
    expect(placed.every(item => isFinitePlace(item.position))).toBe(true);
    expect(overlapping([placed[1], placed[2], placed[3], placed[4]], 0)).toEqual([]);
  });
});

describe('whatever a file holds', () => {
  it('gives finite places beside sizes and places that are no measure', () => {
    const placed = placeNodes(workflow([
      node('odd', { position: [0, 0], ui: { width: 'wide', height: { px: 3 } } }), node('far', { position: [1e308, 1e308] }),
      node('huge', { position: [0, 0], ui: { height: 1.7e308 } }), node('text', { ui: { height: '300' } }), node('minus', { ui: { height: -5, width: 1e300 } }),
      node('f', { type: 'group' }), node('m1', { position: [-1.7e308, 0], parentId: 'f' }), node('m2', { parentId: 'f' }),
    ])).workflow.nodes;
    expect(placed.every(item => isFinitePlace(item.position))).toBe(true);
    expect(placed[1].position).toEqual([1e308, 1e308]);
    expect(Math.max(...placed.filter(item => item.id !== 'far').map(item => item.position[1]))).toBeLessThan(5000);
    expect(Number.isFinite(placed[5].ui?.width)).toBe(true);
  });

  it('starts at 0, 0 when the only place there is lies beyond measure', () => {
    expect(placeNodes(workflow([node('far', { position: [1e12, 0] }), node('a')])).workflow.nodes[1].position).toEqual([0, 0]);
  });

  it('reads the links with the catalogue past a node without an id and links without an end', () => {
    const nameless = { type: 'note', params: {} };
    const nodes = [nameless, node('a', { position: [0, 0] }), node('b')];
    const edges = [null, { id: 'broken' }, { id: 'empty', from: {}, to: {} }];
    const content = workflow([...nodes, subgraph('s', [], { params: { workflow: { nodes, edges } } })], { edges });
    const { workflow: placed, placed: count } = placeNodes(content, {});
    expect(count).toBe(5);
    expect([...placed.nodes, ...inner(placed.nodes[3])].every(item => isFinitePlace(item.position))).toBe(true);
  });

  it('lets entries pass that are no node, and a workflow without lists', () => {
    const nodes = [null, 'text', 5, node('a')];
    const placed = placeNodes(workflow(nodes, { edges: undefined })).workflow.nodes;
    expect(placed.slice(0, 3)).toEqual([null, 'text', 5]);
    expect(placed[3].position).toEqual([0, 0]);
    for (const broken of [workflow([], { }), { nodes: 'none' }, { nodes: undefined }, {}]) {
      expect(placeNodes(broken as unknown as Workflow).workflow).toBe(broken);
    }
    const odd = workflow([subgraph('s', [], { position: [0, 0], params: null }), subgraph('t', [], { position: [0, 0], params: { workflow: 'none' } })]);
    expect(placeNodes(odd).workflow).toBe(odd);
    // A type named like a property every object has, looked up in the catalogue.
    expect(placeNodes(workflow([node('a', { type: 'constructor', params: null })]), {}).workflow.nodes[0].position).toEqual([0, 0]);
  });
});

describe('a workflow in which every node has a place', () => {
  it('comes back as the same object, and so does one that was given places', () => {
    const complete = workflow([node('a', { position: [0, 0] }), subgraph('s', [node('b', { position: [1, 1] })], { position: [400, 0] })]);
    expect(placeNodes(complete)).toEqual({ workflow: complete, placed: 0 });
    expect(placeNodes(complete).workflow).toBe(complete);
    expect(normalizeWorkflow(complete)).toBe(complete);

    const once = normalizeWorkflow(workflow([node('a'), subgraph('s', [node('b')]), node('f', { type: 'group' }), node('m', { parentId: 'f' })]));
    expect(normalizeWorkflow(once)).toBe(once);
    // Also when it was written and read since, where nothing is remembered.
    const read = JSON.parse(JSON.stringify(once)) as Workflow;
    expect(placeNodes(read).workflow).toBe(read);
  });

  it('is done in a moment for 3,000 nodes without one', () => {
    const nodes = Array.from({ length: 3000 }, (_, at) => node(`n${at}`, at % 10 === 0 ? { type: 'group' } : { parentId: `n${at - (at % 10)}` }));
    const started = performance.now();
    const { placed, workflow: result } = placeNodes(workflow(nodes));
    expect(performance.now() - started).toBeLessThan(200);
    expect(placed).toBe(3000);
    expect(result.nodes.every(item => isFinitePlace(item.position))).toBe(true);
  });
});

describe('the shape every tab holds', () => {
  const density = getSetting('bionodulo.canvas.paramDensity');
  afterEach(() => setSetting('bionodulo.canvas.paramDensity', density));

  it('gives places that depend on the content alone', () => {
    const info = { id: 'fastqc', input_types: { required: {}, optional: Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`p${i}`, { type: 'INT' }])) } };
    const content = (more = {}) => workflow([node('a', { position: [0, 0], ...more }), ...['b', 'c', 'd', 'e', 'f'].map(id => node(id, more))]);
    setSetting('bionodulo.canvas.paramDensity', 'compact');
    const compact = places(normalizeWorkflow(content()).nodes);
    setSetting('bionodulo.canvas.paramDensity', 'all');
    expect(places(normalizeWorkflow(content()).nodes)).toEqual(compact);
    expect(places(normalizeWorkflow(content({ node_info: info })).nodes)).toEqual(compact);
  });

  it('gives places before the groups of an older build become frames, which read them', () => {
    const placed = normalizeWorkflow(workflow([node('a'), node('b', { position: [600, 300] })], {
      groups: [{ id: 'g', name: 'QC', position: [600, 300], width: 320, height: 200, node_ids: ['a', 'b'] }],
    }));
    const frame = placed.nodes.find(item => item.type === 'group')!;
    expect(placed.nodes.every(item => isFinitePlace(item.position))).toBe(true);
    expect(placed.nodes.filter(item => item.parentId === frame.id).map(item => item.id)).toEqual(['a', 'b']);
  });
});

describe('a tab that was stored with a node without a place', () => {
  const store = getDefaultStore();
  beforeEach(() => {
    localStorage.clear();
    Object.values(website).forEach(mock => mock.mockReset());
    store.set(cloudConfigAtom, null);
  });
  afterEach(() => { store.set(cloudConfigAtom, null); vi.useRealTimers(); });

  it('of the local editor comes back with one, and nothing in it counts as unsaved', () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
      version: 1, activeIndex: 0, workflows: [workflow([node('a'), subgraph('s', [node('b', { position: [5] })], { position: [400, 0] })])],
    }));
    const { result } = renderHook(() => useWorkflow());
    const [a, s] = result.current.activeWorkflow.nodes;
    expect(isFinitePlace(a.position)).toBe(true);
    expect(isFinitePlace(inner(s)[0].position)).toBe(true);
    expect(result.current.dirtyIds.size).toBe(0);
  });

  it('of a cloud account comes back with one, and no save is sent for it', async () => {
    const row = {
      id: 'row', name: 'Cloud', description: null, updatedAt: '2026-11-26T10:00:00.000Z',
      definition: { version: '2.0', app: 'bionodulo', nodes: [node('a'), node('b', { position: ['x', 1] })], edges: [], outputs: {}, parameters: [] },
    } as unknown as WorkflowRow;
    website.listCloudWorkflows.mockResolvedValue([{ id: 'row', name: 'Cloud', description: null }]);
    website.getCloudWorkflow.mockImplementation(async () => rowToWorkflow(structuredClone(row)));
    writeOpenWorkflows(['row'], 'user-a.team-a', 'row');
    store.set(cloudConfigAtom, {
      editorMode: true, accountUrl: null, clerkPublishableKey: null, oauth: null,
      user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
    } as never);
    const { result } = renderHook(() => useWorkflow());
    await waitFor(() => expect(result.current.activeWorkflow.id).toBe('row'));
    expect(result.current.activeWorkflow.nodes.every(item => isFinitePlace(item.position))).toBe(true);
    expect(result.current.dirtyIds.size).toBe(0);
    // Longer than an edit waits before it is saved.
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 2500); }); });
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
  });
});
