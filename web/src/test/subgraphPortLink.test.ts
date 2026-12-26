// Inside a subgraph, a link into an input that one of the subgraph's own ports
// already feeds. The run has always used the port's value, so the second link
// is refused by the port's name instead of being drawn and then ignored; and
// unpacking such a subgraph keeps the port's link, so the unpacked workflow
// runs on the same value. An input that gathers values still takes both.
import { act, renderHook } from '@testing-library/react';
import { ReactFlowProvider, type Connection, type Edge as RFEdge } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { useMemo, useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useCanvasEditing } from '../app/useCanvasEditing';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { useCanvasActions } from '../components/canvas/hooks/useCanvasActions';
import '../components/canvas/hooks/regroup';
import { useConnections } from '../components/canvas/hooks/useConnections';
import { useSubgraphView } from '../components/canvas/hooks/useSubgraphView';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { enterSubgraphAtom, resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { IO_INPUTS_TYPE, getSubgraphPorts } from '../utils/subgraphView';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const catalogue: ObjectInfo = Object.fromEntries(([
  {
    id: 'trimmer', display_name: 'Trimmer', category: 'qc', input_types: {},
    return_names: ['trimmed'], return_types: ['FASTQ'],
  },
  {
    id: 'aligner', display_name: 'Aligner', category: 'alignment',
    input_types: { required: { reads: { type: 'FASTQ' } }, optional: { extras: { type: 'FASTQ', multiple: true } } },
    return_names: ['bam'], return_types: ['BAM'],
  },
] satisfies NodeMetadata[]).map(meta => [meta.id, meta]));

const node = (id: string, type: string): WorkflowNode => ({ id, type, position: [0, 0], params: {}, ui: { title: id } });
const INNER = [node('inner', 'aligner'), node('spare', 'trimmer')];
const PORT = { name: 'in1', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'reads' };

function hosted(ports: Record<string, string>[], innerEdges: WorkflowEdge[] = []): WorkflowNode {
  return {
    ...node('sub', 'subgraph'),
    params: { workflow: { nodes: INNER, edges: innerEdges }, input_ports: ports, output_ports: [] },
  };
}

const store = getDefaultStore();

function useBench() {
  const editor = useWorkflow();
  const [owner] = [useMemo(() => ({}), [])];
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const { canvasProps } = useCanvasEditing({
    owner, workflow: editor.activeWorkflow, objectInfo: catalogue, canvasRef,
    edit: partial => editor.editWorkflow(editor.activeIndex, partial),
  });
  const { nodes, edges, workflowId, onNodesChange, onEdgesChange, onPushHistory } = canvasProps;
  const view = useSubgraphView({ nodes, edges, workflowId, objectInfo: catalogue, onNodesChange, onEdgesChange, onPushHistory });
  const types = useMemo(() => {
    const outputs = new Map<string, string>();
    const inputs = new Map<string, string>();
    for (const { id, type } of view.nodes) {
      const meta = catalogue[type];
      meta?.return_names?.forEach((name, index) => outputs.set(`${id}:${name}`, meta.return_types![index]));
      for (const [name, spec] of Object.entries({ ...meta?.input_types?.required, ...meta?.input_types?.optional })) {
        inputs.set(`${id}:${name}`, spec.type);
      }
    }
    return { outputs, inputs };
  }, [view.nodes]);
  const connections = useConnections({
    view, objectInfo: catalogue, onPushHistory, screenToFlow: point => point,
    outTypeByNodeOutput: types.outputs, inTypeByNodeInput: types.inputs,
  });
  // The canvas edits, for the one Quick Add commits a link through.
  const hostRef = useRef<HTMLDivElement>(null);
  const selectedIdsRef = useRef(new Set<string>());
  const actions = useCanvasActions({
    view, objectInfo: catalogue, hostRef, setRfNodes: () => undefined, selectedIdsRef,
    onPushHistory, onBeginHistory: () => undefined, onEndHistory: () => true,
    onNodesChange, onEdgesChange, fitView: () => undefined, revealBox: () => undefined,
    frameAspect: () => undefined, pastePoint: () => ({ point: { x: 0, y: 0 }, centred: false }),
    menuOpen: false, openComments: () => undefined,
  });
  return { editor, view, connections, actions };
}

function open(workflow: Partial<Workflow>) {
  const { result } = renderHook(() => useBench(), { wrapper: ReactFlowProvider });
  act(() => {
    result.current.editor.addWorkflow({
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', nodes: [], edges: [], outputs: {}, ...workflow,
    } as Workflow);
  });
  const tab = () => result.current.editor.activeWorkflow;
  return {
    get now() { return result.current; },
    tab,
    host: () => tab().nodes.find(item => item.id === 'sub')!,
    innerEdges: () => ((tab().nodes.find(item => item.id === 'sub')!.params.workflow as { edges: WorkflowEdge[] }).edges),
    enter: () => act(() => store.set(enterSubgraphAtom, { owner: tab().id, level: { nodeId: 'sub', title: 'sub' } })),
    draw: (target: string, targetHandle: string) => act(() => {
      result.current.connections.onConnect({
        source: 'sub.spare', sourceHandle: 'trimmed', target, targetHandle,
      } as Connection);
    }),
    move: (id: string, to: Partial<Connection>) => act(() => {
      const edge = result.current.view.edges.find(item => item.id === id)!;
      result.current.connections.onReconnectStart();
      result.current.connections.onReconnect({ id } as RFEdge, {
        source: edge.from.node, sourceHandle: edge.from.output, target: edge.to.node, targetHandle: edge.to.input, ...to,
      } as Connection);
      result.current.connections.onReconnectEnd(null, { id } as RFEdge);
    }),
    // The action loads on first use.
    unpack: () => act(async () => {
      result.current.view.unpackSubgraphNode('sub');
      await import('../components/canvas/hooks/regroup');
    }),
    /** Drags backwards from an inner input onto empty canvas and picks a node from Quick Add. */
    quickAdd: (target: string, targetHandle: string, dataType = 'FASTQ') => act(() => {
      result.current.actions.addFromQuickAdd(catalogue.trimmer, {
        flow: { x: 10, y: 10 },
        pending: { nodeId: target, handleId: targetHandle, handleType: 'target', dataType },
      });
    }),
  };
}

const said = () => getNotificationsSnapshot().map(item => `${String(item.title)} ${String(item.message ?? '')}`.trim());

beforeEach(async () => {
  localStorage.clear();
  await setLanguage('en');
  store.set(resetSubgraphNavAtom);
});
afterEach(() => {
  act(() => dismissAllNotifications());
});

describe('a link into an input a subgraph port already feeds', () => {
  it('is refused, names the port and leaves the port and the links as they were', () => {
    const bench = open({ nodes: [hosted([PORT])] });
    bench.enter();
    const before = bench.host();

    bench.draw('sub.inner', 'reads');

    expect(bench.innerEdges()).toEqual([]);
    expect(getSubgraphPorts(bench.host(), 'input_ports')).toEqual(getSubgraphPorts(before, 'input_ports'));
    expect(bench.host()).toBe(before);
    expect(said()).toEqual([
      'inner already takes this input from the subgraph input ‘in1’, which a run uses. '
      + 'Remove that port, or draw the link into another input.',
    ]);
    expect(said().join(' ')).not.toContain(IO_INPUTS_TYPE);
  });

  it('is refused in the same way when an end of a link is moved onto it', () => {
    const inner = [{ id: 'spare-extras', from: { node: 'spare', output: 'trimmed' }, to: { node: 'inner', input: 'extras' } }];
    const bench = open({ nodes: [hosted([PORT], inner)] });
    bench.enter();

    bench.move('sub.spare-extras', { target: 'sub.inner', targetHandle: 'reads' });

    expect(bench.innerEdges().map(edge => edge.to.input)).toEqual(['extras']);
    expect(said()[0]).toContain('‘in1’');
  });

  // Quick Add commits its link through nodeForLink, which passes through
  // neither onConnect nor onReconnect: the same refusal has to hold there.
  it('is refused in the same way when Quick Add would draw it', () => {
    const bench = open({ nodes: [hosted([PORT])] });
    bench.enter();
    const before = bench.host();

    bench.quickAdd('sub.inner', 'reads');

    expect(bench.innerEdges()).toEqual([]);
    expect(bench.tab().nodes.map(item => item.id)).toEqual(['sub']);
    expect(bench.host()).toBe(before);
    expect(said()).toEqual([
      'inner already takes this input from the subgraph input \u2018in1\u2019, which a run uses. '
      + 'Remove that port, or draw the link into another input.',
    ]);
  });

  it('is still made by Quick Add for an input that gathers values', () => {
    const gathering = { name: 'in2', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'extras' };
    const bench = open({ nodes: [hosted([PORT, gathering])] });
    bench.enter();

    bench.quickAdd('sub.inner', 'extras');

    expect(bench.innerEdges().map(edge => edge.to.input)).toEqual(['extras']);
    // The second link of a gathering input is noted, not refused.
    expect(said()).toEqual(['Extras now has 2 links, used in the order they were drawn']);
  });

  it('is still made for an input that gathers values', () => {
    const gathering = { name: 'in2', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'extras' };
    const bench = open({ nodes: [hosted([PORT, gathering])] });
    bench.enter();

    bench.draw('sub.inner', 'extras');

    expect(bench.innerEdges().map(edge => `${edge.from.node}->${edge.to.input}`)).toEqual(['spare->extras']);
  });
});

describe('unpacking a subgraph that holds both', () => {
  it('keeps the port s link, leaves the one inside out and says so', async () => {
    const inner = [{ id: 'spare-reads', from: { node: 'spare', output: 'trimmed' }, to: { node: 'inner', input: 'reads' } }];
    const bench = open({
      nodes: [node('outside', 'trimmer'), hosted([PORT], inner)],
      edges: [{ id: 'outside-sub', from: { node: 'outside', output: 'trimmed' }, to: { node: 'sub', input: 'in1' } }],
    });

    await bench.unpack();

    const into = bench.tab().edges.filter(edge => edge.to.node === 'inner' && edge.to.input === 'reads');
    expect(into.map(edge => edge.from.node)).toEqual(['outside']);
    expect(said()).toEqual([
      'Subgraph unpacked 1 link inside it was left out: the subgraph input fed the same step input, '
      + 'and that is the value a run used.',
    ]);
  });

  it('keeps both where the inner input gathers values', async () => {
    const gathering = { name: 'in2', type: 'FASTQ', innerNodeId: 'inner', innerSlot: 'extras' };
    const inner = [{ id: 'spare-extras', from: { node: 'spare', output: 'trimmed' }, to: { node: 'inner', input: 'extras' } }];
    const bench = open({
      nodes: [node('outside', 'trimmer'), hosted([gathering], inner)],
      edges: [{ id: 'outside-sub', from: { node: 'outside', output: 'trimmed' }, to: { node: 'sub', input: 'in2' } }],
    });

    await bench.unpack();

    const into = bench.tab().edges.filter(edge => edge.to.node === 'inner' && edge.to.input === 'extras');
    expect(into.map(edge => edge.from.node)).toEqual(['outside', 'spare']);
    expect(said()).toEqual(['Subgraph unpacked']);
  });
});
