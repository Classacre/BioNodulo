import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { useConnections } from '../components/canvas/hooks/useConnections';
import type { SubgraphView } from '../components/canvas/hooks/useSubgraphView';
import { getSetting, setSetting } from '../settings/store';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
import { typeColor } from '../utils/typeColors';
import { installTestCommands, type TestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const catalogue: ObjectInfo = {
  text: {
    id: 'text', display_name: 'Text', category: 'primitive',
    input_types: { required: { value: { type: 'STRING', default: '' } } },
    return_names: ['value'], return_types: ['STRING'],
  },
  show: {
    id: 'show', display_name: 'Show', category: 'utils',
    input_types: { required: { value: { type: '*' } } },
    return_names: ['value'], return_types: ['STRING'],
  },
};
const nodes: WorkflowNode[] = [
  { id: 'src', type: 'text', position: [0, 0], params: { value: 'hello' } },
  { id: 'out', type: 'show', position: [300, 0], params: {} },
];
const edges: WorkflowEdge[] = [{ id: 'e1', from: { node: 'src', output: 'value' }, to: { node: 'out', input: 'value' } }];

function canvas(objectInfo: ObjectInfo, graph: { nodes: WorkflowNode[]; edges: WorkflowEdge[] } = { nodes, edges }) {
  return <WorkflowCanvas nodes={graph.nodes} edges={graph.edges} objectInfo={objectInfo} workflowId="stored" workflowName="Stored"
    onNodesChange={vi.fn()} onEdgesChange={vi.fn()} onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />;
}

// jsdom has no layout. Give every node a size and report it as soon as React
// Flow observes a node, so nodes are measured and get handle bounds as in a
// browser, which is when React Flow looks an edge's handles up.
const offsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
const offsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
const ResizeObserverBefore = globalThis.ResizeObserver;
const sized = (element: HTMLElement, node: number, pane: number) =>
  element.classList.contains('react-flow__node') ? node : element.classList.contains('react-flow__renderer') ? pane : 0;

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', { configurable: true, get(this: HTMLElement) { return sized(this, 220, 500); } });
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', { configurable: true, get(this: HTMLElement) { return sized(this, 90, 500); } });
  globalThis.ResizeObserver = class {
    constructor(private readonly callback: ResizeObserverCallback) {}
    observe(target: Element) {
      queueMicrotask(() => act(() => this.callback([{ target } as ResizeObserverEntry], this as unknown as ResizeObserver)));
    }
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});
afterAll(() => {
  if (offsetWidth) Object.defineProperty(HTMLElement.prototype, 'offsetWidth', offsetWidth);
  if (offsetHeight) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', offsetHeight);
  globalThis.ResizeObserver = ResizeObserverBefore;
});
beforeEach(() => { getDefaultStore().set(resetSubgraphNavAtom); });

const drawnEdges = (container: HTMLElement) => container.querySelectorAll('.react-flow__edge');

describe('a stored workflow opened before the node catalogue has arrived', () => {
  it('draws its links once their ports exist, with no error logged on the way', async () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
    const view = render(canvas({}));
    // The nodes are drawn and measured with no ports yet.
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(2));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
    expect(drawnEdges(view.container)).toHaveLength(0);

    view.rerender(canvas(catalogue));
    await waitFor(() => expect(drawnEdges(view.container)).toHaveLength(1));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });

    const logged = errors.mock.calls.map(call => call.map(String).join(' '));
    expect(logged.filter(line => line.includes('008'))).toEqual([]);
    errors.mockRestore();
  });
});

describe('a reroute', () => {
  const routing: ObjectInfo = {
    ...catalogue,
    number: {
      id: 'number', display_name: 'Number', category: 'primitive',
      input_types: { required: { value: { type: 'INT', default: 0 } } },
      return_names: ['value'], return_types: ['INT'],
    },
    // As the catalogue describes it: its input is declared a STRING.
    reroute: {
      id: 'reroute', display_name: 'Reroute', category: 'utils',
      input_types: { required: { input: { type: 'STRING' } } },
      return_names: ['output'], return_types: ['ANY'],
    },
  };
  const via: WorkflowNode = { id: 'via', type: 'reroute', position: [150, 0], params: {} };
  const num: WorkflowNode = { id: 'num', type: 'number', position: [0, 200], params: { value: 3 } };
  const out: WorkflowEdge = { id: 'e2', from: { node: 'via', output: 'output' }, to: { node: 'out', input: 'value' } };
  const dots = (container: HTMLElement) => Array.from(container.querySelectorAll<HTMLElement>('.bio-node-reroute .react-flow__handle'))
    .map(handle => [handle.dataset.port, handle.dataset.type, handle.style.getPropertyValue('--port-color'), handle.classList.contains('connected')]);

  it('draws its dots in the type of the link through it, and follows it when another type comes in', async () => {
    const from = (node: string): WorkflowEdge => ({ id: 'e1', from: { node, output: 'value' }, to: { node: 'via', input: 'input' } });
    const view = render(canvas(routing, { nodes: [...nodes, via, num], edges: [from('src'), out] }));
    await waitFor(() => expect(drawnEdges(view.container)).toHaveLength(2));
    expect(dots(view.container)).toEqual([
      ['in:input', 'STRING', typeColor('STRING'), true],
      ['out:output', 'STRING', typeColor('STRING'), true],
    ]);

    view.rerender(canvas(routing, { nodes: [...nodes, via, num], edges: [from('num'), out] }));
    await waitFor(() => expect(dots(view.container)[1]).toEqual(['out:output', 'INT', typeColor('INT'), true]));
    // Nothing comes in: it takes anything, in neutral grey.
    view.rerender(canvas(routing, { nodes: [...nodes, via, num], edges: [] }));
    await waitFor(() => expect(dots(view.container)).toEqual([
      ['in:input', 'ANY', typeColor('ANY'), false],
      ['out:output', 'ANY', typeColor('ANY'), false],
    ]));
  });
});

describe('Toggle links', () => {
  let commands: TestCommands | undefined;
  afterEach(() => {
    commands?.dispose();
    commands = undefined;
    setSetting('bionodulo.linksHidden', false);
  });

  it('hides every link and says so on the canvas, and its Show links brings them back', async () => {
    commands = installTestCommands({ services: { toggleSetting: key => setSetting(key, !getSetting(key)) } });
    const view = render(canvas(catalogue));
    const host = view.container.querySelector('.workflow-canvas-host')!;
    await waitFor(() => expect(drawnEdges(view.container)).toHaveLength(1));
    expect(host).not.toHaveClass('links-hidden');
    expect(screen.queryByRole('status')).toBeNull();

    act(() => setSetting('bionodulo.linksHidden', true));
    expect(host).toHaveClass('links-hidden');
    expect(await screen.findByRole('status')).toHaveTextContent('Links hidden');
    // Hidden, not removed: the links come back as they were.
    expect(drawnEdges(view.container)).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: 'Show links' }));
    await waitFor(() => expect(getSetting('bionodulo.linksHidden')).toBe(false));
    expect(host).not.toHaveClass('links-hidden');
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('leaves no link selected while links are hidden, so Delete cannot remove one unseen', async () => {
    const view = render(canvas(catalogue));
    await waitFor(() => expect(drawnEdges(view.container)).toHaveLength(1));
    const edge = view.container.querySelector<HTMLElement>('.react-flow__edge')!;
    fireEvent.click(edge);
    await waitFor(() => expect(view.container.querySelector('.react-flow__edge')).toHaveClass('selected'));

    act(() => setSetting('bionodulo.linksHidden', true));
    await waitFor(() => expect(view.container.querySelector('.react-flow__edge')).not.toHaveClass('selected'));
  });
});

describe('the Undo of a link that replaced another', () => {
  const tool: NodeMetadata = {
    id: 'tool', display_name: 'Tool', category: 'test',
    input_types: { required: { reads: { type: 'FASTQ' } } }, return_names: ['reads'], return_types: ['FASTQ'],
  };
  const toolNode = (id: string): WorkflowNode => ({ id, type: 'tool', position: [0, 0], params: {} });
  const fastq = (from: string, to: string, id = `${from}-${to}`): WorkflowEdge => ({
    id, from: { node: from, output: 'reads' }, to: { node: to, input: 'reads' },
  });

  /** The link hooks of a level of three nodes, with what the canvas would hand them. */
  function links(nodes: WorkflowNode[], edges: WorkflowEdge[]) {
    const refs = {
      root: { current: { nodes, edges } }, nodes: { current: nodes }, edges: { current: edges }, path: { current: [] as string[] },
    };
    const view = () => ({
      stack: [], path: [], nodes: refs.nodes.current, edges: refs.edges.current, refs,
      emitEdges: (next: WorkflowEdge[]) => { refs.edges.current = next; },
      emitRoot: vi.fn(), emitNodes: vi.fn(), emitView: vi.fn(),
    }) as unknown as SubgraphView;
    const types = new Map(nodes.map(node => [`${node.id}:reads`, 'FASTQ']));
    const hook = renderHook(() => useConnections({
      view: view(), objectInfo: { tool }, outTypeByNodeOutput: types, inTypeByNodeInput: types, screenToFlow: point => point, onPushHistory: vi.fn(),
    }));
    const connect = (source: string, target: string) => {
      hook.rerender();
      act(() => hook.result.current.onConnect({ source, sourceHandle: 'reads', target, targetHandle: 'reads' }));
    };
    const undoReplace = () => {
      const undo = getNotificationsSnapshot().find(note => note.id === 'connection-replaced')!.actions![0];
      act(() => undo.onClick('connection-replaced'));
    };
    const arrows = () => refs.edges.current.map(edge => `${edge.from.node}->${edge.to.node}`);
    return { refs, connect, undoReplace, arrows, hook };
  }
  const notRestored = () => getNotificationsSnapshot().filter(note => note.title === 'The earlier link could not be restored');

  afterEach(() => { act(() => dismissAllNotifications()); });

  it('brings the old link back while its nodes are there and its input is free', () => {
    const { connect, undoReplace, arrows } = links([toolNode('a'), toolNode('b'), toolNode('c')], [fastq('a', 'c')]);
    connect('b', 'c');
    expect(arrows()).toEqual(['b->c']);
    undoReplace();
    expect(arrows()).toEqual(['a->c']);
    expect(notRestored()).toEqual([]);
  });

  it('takes the new link away but does not bring back one from a node deleted since, and says so', () => {
    const { refs, connect, undoReplace, arrows } = links([toolNode('a'), toolNode('b'), toolNode('c')], [fastq('a', 'c')]);
    connect('b', 'c');
    refs.nodes.current = refs.nodes.current.filter(node => node.id !== 'a');
    undoReplace();
    expect(arrows()).toEqual([]);
    expect(notRestored()).toHaveLength(1);
  });

  it('does not bring back a link that would now close a loop', () => {
    const { connect, undoReplace, arrows } = links([toolNode('a'), toolNode('b'), toolNode('c')], [fastq('a', 'c')]);
    connect('b', 'c');
    // a no longer reaches c, so c may feed a.
    connect('c', 'a');
    expect(arrows()).toEqual(['b->c', 'c->a']);
    undoReplace();
    expect(arrows()).toEqual(['c->a']);
    expect(notRestored()).toHaveLength(1);
  });

  it('moves a link end back and brings back the link it replaced; one whose old node is gone stays where it is', () => {
    const nodesOf = () => ['a', 'b', 'c', 'd'].map(toolNode);
    const moveEnd = (hook: ReturnType<typeof links>['hook']) => act(() => hook.result.current.onReconnect(
      { id: 'l', source: 'a', target: 'c', sourceHandle: 'reads', targetHandle: 'reads' },
      { source: 'a', sourceHandle: 'reads', target: 'd', targetHandle: 'reads' },
    ));

    const back = links(nodesOf(), [fastq('a', 'c', 'l'), fastq('b', 'd', 'm')]);
    moveEnd(back.hook);
    expect(back.arrows()).toEqual(['a->d']);
    back.undoReplace();
    expect(back.arrows()).toEqual(['a->c', 'b->d']);

    const gone = links(nodesOf(), [fastq('a', 'c', 'l'), fastq('b', 'd', 'm')]);
    moveEnd(gone.hook);
    gone.refs.nodes.current = gone.refs.nodes.current.filter(node => node.id !== 'c');
    gone.undoReplace();
    expect(gone.arrows()).toEqual(['a->d']);
    expect(notRestored()).toHaveLength(1);
  });
});

describe('a link let go of on the port it started from', () => {
  afterEach(() => { act(() => dismissAllNotifications()); });

  it('is given up without a word', () => {
    const refs = {
      root: { current: { nodes, edges: [] } }, nodes: { current: nodes }, edges: { current: [] as WorkflowEdge[] }, path: { current: [] as string[] },
    };
    const view = { stack: [], path: [], nodes, edges: [], refs, emitEdges: vi.fn(), emitRoot: vi.fn() } as unknown as SubgraphView;
    const types = new Map([['src:value', 'STRING'], ['out:value', 'STRING']]);
    const { result } = renderHook(() => useConnections({
      view, objectInfo: catalogue, outTypeByNodeOutput: types, inTypeByNodeInput: types, screenToFlow: point => point, onPushHistory: vi.fn(),
    }));
    const handle = { id: 'value', nodeId: 'src', type: 'source', position: 'right', x: 0, y: 0, width: 10, height: 10 };

    act(() => result.current.onConnectEnd(new MouseEvent('mouseup'), {
      isValid: false, from: { x: 0, y: 0 }, to: null, fromPosition: 'right', toPosition: 'right', pointer: { x: 0, y: 0 },
      fromNode: { id: 'src' }, fromHandle: handle, toNode: { id: 'src' }, toHandle: handle,
    } as never));

    expect(getNotificationsSnapshot()).toEqual([]);
  });
});
