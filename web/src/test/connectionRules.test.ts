import { renderHook } from '@testing-library/react';
import type { FinalConnectionState } from '@xyflow/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { explainRefusal, REFUSAL_TOAST_ID, type LinkGraph } from '../components/canvas/connectionRules';
import { useConnections } from '../components/canvas/hooks/useConnections';
import type { SubgraphView } from '../components/canvas/hooks/useSubgraphView';
import { adjacencyOf } from '../components/canvas/model/connections';
import { dismissAllNotifications, getNotificationsSnapshot, toast } from '../state/notifications';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';

const link = (id: string, from: string, to: string, output = 'out', input = 'in'): WorkflowEdge => ({
  id, from: { node: from, output }, to: { node: to, input },
});

describe('why a link is refused', () => {
  // a -> b -> c
  const graph: LinkGraph = { adjacency: adjacencyOf([link('ab', 'a', 'b'), link('bc', 'b', 'c')]) };

  it('refuses a link that would close a loop, drawn from either end', () => {
    expect(explainRefusal({ fromNode: 'c', fromType: 'source', toNode: 'a', toType: 'target' }, graph)).toBe('loop');
    expect(explainRefusal({ fromNode: 'a', fromType: 'target', toNode: 'c', toType: 'source' }, graph)).toBe('loop');
  });

  it('refuses an output to an output and an input to an input', () => {
    expect(explainRefusal({ fromNode: 'a', fromType: 'source', toNode: 'c', toType: 'source' }, graph)).toBe('same-direction');
    expect(explainRefusal({ fromNode: 'a', fromType: 'target', toNode: 'c', toType: 'target' }, graph)).toBe('same-direction');
  });

  it('refuses a link from a node to itself', () => {
    expect(explainRefusal({ fromNode: 'b', fromType: 'source', toNode: 'b', toType: 'target' }, graph)).toBe('self');
  });

  it('refuses a wire straight from a subgraph\'s inputs to its outputs', () => {
    const inside: LinkGraph = { ...graph, boundary: { inputs: 'sub.in', outputs: 'sub.out' } };
    expect(explainRefusal({ fromNode: 'sub.in', fromType: 'source', toNode: 'sub.out', toType: 'target' }, inside)).toBe('boundary');
    expect(explainRefusal({ fromNode: 'sub.in', fromType: 'source', toNode: 'a', toType: 'target' }, inside)).toBeNull();
  });

  it('lets any other link through, along the flow or across it', () => {
    expect(explainRefusal({ fromNode: 'a', fromType: 'source', toNode: 'c', toType: 'target' }, graph)).toBeNull();
    expect(explainRefusal({ fromNode: 'x', fromType: 'source', toNode: 'a', toType: 'target' }, graph)).toBeNull();
  });
});

const tool = (id: string, name: string): NodeMetadata => ({
  id, display_name: name, category: 'test',
  input_types: { required: { reads: { type: 'FASTQ' } } },
  return_names: ['reads'], return_types: ['FASTQ'],
});

describe('a link let go of where it is refused', () => {
  const objectInfo: ObjectInfo = { trim: tool('trim', 'Trim'), align: tool('align', 'Align') };
  let nodes: WorkflowNode[];
  let edges: WorkflowEdge[];
  let emitEdges: ReturnType<typeof vi.fn>;
  let onPushHistory: ReturnType<typeof vi.fn>;
  let hit: Element | null;

  function view(): SubgraphView {
    return {
      stack: [], path: [], nodes, edges,
      refs: { root: { current: { nodes, edges } }, nodes: { current: nodes }, edges: { current: edges }, path: { current: [] } },
      emitView: vi.fn(), emitNodes: vi.fn(), emitEdges, emitRoot: vi.fn(),
      enterSubgraphNode: vi.fn(), jumpToNavDepth: vi.fn(), convertSelection: vi.fn(), unpackSubgraphNode: vi.fn(),
    };
  }

  function hook() {
    const types = new Map(nodes.flatMap(node => [[`${node.id}:reads`, 'FASTQ']]));
    return renderHook(() => useConnections({
      view: view(), objectInfo, outTypeByNodeOutput: types, inTypeByNodeInput: types,
      screenToFlow: point => point, onPushHistory,
    })).result.current;
  }

  /** The end of a drag from `from`'s port of type `fromType`, over `to`'s port of type `toType` (or no port). */
  function release(from: string, fromType: 'source' | 'target', to?: { node: string; type: 'source' | 'target' }): FinalConnectionState {
    return {
      isValid: false, from: { x: 0, y: 0 }, pointer: { x: 0, y: 0 }, fromPosition: 'right', to: null, toPosition: null,
      fromNode: { id: from }, fromHandle: { id: 'reads', nodeId: from, type: fromType, position: 'right', x: 0, y: 0, width: 10, height: 10 },
      toNode: to ? { id: to.node } : null,
      toHandle: to ? { id: 'reads', nodeId: to.node, type: to.type, position: 'left', x: 0, y: 0, width: 10, height: 10 } : null,
    } as unknown as FinalConnectionState;
  }

  function onBodyOf(id: string): Element {
    const element = document.createElement('div');
    element.className = 'react-flow__node react-flow__node-bio';
    element.dataset.id = id;
    const body = document.createElement('div');
    element.append(body);
    return body;
  }

  const refusals = () => getNotificationsSnapshot().filter(note => note.id === REFUSAL_TOAST_ID).map(note => note.title);

  beforeEach(() => {
    // Reads -> Trim -> Align
    nodes = [
      { id: 'src', type: 'trim', position: [0, 0], params: {}, ui: { title: 'Reads' } },
      { id: 'trim', type: 'trim', position: [300, 0], params: {} },
      { id: 'align', type: 'align', position: [600, 0], params: {} },
    ];
    edges = [
      { id: 'e1', from: { node: 'src', output: 'reads' }, to: { node: 'trim', input: 'reads' } },
      { id: 'e2', from: { node: 'trim', output: 'reads' }, to: { node: 'align', input: 'reads' } },
    ];
    emitEdges = vi.fn(next => { edges = next; });
    onPushHistory = vi.fn();
    hit = null;
    document.elementFromPoint = () => hit;
    dismissAllNotifications();
  });
  afterEach(() => {
    dismissAllNotifications();
    vi.restoreAllMocks();
  });

  it('on a port that would close a loop, names the loop', () => {
    hook().onConnectEnd(new MouseEvent('mouseup'), release('align', 'source', { node: 'src', type: 'target' }));

    expect(refusals()).toEqual(['That would create a loop: Reads already feeds Align.']);
    expect(emitEdges).not.toHaveBeenCalled();
  });

  it('on a node\'s body where the link would close a loop, says the same', () => {
    hit = onBodyOf('src');
    hook().onConnectEnd(new MouseEvent('mouseup'), release('align', 'source'));

    expect(refusals()).toEqual(['That would create a loop: Reads already feeds Align.']);
    expect(emitEdges).not.toHaveBeenCalled();
  });

  it('on a port of the same direction, asks for an output to an input', () => {
    hook().onConnectEnd(new MouseEvent('mouseup'), release('src', 'source', { node: 'align', type: 'source' }));

    expect(refusals()).toEqual(['Connect an output to an input.']);
  });

  it('on another port of its own node, or on its own body, says a node cannot feed itself', () => {
    const handlers = hook();
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('trim', 'source', { node: 'trim', type: 'target' }));
    expect(refusals()).toEqual(['A node cannot feed itself.']);

    dismissAllNotifications();
    hit = onBodyOf('trim');
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('trim', 'source'));
    expect(refusals()).toEqual(['A node cannot feed itself.']);
    expect(emitEdges).not.toHaveBeenCalled();
  });

  it('shows one refusal at a time', () => {
    const handlers = hook();
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('src', 'source', { node: 'align', type: 'source' }));
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('align', 'source', { node: 'src', type: 'target' }));

    expect(refusals()).toEqual(['That would create a loop: Reads already feeds Align.']);
  });

  it('tells React Flow a looping, self or straight-through link is not valid while it is drawn', () => {
    const { isValidConnection } = hook();
    expect(isValidConnection({ source: 'align', target: 'src', sourceHandle: 'reads', targetHandle: 'reads' })).toBe(false);
    expect(isValidConnection({ source: 'trim', target: 'trim', sourceHandle: 'reads', targetHandle: 'reads' })).toBe(false);
    expect(isValidConnection({ source: 'src', target: 'align', sourceHandle: 'reads', targetHandle: 'reads' })).toBe(true);
  });

  it('keeps a link end that was moved onto a port that refuses it, and says why', () => {
    const handlers = hook();
    handlers.onReconnectStart();
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('align', 'source', { node: 'src', type: 'target' }));
    handlers.onReconnectEnd(new MouseEvent('mouseup'), { id: 'e2', source: 'trim', target: 'align' });

    expect(refusals()).toEqual(['That would create a loop: Reads already feeds Align.']);
    expect(emitEdges).not.toHaveBeenCalled();
  });

  it('still removes a link end let go of in empty canvas', () => {
    const handlers = hook();
    handlers.onReconnectStart();
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('trim', 'source'));
    handlers.onReconnectEnd(new MouseEvent('mouseup'), { id: 'e2', source: 'trim', target: 'align' });

    expect(edges.map(edge => edge.id)).toEqual(['e1']);
  });
});

describe('a link that takes over an input', () => {
  const objectInfo: ObjectInfo = { trim: tool('trim', 'Trim') };
  let edges: WorkflowEdge[];
  let emitEdges: ReturnType<typeof vi.fn>;
  const nodes: WorkflowNode[] = [
    { id: 'first', type: 'trim', position: [0, 0], params: {}, ui: { title: 'First reads' } },
    { id: 'second', type: 'trim', position: [0, 200], params: {}, ui: { title: 'Second reads' } },
    { id: 'trim', type: 'trim', position: [300, 0], params: {} },
  ];

  function hook() {
    const view: SubgraphView = {
      stack: [], path: [], nodes, edges,
      refs: { root: { current: { nodes, edges } }, nodes: { current: nodes }, edges: { get current() { return edges; } }, path: { current: [] } },
      emitView: vi.fn(), emitNodes: vi.fn(), emitEdges, emitRoot: vi.fn(),
      enterSubgraphNode: vi.fn(), jumpToNavDepth: vi.fn(), convertSelection: vi.fn(), unpackSubgraphNode: vi.fn(),
    } as SubgraphView;
    const types = new Map(nodes.map(node => [`${node.id}:reads`, 'FASTQ']));
    return renderHook(() => useConnections({
      view, objectInfo, outTypeByNodeOutput: types, inTypeByNodeInput: types, screenToFlow: point => point, onPushHistory: vi.fn(),
    })).result.current;
  }

  beforeEach(() => {
    edges = [{ id: 'held', from: { node: 'first', output: 'reads' }, to: { node: 'trim', input: 'reads' } }];
    emitEdges = vi.fn(next => { edges = next; });
    dismissAllNotifications();
  });
  afterEach(() => {
    dismissAllNotifications();
    vi.restoreAllMocks();
  });

  it('names the link it replaced, and Undo gives the input its old link back', () => {
    const info = vi.spyOn(toast, 'info');
    hook().onConnect({ source: 'second', sourceHandle: 'reads', target: 'trim', targetHandle: 'reads' });

    expect(edges.map(edge => edge.from.node)).toEqual(['second']);
    expect(info).toHaveBeenCalledWith('Replaced the link from First reads (reads)', expect.anything());
    const undo = getNotificationsSnapshot().find(note => note.id === 'connection-replaced')!.actions[0];
    expect(undo.label).toBe('Undo');

    undo.onClick('connection-replaced');
    expect(edges).toEqual([{ id: 'held', from: { node: 'first', output: 'reads' }, to: { node: 'trim', input: 'reads' } }]);
    // Clicked again, or after the link changed, it does nothing.
    undo.onClick('connection-replaced');
    expect(edges.map(edge => edge.id)).toEqual(['held']);
  });

  it('says nothing when the input was free or the same link was drawn again', () => {
    const info = vi.spyOn(toast, 'info');
    const handlers = hook();
    handlers.onConnect({ source: 'first', sourceHandle: 'reads', target: 'trim', targetHandle: 'reads' });
    edges = [];
    handlers.onConnect({ source: 'second', sourceHandle: 'reads', target: 'trim', targetHandle: 'reads' });

    expect(info).not.toHaveBeenCalled();
  });
});
