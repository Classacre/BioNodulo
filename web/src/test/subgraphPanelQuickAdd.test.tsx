// A link drawn from a boundary panel inside a subgraph and let go of off any
// port: in empty canvas it opens Quick Add and the chosen node is wired to that
// port of the host node, on a node's body it goes to the first port that fits.
// The inner workflow never holds a link to a panel: the port list is the wire.
import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { getDefaultStore } from 'jotai';
import { createRef } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useConnections } from '../components/canvas/hooks/useConnections';
import type { Graph, SubgraphView } from '../components/canvas/hooks/useSubgraphView';
import type { DanglingLink } from '../features/canvasInput/connectNewNode';
import { closeQuickAdd, openQuickAdd, quickAddAtom } from '../features/canvasInput/quickAdd';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
import {
  ADD_PORT_HANDLE, IO_INPUTS_TYPE, IO_OUTPUTS_TYPE, deriveView, getInnerWorkflow, getSubgraphPorts,
} from '../utils/subgraphView';
import { CanvasHarness, measureCanvasInTests, trimInfo, trimNode, type HarnessHandle } from './helpers/canvasHarness';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const store = getDefaultStore();
const INPUTS = `sub1.${IO_INPUTS_TYPE}`;
const OUTPUTS = `sub1.${IO_OUTPUTS_TYPE}`;

/** A subgraph with a trim node inside, its reads and its result led out to ports. */
function host(inputPorts?: unknown[]): WorkflowNode {
  return {
    id: 'sub1', type: 'subgraph', position: [400, 0], ui: { title: 'Cleaning' },
    params: {
      workflow: { nodes: [trimNode('inner', 0, 0)], edges: [] },
      input_ports: inputPorts ?? [{ name: 'in1', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'reads' }],
      output_ports: [{ name: 'out1', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'trimmed' }],
    },
  };
}
const outerLink = (input: string): WorkflowEdge => (
  { id: 'outer', from: { node: 'outside', output: 'trimmed' }, to: { node: 'sub1', input } });

/** Trim with reads that take several links. */
const gathering: ObjectInfo = {
  trim: { ...trimInfo.trim, input_types: { required: { reads: { type: 'FASTQ', multiple: true } } } },
};

const link = (nodeId: string, handleId: string, dataType: string): DanglingLink => (
  { nodeId, handleId, handleType: nodeId === INPUTS ? 'source' : 'target', dataType });

beforeAll(() => loadNodeSearches());
beforeEach(async () => {
  await setLanguage('en');
  store.set(resetSubgraphNavAtom);
});
afterEach(() => {
  act(() => { closeQuickAdd(); dismissAllNotifications(); });
});

describe('a link from a boundary panel let go of off any port', () => {
  const elementFromPoint = document.elementFromPoint;
  afterEach(() => { document.elementFromPoint = elementFromPoint; });

  /** Lets go of a link from a panel's handle over `under`, at the level inside sub1. */
  function letGo(from: DanglingLink, under: Element, root: Graph = { nodes: [host()], edges: [] }, objectInfo: ObjectInfo = trimInfo) {
    const level = deriveView(root.nodes, root.edges, ['sub1'])!;
    const emitRoot = vi.fn<(graph: Graph) => void>();
    const emitEdges = vi.fn();
    const onPushHistory = vi.fn();
    const refs = {
      root: { current: root }, nodes: { current: level.nodes }, edges: { current: level.edges }, path: { current: ['sub1'] },
    };
    const view = { stack: [], path: ['sub1'], nodes: level.nodes, edges: level.edges, refs, emitEdges, emitRoot } as unknown as SubgraphView;
    const { result } = renderHook(() => useConnections({
      view, objectInfo, onPushHistory, screenToFlow: ({ x, y }) => ({ x: x + 1000, y: y + 1000 }),
      outTypeByNodeOutput: new Map([[`${INPUTS}:in1`, 'FASTQ'], ['sub1.inner:trimmed', 'FASTQ'], ['sub1.spare:trimmed', 'FASTQ']]),
      inTypeByNodeInput: new Map([[`${OUTPUTS}:out1`, 'FASTQ'], ['sub1.inner:reads', 'FASTQ'], ['sub1.spare:reads', 'FASTQ']]),
    }));
    // jsdom has no layout, so it has no such function either.
    document.elementFromPoint = () => under;
    act(() => result.current.onConnectEnd(new MouseEvent('mouseup', { clientX: 60, clientY: 70 }), {
      isValid: null, toHandle: null, toNode: null, fromNode: { id: from.nodeId },
      fromHandle: { id: from.handleId, nodeId: from.nodeId, type: from.handleType },
    } as never));
    return { emitRoot, emitEdges, onPushHistory };
  }
  const element = (className: string, id?: string) => {
    const made = document.createElement('div');
    made.className = className;
    if (id) made.dataset.id = id;
    return made;
  };

  it.each([
    ['an input port', link(INPUTS, 'in1', 'FASTQ')],
    ['the inputs\' +', link(INPUTS, ADD_PORT_HANDLE, '')],
    ['an output port', link(OUTPUTS, 'out1', 'FASTQ')],
    ['the outputs\' +', link(OUTPUTS, ADD_PORT_HANDLE, '')],
  ])('opens Quick Add in empty canvas, from %s', (_, from) => {
    const { emitRoot } = letGo(from, element('react-flow__pane'));
    expect(store.get(quickAddAtom)).toMatchObject({ pending: from, screen: { x: 60, y: 70 }, flow: { x: 1060, y: 1070 } });
    expect(emitRoot).not.toHaveBeenCalled();
  });

  const withSpare = (): Graph => {
    const node = host();
    return { nodes: [{ ...node, params: { ...node.params, workflow: { nodes: [trimNode('inner', 0, 0), trimNode('spare', 0, 300)], edges: [] } } }], edges: [] };
  };

  it.each([
    ['an input port', link(INPUTS, 'in1', 'FASTQ'), 'input_ports', [{ name: 'in1', type: 'FASTQ', innerNodeId: 'spare', innerSlot: 'reads' }]],
    ['the outputs\' +', link(OUTPUTS, ADD_PORT_HANDLE, ''), 'output_ports', [
      { name: 'out1', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'trimmed' },
      { name: 'out__spare__trimmed', type: 'FASTQ', innerNodeId: 'spare', innerSlot: 'trimmed' },
    ]],
  ] as const)('goes to the first port of the node it lands on that fits, from %s', (_, from, key, ports) => {
    const { emitRoot, emitEdges, onPushHistory } = letGo(from, element('react-flow__node', 'sub1.spare'), withSpare());
    expect(store.get(quickAddAtom)).toBeNull();
    expect(emitEdges).not.toHaveBeenCalled();
    expect(onPushHistory).toHaveBeenCalledOnce();
    const [node] = emitRoot.mock.calls[0][0].nodes;
    expect(getSubgraphPorts(node, key)).toEqual(ports);
    expect(getInnerWorkflow(node)!.edges).toEqual([]);
  });

  it('joins the link an input that gathers has already, where one for a single value has no room', () => {
    const inner = { nodes: [trimNode('inner', 0, 0), trimNode('spare', 0, 300)], edges: [{ id: 'l', from: { node: 'inner', output: 'trimmed' }, to: { node: 'spare', input: 'reads' } }] };
    const root = { nodes: [{ ...host([]), params: { ...host([]).params, workflow: inner } }], edges: [] };
    const single = letGo(link(INPUTS, ADD_PORT_HANDLE, ''), element('react-flow__node', 'sub1.spare'), root);
    expect(single.emitRoot).not.toHaveBeenCalled();

    const { emitRoot, onPushHistory } = letGo(link(INPUTS, ADD_PORT_HANDLE, ''), element('react-flow__node', 'sub1.spare'), root, gathering);
    const [node] = emitRoot.mock.calls[0][0].nodes;
    expect(getSubgraphPorts(node, 'input_ports').map(port => [port.innerNodeId, port.innerSlot])).toEqual([['spare', 'reads']]);
    expect(getInnerWorkflow(node)!.edges).toEqual(inner.edges);
    expect(onPushHistory).toHaveBeenCalledOnce();
  });

  it('does nothing on the body of a panel, its own or the other', () => {
    for (const id of [INPUTS, OUTPUTS]) {
      const { emitRoot } = letGo(link(INPUTS, 'in1', 'FASTQ'), element('react-flow__node', id));
      expect(emitRoot).not.toHaveBeenCalled();
    }
    expect(store.get(quickAddAtom)).toBeNull();
    expect(getNotificationsSnapshot()).toEqual([]);
  });
});

describe('the node chosen for a link from a boundary panel', () => {
  const plain: NodeMetadata = {
    id: 'plain', display_name: 'Counter', category: 'test', input_types: { required: {} }, return_names: [], return_types: [],
  };

  /** Inside sub1 with Quick Add open for `pending`; adds the node called `name`. */
  async function addFor(pending: DanglingLink, root: Graph, name = 'Trim', objectInfo: ObjectInfo = trimInfo) {
    const harness = createRef<HarnessHandle>();
    render(<CanvasHarness ref={harness} nodes={root.nodes} edges={root.edges} objectInfo={{ ...objectInfo, plain }} />);
    act(() => harness.current!.canvas!.actions.enterSubgraph('sub1'));
    await waitFor(() => expect(document.querySelector('.react-flow__node[data-id="sub1.inner"]')).not.toBeNull());
    // Entering a level fits it, and a camera on the move closes Quick Add.
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 900)); });
    const steps = harness.current!.historySteps();
    act(() => openQuickAdd({ flow: { x: 600, y: 300 }, screen: { x: 60, y: 70 }, pending }));
    await userEvent.type(screen.getByRole('combobox', { name: 'Search for a node to add' }), `${name}{Enter}`);
    await waitFor(() => expect(getInnerWorkflow(harness.current!.nodes().find(node => node.id === 'sub1')!)!.nodes).toHaveLength(2));
    const node = harness.current!.nodes().find(item => item.id === 'sub1')!;
    const inner = getInnerWorkflow(node)!;
    return {
      harness: harness.current!, inner, added: inner.nodes.find(item => item.id !== 'inner')!, steps: harness.current!.historySteps() - steps,
      inputs: getSubgraphPorts(node, 'input_ports'), outputs: getSubgraphPorts(node, 'output_ports'),
    };
  }
  const IN1 = { name: 'in1', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'reads' };
  const OUT1 = { name: 'out1', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'trimmed' };
  const linked = (): Graph => ({ nodes: [trimNode('outside', 0, 0), host()], edges: [outerLink('in1')] });

  it('takes over an input port, which keeps its name and its link outside', async () => {
    const { harness, inner, added, steps, inputs, outputs } = await addFor(link(INPUTS, 'in1', 'FASTQ'), linked());
    expect(added.id).toMatch(/^trim_[0-9a-f]{8}$/);
    expect(inputs).toEqual([{ ...IN1, innerNodeId: added.id }]);
    expect(outputs).toEqual([OUT1]);
    expect(inner.edges).toEqual([]);
    expect(harness.edges()).toEqual([outerLink('in1')]);
    expect(steps).toBe(1);
    // The link is on screen, drawn from the port list.
    await waitFor(() => expect(document.querySelectorAll('.react-flow__edge')).toHaveLength(2));
    expect(document.querySelector(`.react-flow__node[data-id="sub1.${added.id}"]`)).toHaveClass('selected');
  });

  it('gets a new input port of its type beside the others from the inputs\' +', async () => {
    const { inner, added, steps, inputs } = await addFor(link(INPUTS, ADD_PORT_HANDLE, ''), linked());
    expect(inputs).toEqual([IN1, { name: `in__${added.id}__reads`, type: 'FASTQ', innerNodeId: added.id, innerSlot: 'reads' }]);
    expect(inner.edges).toEqual([]);
    expect(steps).toBe(1);
  });

  it('gives its result to an output port', async () => {
    const { inner, added, steps, inputs, outputs } = await addFor(link(OUTPUTS, 'out1', 'FASTQ'), linked());
    expect(outputs).toEqual([{ ...OUT1, innerNodeId: added.id }]);
    expect(inputs).toEqual([IN1]);
    expect(inner.edges).toEqual([]);
    expect(steps).toBe(1);
  });

  it('gets a new output port of its type from the outputs\' +', async () => {
    const { inner, added, steps, outputs } = await addFor(link(OUTPUTS, ADD_PORT_HANDLE, ''), linked());
    expect(outputs).toEqual([OUT1, { name: `out__${added.id}__trimmed`, type: 'FASTQ', innerNodeId: added.id, innerSlot: 'trimmed' }]);
    expect(inner.edges).toEqual([]);
    expect(steps).toBe(1);
  });

  it('gives a port that led nowhere its node without losing the link outside', async () => {
    const root = { nodes: [trimNode('outside', 0, 0), host([{ name: 'free', type: 'FASTQ' }])], edges: [outerLink('free')] };
    const { harness, inner, added, steps, inputs } = await addFor(link(INPUTS, 'free', 'FASTQ'), root);
    expect(inputs).toEqual([{ name: 'free', type: 'FASTQ', innerNodeId: added.id, innerSlot: 'reads' }]);
    expect(harness.edges()).toEqual([outerLink('free')]);
    expect(inner.edges).toEqual([]);
    expect(steps).toBe(1);
  });

  it('chosen for an input inside that gathers comes beside the port that feeds it, with a message that offers nothing', async () => {
    const pending: DanglingLink = { nodeId: 'sub1.inner', handleId: 'reads', handleType: 'target', dataType: 'FASTQ' };
    const { inner, added, steps, inputs } = await addFor(pending, linked(), 'Trim', gathering);
    expect(inputs).toEqual([IN1]);
    expect(inner.edges.map(edge => [edge.from.node, edge.to.node])).toEqual([[added.id, 'inner']]);
    expect(steps).toBe(1);
    const [message] = getNotificationsSnapshot();
    expect(message.title).toBe('Reads now has 2 links, used in the order they were drawn');
    expect(message.actions).toEqual([]);
  });

  it('is added without a link, and says so, when none of its ports fits', async () => {
    const { inner, steps, inputs } = await addFor(link(INPUTS, ADD_PORT_HANDLE, ''), linked(), 'Counter');
    expect(inputs).toEqual([IN1]);
    expect(inner.edges).toEqual([]);
    expect(steps).toBe(1);
    expect(getNotificationsSnapshot()).toHaveLength(1);
  });
});
