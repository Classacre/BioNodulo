import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import type { Node as RFNode } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it } from 'vitest';
import {
  addNodesToActiveWorkflow, createNodeFromMeta, requestNodeSelection, useNodeSelectionRequest,
} from '../features/canvasInput/createNode';
import { checkGraph } from '../features/issues/graphChecks';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { setCanvasPlacementReader, type CanvasPlacementReader } from '../state/canvasViewport';
import { enterSubgraphAtom, resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, Workflow } from '../types';
import { newNodeSize } from '../features/canvasInput/placement';
import { placementOverlaps, type PlacementRect } from '../utils/snippetPlacement';

const trim = {
  id: 'trim', display_name: 'Trim', category: 'trimming',
  input_types: {
    required: { reads: { type: 'FASTQ' }, quality: { type: 'INT', default: 20 } },
    optional: { adapter: { type: 'STRING', default: 'AGATCG' } },
  },
  return_names: ['trimmed'], return_types: ['FASTQ'],
} as unknown as NodeMetadata;

function canvas(occupied: PlacementRect[] = [], grid: number | null = null): CanvasPlacementReader {
  return {
    visibleRect: () => ({ x: 0, y: 0, width: 1600, height: 1000 }),
    occupiedRects: () => occupied,
    snapGrid: () => grid,
  };
}

afterEach(() => {
  setCanvasPlacementReader(null);
  requestNodeSelection([]);
  getDefaultStore().set(resetSubgraphNavAtom);
});

describe('createNodeFromMeta', () => {
  it('makes the node with its defaults, the options over them, and an id of its type', () => {
    const node = createNodeFromMeta(trim, { position: { x: 40, y: 60 }, title: 'Trim reads', params: { quality: 30 } });

    expect(node).toMatchObject({
      type: 'trim', position: [40, 60], node_info: trim, ui: { title: 'Trim reads' },
      params: { reads: '', quality: 30, adapter: 'AGATCG' },
    });
    expect(node.id).toMatch(/^trim_[0-9a-z]{8}$/);
    expect(createNodeFromMeta(trim).id).not.toBe(createNodeFromMeta(trim).id);
    expect(createNodeFromMeta(trim).ui).toEqual({ title: 'Trim' });
  });

  it('leaves a required number without a default open, so that the check names it', () => {
    const search = {
      id: 'search', display_name: 'Search', category: 'proteomics',
      input_types: {
        required: {
          tolerance: { type: 'FLOAT', min: 0 }, length: { type: 'INT', min: 1 }, missed: { type: 'INT', default: 0 }, name: { type: 'STRING' },
        },
        optional: { charge: { type: 'INT' } },
      },
    } as unknown as NodeMetadata;
    const node = createNodeFromMeta(search);
    expect(node.params).toEqual({ missed: 0, name: '' });
    const named = (params: Record<string, unknown>) => (
      checkGraph({ nodes: [{ ...node, params }], edges: [] }, { search }).map(({ input, severity }) => [input, severity]));
    expect(named(node.params)).toEqual([['tolerance', 'blocker'], ['length', 'blocker'], ['name', 'warning']]);
    // A 0 somebody typed is a value.
    expect(named({ ...node.params, tolerance: 0, length: 5, name: 'x' })).toEqual([]);
  });

  it('leaves a required choice without a default open, so that the check names it', () => {
    const download = {
      id: 'download', display_name: 'Download', category: 'typing',
      input_types: {
        required: {
          species: { type: 'STRING', options: ['1', '2'], option_labels: { 1: 'Streptococcus pyogenes', 2: 'Acinetobacter baumannii' } },
          layout: { type: 'STRING', options: ['SE', 'PE'], default: 'PE' }, phred: { type: 'INT', options: [33, 64] },
        },
        optional: { mode: { type: 'STRING', options: ['a', 'b'] } },
      },
    } as unknown as NodeMetadata;
    const node = createNodeFromMeta(download);
    expect(node.params).toEqual({ layout: 'PE' });
    const named = (params: Record<string, unknown>) => (
      checkGraph({ nodes: [{ ...node, params }], edges: [] }, { download }).map(({ input, severity, message }) => [input, severity, message.key]));
    expect(named(node.params)).toEqual([['species', 'blocker', 'issues.set'], ['phred', 'blocker', 'issues.set']]);
    expect(named({ ...node.params, species: '2', phred: 33 })).toEqual([]);
  });

  it('puts a node asked for nowhere in particular in the middle of the visible canvas', () => {
    setCanvasPlacementReader(canvas());
    const node = createNodeFromMeta(trim);
    const { width } = newNodeSize(node, trim);

    expect(node.position[0] + width / 2).toBe(800);
    expect(node.position[1]).toBeLessThan(500);
    expect(node.position[1]).toBeGreaterThanOrEqual(500 - 80);
  });

  it('moves a node off the nodes already there, and snaps it to the grid', () => {
    const occupied: PlacementRect[] = [];
    setCanvasPlacementReader(canvas(occupied, 10));
    const placed = Array.from({ length: 3 }, () => {
      const node = createNodeFromMeta(trim, { position: { x: 203, y: 98 } });
      const rect = { x: node.position[0], y: node.position[1], ...newNodeSize(node, trim) };
      occupied.push(rect);
      return rect;
    });

    expect(placed[0]).toMatchObject({ x: 200, y: 100 });
    for (const rect of placed) expect([rect.x % 10, rect.y % 10]).toEqual([0, 0]);
    expect(placementOverlaps(placed[0], placed[1])).toBe(false);
    expect(placementOverlaps(placed[1], placed[2])).toBe(false);
    expect(placementOverlaps(placed[0], placed[2])).toBe(false);
  });
});

describe('a new node and the overlays of the view', () => {
  // Where the second of three adds at the middle of the view would go.
  const minimap = { x: 960, y: 400, width: 150, height: 160 };
  const reader = (occupied: PlacementRect[]): CanvasPlacementReader => ({ ...canvas(occupied), overlayRects: () => [minimap] });

  it('put where there is room, keeps clear of the minimap', () => {
    const occupied: PlacementRect[] = [];
    setCanvasPlacementReader(reader(occupied));
    for (let add = 0; add < 3; add += 1) {
      const node = createNodeFromMeta(trim);
      const rect = { x: node.position[0], y: node.position[1], ...newNodeSize(node, trim) };
      expect(placementOverlaps(rect, minimap, 0), JSON.stringify(rect)).toBe(false);
      occupied.push(rect);
    }
  });

  const placed = (node: ReturnType<typeof createNodeFromMeta>) => ({ x: node.position[0], y: node.position[1], ...newNodeSize(node, trim) });
  const inView = (rect: PlacementRect) => rect.x >= 0 && rect.y >= 0 && rect.x + rect.width <= 1600 && rect.y + rect.height <= 1000;

  it('asked for at a point beside the minimap, it moves just clear of it', () => {
    setCanvasPlacementReader(reader([]));
    const rect = placed(createNodeFromMeta(trim, { position: { x: 900, y: 420 } }));
    expect(placementOverlaps(rect, minimap, 8), JSON.stringify(rect)).toBe(false);
    expect(placementOverlaps(rect, minimap, 9), 'no further than it must').toBe(true);
    expect(inView(rect)).toBe(true);
  });

  it('asked for at a point near the right edge, it moves in to lie whole in the view', () => {
    setCanvasPlacementReader(reader([]));
    const rect = placed(createNodeFromMeta(trim, { position: { x: 1550, y: 100 } }));
    expect(rect).toMatchObject({ x: 1600 - 8 - rect.width, y: 100 });
    expect(inView(rect)).toBe(true);
  });
});

describe('selecting a new node', () => {
  const rfNode = (id: string, selected = false): RFNode => ({ id, position: { x: 0, y: 0 }, data: {}, selected });

  function useCanvasNodes(initial: RFNode[]) {
    const [nodes, setNodes] = useState(initial);
    useNodeSelectionRequest(nodes, setNodes);
    return { nodes, setNodes };
  }

  it('makes it the only selected node once the canvas shows it', () => {
    const { result } = renderHook(() => useCanvasNodes([rfNode('old', true), rfNode('other')]));
    let made = '';
    act(() => { made = createNodeFromMeta(trim, { select: true }).id; });
    // Not on the canvas yet: nothing changes.
    expect(result.current.nodes.map(node => node.selected)).toEqual([true, false]);

    act(() => result.current.setNodes(nodes => [...nodes, rfNode(made)]));
    expect(result.current.nodes.map(node => [node.id, node.selected])).toEqual([['old', false], ['other', false], [made, true]]);

    // The request is used up: selecting something else afterwards sticks.
    act(() => result.current.setNodes(nodes => nodes.map(node => ({ ...node, selected: node.id === 'other' }))));
    expect(result.current.nodes.filter(node => node.selected).map(node => node.id)).toEqual(['other']);
  });

  it('leaves the selection alone for a node made without asking', () => {
    const { result } = renderHook(() => useCanvasNodes([rfNode('old', true)]));
    let made = '';
    act(() => { made = createNodeFromMeta(trim).id; });
    act(() => result.current.setNodes(nodes => [...nodes, rfNode(made)]));

    expect(result.current.nodes.map(node => node.selected)).toEqual([true, false]);
  });
});

describe('addNodesToActiveWorkflow', () => {
  function graph(): Workflow {
    return {
      id: 'wf', name: 'Adds', app: 'bionodulo', version: '2.0', outputs: {},
      nodes: [{ id: 'reads', type: 'input_fastq', position: [0, 0], params: {} }],
      edges: [],
    };
  }

  it('adds the nodes and their edges as one undo step', () => {
    const { result } = renderHook(() => {
      const [workflow, setWorkflow] = useState(graph);
      const history = useOwnedWorkflowHistory({
        owner: 'owner', documentId: 'wf', workflow, getViewport: () => undefined,
        apply: patch => setWorkflow(current => ({ ...current, ...patch })),
      });
      return { workflow, history };
    });
    const node = createNodeFromMeta(trim, { position: { x: 400, y: 0 } });
    const edge = { id: 'e1', from: { node: 'reads', output: 'reads' }, to: { node: node.id, input: 'reads' } };

    act(() => {
      const added = addNodesToActiveWorkflow({
        activeWorkflowRef: { current: result.current.workflow },
        commitHistoryPatch: result.current.history.commitPatch,
      }, [node], [edge]);
      expect(added).toBe(true);
    });
    expect(result.current.workflow.nodes.map(n => n.id)).toEqual(['reads', node.id]);
    expect(result.current.workflow.edges).toEqual([edge]);

    act(() => result.current.history.undo());
    expect(result.current.workflow.nodes.map(n => n.id)).toEqual(['reads']);
    expect(result.current.workflow.edges).toEqual([]);
  });

  it('adds to the subgraph on screen, in the frame of that level, and selects the node by its name there', () => {
    const inner: Workflow['nodes'] = [
      { id: 'frame', type: 'group', position: [0, 0], params: {}, ui: { title: 'Inside', width: 900, height: 700 } },
      { id: 'step', type: 'input_fastq', position: [40, 60], params: {} },
    ];
    const workflow: Workflow = {
      ...graph(),
      nodes: [...graph().nodes, { id: 'sub', type: 'subgraph', position: [600, 0], params: { workflow: { nodes: inner, edges: [] } } }],
    };
    getDefaultStore().set(enterSubgraphAtom, { owner: 'wf', level: { nodeId: 'sub', title: 'Sub' } });
    const { result } = renderHook(() => {
      const [nodes, setNodes] = useState<RFNode[]>([]);
      useNodeSelectionRequest(nodes, setNodes);
      return { nodes, setNodes };
    });
    let committed: Partial<Workflow> = {};
    const node = createNodeFromMeta(trim, { position: { x: 300, y: 300 }, select: true });

    act(() => {
      expect(addNodesToActiveWorkflow({
        activeWorkflowRef: { current: workflow }, commitHistoryPatch: patch => { committed = patch; return true; },
      }, [node])).toBe(true);
    });

    // The top level is as it was; the node is inside the subgraph, in its frame.
    expect(committed.nodes!.map(n => n.id)).toEqual(['reads', 'sub']);
    const level = (committed.nodes![1].params.workflow as Workflow).nodes;
    expect(level.map(n => [n.id, n.parentId])).toEqual([['frame', undefined], ['step', undefined], [node.id, 'frame']]);
    act(() => result.current.setNodes([{ id: `sub.${node.id}`, position: { x: 0, y: 0 }, data: {} }]));
    expect(result.current.nodes.map(n => n.selected)).toEqual([true]);
  });

  it('adds to the top level when the subgraph that was open is gone', () => {
    getDefaultStore().set(enterSubgraphAtom, { owner: 'wf', level: { nodeId: 'removed', title: 'Gone' } });
    let committed: Partial<Workflow> = {};
    const node = createNodeFromMeta(trim, { position: { x: 300, y: 300 } });
    addNodesToActiveWorkflow({ activeWorkflowRef: { current: graph() }, commitHistoryPatch: patch => { committed = patch; return true; } }, [node]);
    expect(committed.nodes!.map(n => n.id)).toEqual(['reads', node.id]);
  });

  it('reports a document that is no longer open', () => {
    const added = addNodesToActiveWorkflow({
      activeWorkflowRef: { current: graph() }, commitHistoryPatch: () => false,
    }, [createNodeFromMeta(trim)]);

    expect(added).toBe(false);
  });

  it('drops the selection request of a refused add, so a later add selects nothing it did not ask for', () => {
    const { result } = renderHook(() => {
      const [nodes, setNodes] = useState<RFNode[]>([{ id: 'old', position: { x: 0, y: 0 }, data: {}, selected: true }]);
      useNodeSelectionRequest(nodes, setNodes);
      return { nodes, setNodes };
    });
    const refused = createNodeFromMeta(trim, { select: true });
    act(() => {
      expect(addNodesToActiveWorkflow({ activeWorkflowRef: { current: graph() }, commitHistoryPatch: () => false }, [refused]))
        .toBe(false);
    });

    // Another route adds a node without asking to select it, and the canvas
    // later shows a node with the refused node's id (the same node added again).
    const later = createNodeFromMeta(trim);
    act(() => result.current.setNodes(nodes => [
      ...nodes,
      { id: later.id, position: { x: 0, y: 0 }, data: {} },
      { id: refused.id, position: { x: 0, y: 0 }, data: {} },
    ]));

    expect(result.current.nodes.filter(node => node.selected).map(node => node.id)).toEqual(['old']);
  });

  it('keeps the request of a later add when an earlier add is refused afterwards', () => {
    const { result } = renderHook(() => {
      const [nodes, setNodes] = useState<RFNode[]>([]);
      useNodeSelectionRequest(nodes, setNodes);
      return { nodes, setNodes };
    });
    const refused = createNodeFromMeta(trim);
    const wanted = createNodeFromMeta(trim, { select: true });
    act(() => {
      addNodesToActiveWorkflow({ activeWorkflowRef: { current: graph() }, commitHistoryPatch: () => false }, [refused]);
    });
    act(() => result.current.setNodes([{ id: wanted.id, position: { x: 0, y: 0 }, data: {} }]));

    expect(result.current.nodes.map(node => [node.id, node.selected])).toEqual([[wanted.id, true]]);
  });
});
