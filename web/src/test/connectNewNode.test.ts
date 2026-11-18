import { renderHook } from '@testing-library/react';
import type { FinalConnectionState } from '@xyflow/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { useConnections } from '../components/canvas/hooks/useConnections';
import type { SubgraphView } from '../components/canvas/hooks/useSubgraphView';
import {
  choosePort, nodeForLink, nodePorts, pickPort, portOffsetY, portsOfNode,
} from '../features/canvasInput/connectNewNode';
import { closeQuickAdd, quickAddAtom } from '../features/canvasInput/quickAdd';
import { getDefaultStore } from 'jotai';
import { toast } from '../state/notifications';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
import { NODE_HEADER_H, NODE_PIN_H, NODE_WIDTH } from '../utils/nodeLayout';

// Declaration order is the order the keys are written in; required inputs are
// listed before optional ones whatever their order here.
const align = {
  id: 'align', display_name: 'Align', category: 'alignment',
  input_types: {
    optional: { extra_reads: { type: 'FASTQ' }, label: { type: 'STRING', default: '' } },
    required: {
      reference: { type: 'FASTA' },
      reads: { type: 'FASTQ_PAIRED' },
      mates: { type: 'FASTQ' },
      threads: { type: 'INT', default: 4 },
      mode: { type: 'STRING', default: 'local', options: ['local', 'end-to-end'] },
    },
  },
  return_names: ['bam', 'log'], return_types: ['BAM', 'STRING'],
} as unknown as NodeMetadata;

const sortBam = {
  id: 'sort_bam', display_name: 'Sort BAM', category: 'alignment',
  input_types: { required: { bam: { type: 'BAM' } } },
  return_names: ['sorted'], return_types: ['BAM'],
} as unknown as NodeMetadata;

describe('pickPort', () => {
  it('takes a required link input before an optional one, in declaration order', () => {
    expect(pickPort(align, {}, 'input', 'FASTQ')?.name).toBe('reads');
    expect(pickPort(align, {}, 'input', 'FASTA')?.name).toBe('reference');
  });

  it('skips taken ports, then falls back to the optional inputs and to a parameter drawn as a field', () => {
    expect(pickPort(align, {}, 'input', 'FASTQ', new Set(['reads']))?.name).toBe('mates');
    expect(pickPort(align, {}, 'input', 'FASTQ', new Set(['reads', 'mates']))?.name).toBe('extra_reads');
    expect(pickPort(align, {}, 'input', 'INT')).toMatchObject({ name: 'threads', row: null });
    expect(pickPort(align, {}, 'input', 'VCF')).toBeNull();
  });

  it('looks among the outputs for a link drawn from an input', () => {
    expect(pickPort(align, {}, 'output', 'BAM')).toMatchObject({ name: 'bam', row: 0 });
    expect(pickPort(align, {}, 'output', 'STRING')).toMatchObject({ name: 'log', row: 1 });
    expect(pickPort(align, {}, 'output', 'FASTQ')).toBeNull();
  });

  it('lists the ports in the rows the node draws them in, leaving out a choice from a list', () => {
    expect(nodePorts(align, {}, 'input').map(port => [port.name, port.row])).toEqual([
      ['reference', 0], ['reads', 1], ['mates', 2], ['extra_reads', 3], ['threads', null], ['label', null],
    ]);
    expect(nodePorts({ ...align, visual_only: true }, {}, 'input')).toEqual([]);
    expect(choosePort([], 'input', 'BAM')).toBeNull();
  });

  it('reads a subgraph node\'s ports from its port list', () => {
    const subgraph: WorkflowNode = {
      id: 's', type: 'subgraph', position: [0, 0],
      params: { input_ports: [{ name: 'in_bam', type: 'BAM' }], output_ports: [{ name: 'out_vcf', type: 'VCF' }] },
    };
    expect(portsOfNode(subgraph, null, 'input')).toEqual([{ name: 'in_bam', type: 'BAM', row: 0 }]);
    expect(portsOfNode(subgraph, null, 'output')).toEqual([{ name: 'out_vcf', type: 'VCF', row: 0 }]);
  });
});

describe('nodeForLink', () => {
  const existing: WorkflowEdge[] = [{ id: 'old', from: { node: 'x', output: 'bam' }, to: { node: 'consumer', input: 'bam' } }];

  it('puts the input the link goes to level with the pointer and adds the link', () => {
    const pointer = { x: 500, y: 300 };
    const { node, edges, port } = nodeForLink(sortBam, pointer,
      { nodeId: 'aligner', handleId: 'bam', handleType: 'source', dataType: 'BAM' }, { prefix: '', edges: existing });

    expect(port?.name).toBe('bam');
    expect(node.position).toEqual([500, 300 - (NODE_HEADER_H + 2 + NODE_PIN_H / 2)]);
    expect(edges).toHaveLength(2);
    expect(edges[1]).toMatchObject({ from: { node: 'aligner', output: 'bam' }, to: { node: node.id, input: 'bam' } });
  });

  it('wires a link drawn from an input to the new node\'s output, which takes the input over', () => {
    const pointer = { x: 500, y: 300 };
    const { node, edges, port } = nodeForLink(sortBam, pointer,
      { nodeId: 'consumer', handleId: 'bam', handleType: 'target', dataType: 'BAM' }, { prefix: '', edges: existing });

    expect(port).toEqual({ name: 'sorted', type: 'BAM', row: 0 });
    expect(node.position).toEqual([500 - NODE_WIDTH, 300 - portOffsetY({ name: 'sorted', type: 'BAM', row: 0 })]);
    expect(edges).toEqual([expect.objectContaining({ from: { node: node.id, output: 'sorted' }, to: { node: 'consumer', input: 'bam' } })]);
  });

  it('names the node and the link for the subgraph level on screen', () => {
    const { node, edges } = nodeForLink(sortBam, { x: 0, y: 0 },
      { nodeId: 'sg.aligner', handleId: 'bam', handleType: 'source', dataType: 'BAM' }, { prefix: 'sg.', edges: [] });

    expect(node.id).toMatch(/^sg\.sort_bam_/);
    expect(edges[0].id.startsWith('sg.')).toBe(true);
  });

  it('adds a node without a fitting port unconnected, at the pointer, leaving the edges as they were', () => {
    const { node, edges, port } = nodeForLink(sortBam, { x: 80, y: 90 },
      { nodeId: 'reads', handleId: 'reads', handleType: 'source', dataType: 'FASTQ' }, { prefix: '', edges: existing });

    expect(port).toBeNull();
    expect(node.position).toEqual([80, 90]);
    expect(edges).toBe(existing);
  });
});

describe('a link let go of off a port', () => {
  const objectInfo: ObjectInfo = { align, sort_bam: sortBam };
  let nodes: WorkflowNode[];
  let edges: WorkflowEdge[];
  let emitEdges: ReturnType<typeof vi.fn>;
  let hit: Element | null;

  function view(): SubgraphView {
    return {
      stack: [], path: [], nodes, edges,
      refs: { root: { current: { nodes, edges } }, nodes: { current: nodes }, edges: { current: edges }, path: { current: [] } },
      emitView: vi.fn(), emitNodes: vi.fn(), emitEdges, emitRoot: vi.fn(),
      enterSubgraphNode: vi.fn(), jumpToNavDepth: vi.fn(), convertSelection: vi.fn(), unpackSubgraphNode: vi.fn(),
    };
  }

  function render() {
    const outTypes = new Map([['aligner:bam', 'BAM'], ['aligner:log', 'STRING']]);
    const inTypes = new Map([['sorter:bam', 'BAM'], ['aligner:reads', 'FASTQ_PAIRED']]);
    return renderHook(() => useConnections({
      view: view(), objectInfo, outTypeByNodeOutput: outTypes, inTypeByNodeInput: inTypes,
      screenToFlow: ({ x, y }) => ({ x: x * 2, y: y * 2 }), onPushHistory: vi.fn(),
    })).result.current;
  }

  function release(fromNode: string, handle: string, type: 'source' | 'target'): FinalConnectionState {
    return {
      isValid: false, toHandle: null, toNode: null, toPosition: null, to: null, from: { x: 0, y: 0 }, pointer: { x: 0, y: 0 },
      fromNode: { id: fromNode }, fromHandle: { id: handle, nodeId: fromNode, type, position: 'right', x: 0, y: 0, width: 6, height: 6 },
      fromPosition: 'right',
    } as unknown as FinalConnectionState;
  }

  function nodeElement(id: string, group = false): Element {
    const element = document.createElement('div');
    element.className = `react-flow__node ${group ? 'react-flow__node-group' : 'react-flow__node-bio'}`;
    element.dataset.id = id;
    const body = document.createElement('div');
    element.append(body);
    return body;
  }

  beforeEach(() => {
    nodes = [
      { id: 'aligner', type: 'align', position: [0, 0], params: {} },
      { id: 'sorter', type: 'sort_bam', position: [400, 0], params: {}, ui: { title: 'Sorter' } },
    ];
    edges = [];
    emitEdges = vi.fn();
    hit = null;
    document.elementFromPoint = () => hit;
  });
  afterEach(() => {
    closeQuickAdd();
    vi.restoreAllMocks();
  });

  it('on a node\'s body goes to the first free input of that node that fits', () => {
    hit = nodeElement('sorter');
    render().onConnectEnd(new MouseEvent('mouseup', { clientX: 10, clientY: 20 }), release('aligner', 'bam', 'source'));

    expect(emitEdges).toHaveBeenCalledWith([expect.objectContaining({
      from: { node: 'aligner', output: 'bam' }, to: { node: 'sorter', input: 'bam' },
    })]);
  });

  it('on a node with no input that fits says so and adds nothing', () => {
    const warning = vi.spyOn(toast, 'warning');
    hit = nodeElement('sorter');
    render().onConnectEnd(new MouseEvent('mouseup'), release('aligner', 'log', 'source'));

    expect(emitEdges).not.toHaveBeenCalled();
    expect(warning).toHaveBeenCalledWith('No input on Sorter accepts STRING');
  });

  it('on a node whose fitting input is taken says that no free one fits', () => {
    const warning = vi.spyOn(toast, 'warning');
    edges = [{ id: 'held', from: { node: 'other', output: 'bam' }, to: { node: 'sorter', input: 'bam' } }];
    hit = nodeElement('sorter');
    render().onConnectEnd(new MouseEvent('mouseup'), release('aligner', 'bam', 'source'));

    expect(emitEdges).not.toHaveBeenCalled();
    expect(warning).toHaveBeenCalledWith('No free input on Sorter accepts BAM');
  });

  it('from an input, on a node\'s body, takes that node\'s first output that fits', () => {
    hit = nodeElement('aligner');
    nodes = [nodes[0], { id: 'sorter', type: 'sort_bam', position: [400, 0], params: {} }];
    render().onConnectEnd(new MouseEvent('mouseup'), release('sorter', 'bam', 'target'));

    expect(emitEdges).toHaveBeenCalledWith([expect.objectContaining({
      from: { node: 'aligner', output: 'bam' }, to: { node: 'sorter', input: 'bam' },
    })]);
  });

  it('in empty canvas opens Quick Add there with the link and its type', () => {
    const pane = document.createElement('div');
    pane.className = 'react-flow__pane';
    hit = pane;
    render().onConnectEnd(new MouseEvent('mouseup', { clientX: 30, clientY: 40 }), release('aligner', 'bam', 'source'));

    expect(getDefaultStore().get(quickAddAtom)).toMatchObject({
      screen: { x: 30, y: 40 }, flow: { x: 60, y: 80 },
      pending: { nodeId: 'aligner', handleId: 'bam', handleType: 'source', dataType: 'BAM' },
    });
    expect(emitEdges).not.toHaveBeenCalled();
  });

  it('does nothing for a link that reached a port, or that ended on the node it started from', () => {
    hit = nodeElement('aligner');
    const handlers = render();
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('aligner', 'bam', 'source'));
    handlers.onConnectEnd(new MouseEvent('mouseup'), { ...release('aligner', 'bam', 'source'), isValid: true });

    expect(emitEdges).not.toHaveBeenCalled();
    expect(getDefaultStore().get(quickAddAtom)).toBeNull();
  });

  it('leaves a link end moved off its port to the reconnect handling', () => {
    const pane = document.createElement('div');
    pane.className = 'react-flow__pane';
    hit = pane;
    const handlers = render();
    handlers.onReconnectStart();
    handlers.onConnectEnd(new MouseEvent('mouseup'), release('aligner', 'bam', 'source'));

    expect(getDefaultStore().get(quickAddAtom)).toBeNull();
  });
});
