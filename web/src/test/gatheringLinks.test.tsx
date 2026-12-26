// Several links into one input: what a drawn, moved, pasted or removed link
// does to the others of an input that gathers values, and that an input for
// one value still gives its link up. The canvas's link handlers run on a real
// tab with its real undo history, so what is checked is what the run and the
// next session get.
import { act, renderHook } from '@testing-library/react';
import { ReactFlowProvider, type Connection, type Edge as RFEdge } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { useMemo, useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useCanvasEditing } from '../app/useCanvasEditing';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { instantiate, serializeSelection } from '../components/canvas/clipboard';
import '../components/canvas/hooks/regroup';
import { useConnections } from '../components/canvas/hooks/useConnections';
import { useLinkEdits } from '../components/canvas/hooks/useLinkEdits';
import { useSubgraphView } from '../components/canvas/hooks/useSubgraphView';
import { boundaryOfCut, restoreBoundary } from '../components/canvas/model/cutBoundary';
import { nodeForLink } from '../features/canvasInput/connectNewNode';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { enterSubgraphAtom, resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { inputGathers } from '../utils/inputLinks';
import { ADD_PORT_HANDLE, IO_INPUTS_TYPE, getSubgraphPorts, writeViewBack } from '../utils/subgraphView';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const catalogue: ObjectInfo = Object.fromEntries(([
  {
    id: 'source', display_name: 'Source', category: 'input', input_types: {},
    return_names: ['file', 'text'], return_types: ['FILE', 'STRING'],
  },
  {
    id: 'report', display_name: 'Report', category: 'reporting',
    input_types: { optional: { images: { type: 'FILE', multiple: true }, tables: { type: 'FILE', multiple: true } } },
    return_names: ['page'], return_types: ['HTML_REPORT'],
  },
  {
    id: 'single', display_name: 'Single', category: 'utils', input_types: { required: { file: { type: 'FILE' } } },
    return_names: ['out'], return_types: ['FILE'],
  },
] satisfies NodeMetadata[]).map(meta => [meta.id, meta]));

const node = (id: string, type = 'source'): WorkflowNode => ({ id, type, position: [0, 0], params: {}, ui: { title: id.toUpperCase() } });
const link = (from: string, to = 'report', input = 'tables', order?: number): WorkflowEdge => ({
  id: `${from}-${to}-${input}`, from: { node: from, output: 'file' }, to: { node: to, input }, ...(order === undefined ? {} : { order }),
});
const NODES = [...['a', 'b', 'c', 'd'].map(id => node(id)), node('report', 'report'), node('one', 'single')];

const store = getDefaultStore();

function useBench() {
  const editor = useWorkflow();
  const [owner] = [useMemo(() => ({}), [])];
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const { canvasProps, history } = useCanvasEditing({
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
      for (const [name, spec] of Object.entries({ ...meta?.input_types?.required, ...meta?.input_types?.optional })) inputs.set(`${id}:${name}`, spec.type);
    }
    return { outputs, inputs };
  }, [view.nodes]);
  const connections = useConnections({
    view, objectInfo: catalogue, onPushHistory, screenToFlow: point => point,
    outTypeByNodeOutput: types.outputs, inTypeByNodeInput: types.inputs,
  });
  return { editor, history, view, connections, edits: useLinkEdits(view, onPushHistory) };
}

function open(workflow: Partial<Workflow> = {}) {
  const { result } = renderHook(() => useBench(), { wrapper: ReactFlowProvider });
  act(() => {
    result.current.editor.addWorkflow({
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'Report', description: '', nodes: NODES, edges: [], outputs: {}, ...workflow,
    });
  });
  const tab = () => result.current.editor.activeWorkflow;
  const shown = (edges: readonly WorkflowEdge[], to: string, input: string) => edges
    .filter(edge => edge.to.node === to && edge.to.input === input).map(edge => edge.from.node).join(' ');
  return {
    get now() { return result.current; },
    tab,
    /** The sources of an input's links in the order of the tab's list, which is the order of the run. */
    links: (to = 'report', input = 'tables') => shown(tab().edges, to, input),
    /** The same on the level on screen. */
    inView: (to: string, input = 'tables') => shown(result.current.view.edges, to, input),
    draw: (source: string, target = 'report', targetHandle = 'tables', sourceHandle = 'file') => act(() => (
      result.current.connections.onConnect({ source, sourceHandle, target, targetHandle } as Connection))),
    /** An end of a link let go of on another port. */
    move: (id: string, to: Partial<Connection>) => act(() => {
      const edge = result.current.view.edges.find(item => item.id === id)!;
      result.current.connections.onReconnectStart();
      result.current.connections.onReconnect({ id } as RFEdge, {
        source: edge.from.node, sourceHandle: edge.from.output, target: edge.to.node, targetHandle: edge.to.input, ...to,
      } as Connection);
      result.current.connections.onReconnectEnd(null, { id } as RFEdge);
    }),
    undo: () => act(() => { result.current.history.undo(); }),
    enter: (nodeId: string) => act(() => store.set(enterSubgraphAtom, { owner: tab().id, level: { nodeId, title: nodeId } })),
  };
}
type Bench = ReturnType<typeof open>;

const messages = () => getNotificationsSnapshot().map(item => String(item.title));
/** Presses the button of the message on screen that has this label. */
function press(label: string) {
  const action = getNotificationsSnapshot().flatMap(item => item.actions).find(item => item.label === label);
  expect(action, `no button "${label}"`).toBeDefined();
  act(() => action!.onClick(''));
}
const REPLACED = /^Replaced the link/;

beforeEach(async () => {
  localStorage.clear();
  await setLanguage('en');
  store.set(resetSubgraphNavAtom);
});
afterEach(() => {
  act(() => dismissAllNotifications());
});

describe('drawing a link', () => {
  it.each([['without a place, as a stored file has it', undefined], ['with a place', 3]])('into an input that gathers stays behind the first one, %s', (_, order) => {
    const bench = open({ edges: [link('d', 'report', 'tables', order)] });
    bench.draw('a');
    expect(bench.links()).toBe('d a');
    bench.draw('b');
    expect(bench.links()).toBe('d a b');
    // One undo step each, and the tab is as it was opened after both.
    bench.undo();
    expect(bench.links()).toBe('d a');
    bench.undo();
    expect(bench.links()).toBe('d');
    expect(bench.now.history.canUndo()).toBe(false);
  });

  it('that is there already changes nothing and adds no step', () => {
    const bench = open({ edges: [link('d'), link('a')] });
    const before = bench.tab().edges;
    bench.draw('d');
    expect(bench.tab().edges).toBe(before);
    expect(bench.now.history.canUndo()).toBe(false);
    expect(messages()).toEqual([]);
  });

  it('into an input for one value replaces the link there, with a message and Undo', () => {
    const bench = open({ edges: [link('a', 'one', 'file')] });
    bench.draw('b', 'one', 'file');
    expect(bench.links('one', 'file')).toBe('b');
    expect(messages()).toEqual(['Replaced the link from A (file)']);
    press('Undo');
    expect(bench.links('one', 'file')).toBe('a');
  });

  it('that does not fit warns each time, and the warning\'s Undo takes back only that link', () => {
    const bench = open({ edges: [link('d')] });
    bench.draw('a', 'report', 'tables', 'text');
    expect(messages()).toContain('Unusual connection');
    bench.draw('b', 'report', 'tables', 'text');
    expect(bench.links()).toBe('d a b');
    press('Undo');
    expect(bench.links()).toBe('d a');
  });
});

describe('the message about a second link', () => {
  it('comes with the second one and offers to keep only the new one, as one step', () => {
    const bench = open();
    bench.draw('d');
    expect(messages()).toEqual([]);
    bench.draw('a');
    expect(messages()).toEqual(['Tables now has 2 links, used in the order they were drawn']);
    press('Keep only the new one');
    expect(bench.links()).toBe('a');
    bench.undo();
    expect(bench.links()).toBe('d a');
  });

  it('goes with the third one, which it does not speak of', () => {
    const bench = open({ edges: [link('d')] });
    bench.draw('a');
    bench.draw('b');
    expect(messages()).toEqual([]);
  });

  it('keeps nothing when the new link was taken back meanwhile', () => {
    const bench = open({ edges: [link('d')] });
    bench.draw('a');
    const [{ actions }] = getNotificationsSnapshot();
    bench.undo();
    act(() => actions[0].onClick(''));
    expect(bench.links()).toBe('d');
  });
});

describe('moving the end of a link', () => {
  const three = () => open({ edges: [link('a'), link('b'), link('c')] });

  it('to another source keeps its place among the links', () => {
    const bench = three();
    bench.move('b-report-tables', { source: 'd' });
    expect(bench.links()).toBe('a d c');
    expect(messages()).toEqual([]);
    bench.undo();
    expect(bench.links()).toBe('a b c');
  });

  it('to another input that gathers puts it behind the links there, and Undo puts it back in its place', () => {
    const bench = open({ edges: [link('a'), link('b'), link('c'), link('d', 'report', 'images')] });
    bench.move('b-report-tables', { targetHandle: 'images' });
    expect(bench.links()).toBe('a c');
    expect(bench.links('report', 'images')).toBe('d b');
    bench.undo();
    expect(bench.links()).toBe('a b c');
    expect(bench.links('report', 'images')).toBe('d');
  });

  it('to an input for one value replaces the link there; the message\'s Undo puts both back in their places', () => {
    const bench = open({ edges: [link('a'), link('b'), link('c'), link('d', 'one', 'file')] });
    bench.move('b-report-tables', { target: 'one', targetHandle: 'file' });
    expect(bench.links('one', 'file')).toBe('b');
    expect(messages()[0]).toMatch(REPLACED);
    press('Undo');
    expect(bench.links()).toBe('a b c');
    expect(bench.links('one', 'file')).toBe('d');
  });

  it('onto a link that is there already leaves one of the two, in its place', () => {
    const bench = three();
    bench.move('c-report-tables', { source: 'a' });
    expect(bench.links()).toBe('a b');
    expect(messages()).toEqual([]);
  });

  it('onto a link of another input that is there already leaves one of the two as well', () => {
    const bench = open({ edges: [link('a'), link('b'), link('a', 'report', 'images')] });
    bench.move('a-report-images', { targetHandle: 'tables' });
    expect(bench.links()).toBe('a b');
    expect(bench.links('report', 'images')).toBe('');
    expect(messages()).toEqual([]);
  });

  it('to empty canvas removes only that link', () => {
    const bench = three();
    act(() => {
      bench.now.connections.onReconnectStart();
      bench.now.connections.onReconnectEnd(null, { id: 'b-report-tables' } as RFEdge);
    });
    expect(bench.links()).toBe('a c');
  });
});

describe('a link let go of on the body of a node', () => {
  const elementFromPoint = document.elementFromPoint;
  afterEach(() => { document.elementFromPoint = elementFromPoint; });

  function drop(bench: Bench, source: string, target: string, handle = 'file') {
    const element = document.createElement('div');
    element.className = 'react-flow__node';
    element.dataset.id = target;
    document.elementFromPoint = () => element;
    act(() => bench.now.connections.onConnectEnd(new MouseEvent('mouseup'), {
      isValid: null, toHandle: null, toNode: null, fromNode: { id: source }, fromHandle: { id: handle, nodeId: source, type: 'source' },
    } as never));
  }

  it('goes to a free input first, then joins the links of one that gathers', () => {
    const bench = open();
    drop(bench, 'a', 'report');
    drop(bench, 'b', 'report');
    drop(bench, 'c', 'report');
    expect(bench.links('report', 'images')).toBe('a c');
    expect(bench.links()).toBe('b');
    // The very link images holds goes to the other input; with both holding it none is free.
    drop(bench, 'a', 'report');
    expect(bench.links()).toBe('b a');
    drop(bench, 'a', 'report');
    expect(messages()).toContain('No free input on REPORT accepts FILE');
    expect(bench.links('report', 'images')).toBe('a c');
  });

  it('is refused by a node whose only fitting input takes one value and has it', () => {
    const bench = open({ edges: [link('a', 'one', 'file')] });
    drop(bench, 'b', 'one');
    expect(bench.links('one', 'file')).toBe('a');
    expect(messages()).toEqual(['No free input on ONE accepts FILE']);
  });
});

describe('the other edits of a link', () => {
  it('a reroute in the middle one keeps its place', () => {
    const bench = open({ edges: [link('a'), link('b'), link('c')] });
    act(() => bench.now.edits.insertReroute('b-report-tables', { x: 0, y: 0 }));
    const [, middle] = bench.links().split(' ');
    expect(bench.links()).toMatch(/^a reroute_\w+ c$/);
    expect(bench.links(middle, 'input')).toBe('b');
  });

  it('another order is one step, gives every link a new place, and is none when it is the same', () => {
    const bench = open({ edges: [link('a'), link('b'), link('c')] });
    act(() => bench.now.edits.orderLinks(['a-report-tables', 'b-report-tables', 'c-report-tables']));
    expect(bench.now.history.canUndo()).toBe(false);
    act(() => bench.now.edits.orderLinks(['b-report-tables', 'a-report-tables', 'c-report-tables']));
    expect(bench.links()).toBe('b a c');
    expect(bench.tab().edges.map(edge => edge.order)).toEqual([3, 4, 5]);
    bench.undo();
    expect(bench.links()).toBe('a b c');
    expect(bench.now.history.canUndo()).toBe(false);
  });

  it('a link that came in since the order was asked for stays behind the others; one that went is passed over', () => {
    const bench = open({ edges: [link('a'), link('b'), link('c')] });
    act(() => bench.now.edits.orderLinks(['gone', 'c-report-tables', 'a-report-tables']));
    expect(bench.links()).toBe('c a b');
  });

  it('removing one leaves the others', () => {
    const bench = open({ edges: [link('a'), link('b'), link('c')] });
    act(() => bench.now.edits.removeEdge('b-report-tables'));
    expect(bench.links()).toBe('a c');
  });
});

describe('a node made for a link from an input that gathers', () => {
  it('comes behind the links it has, and takes over the link of an input for one value', () => {
    const edges = [link('a'), link('b')];
    const pending = { nodeId: 'report', handleId: 'tables', handleType: 'target' as const, dataType: 'FILE' };
    const joined = nodeForLink(catalogue.source, { x: 0, y: 0 }, pending, { prefix: '', edges, gathers: true });
    expect(joined.edges.map(edge => [edge.from.node, edge.order])).toEqual([['a', 0], ['b', 1], [joined.node.id, 2]]);
    const replaced = nodeForLink(catalogue.source, { x: 0, y: 0 }, pending, { prefix: '', edges });
    expect(replaced.edges.map(edge => edge.from.node)).toEqual([replaced.node.id]);
  });
});

describe('a copy', () => {
  const edges = [link('a', 'report', 'tables', 0), link('b', 'report', 'tables', 1), link('c', 'report', 'tables', 2)];
  const paste = (from: WorkflowEdge[], picked: string[]) => {
    const payload = serializeSelection(NODES, from, picked)!;
    return { payload, made: instantiate(payload, { x: 0, y: 0 }, { withIncoming: true, canLink: () => true }) };
  };

  it('pasted with its links has them in the order of the original, those from inside the copy between those from outside', () => {
    const bench = open({ edges });
    const { made } = paste(edges, ['b', 'report']);
    const report = made.idMap.get('report')!;
    // Links inside the copy are listed first; the places tell where each belongs.
    expect(made.edges.map(edge => edge.order)).toEqual([1, 0, 2]);
    act(() => bench.now.view.emitView([...bench.now.view.nodes, ...made.nodes], [...bench.now.view.edges, ...made.edges]));
    expect(bench.links(report)).toBe(`a ${made.idMap.get('b')} c`);
    expect(bench.links()).toBe('a b c');
  });

  it('of links that have no place yet takes the places they stand in', () => {
    const { payload } = paste([link('a'), link('b'), link('c')], ['b', 'report']);
    expect([...payload.incoming, ...payload.edges].map(edge => [edge.from.node, edge.order])).toEqual([['a', 0], ['c', 2], ['b', 1]]);
    // A link alone in its input has none to take.
    expect(paste([link('a')], ['a', 'report']).payload.edges[0]).not.toHaveProperty('order');
  });
});

/** The report and three sources inside a subgraph, `ports` leading to the report's tables. */
function hosted(edges: WorkflowEdge[], ports: string[] = [], input = 'tables'): WorkflowNode {
  return {
    ...node('sub', 'subgraph'),
    params: {
      workflow: { nodes: NODES, edges },
      input_ports: ports.map(name => ({ name, type: 'FILE', innerNodeId: input === 'file' ? 'one' : 'report', innerSlot: input })),
      output_ports: [],
    },
  };
}
const innerEdges = (bench: Bench) => (bench.tab().nodes.find(item => item.type === 'subgraph')!.params.workflow as { edges: WorkflowEdge[] }).edges;
const inside = (bench: Bench) => innerEdges(bench).map(edge => edge.from.node).join(' ');
const PANEL = `sub.${IO_INPUTS_TYPE}`;

describe('inside a subgraph', () => {
  function enter(edges: WorkflowEdge[], ports?: string[], input?: string) {
    const bench = open({ nodes: [node('x'), hosted(edges, ports, input)], edges: [] });
    bench.enter('sub');
    return bench;
  }

  it('a second link joins, one step, and a removed one that comes back takes its place', () => {
    const bench = enter([link('a'), link('b')]);
    bench.draw('sub.c', 'sub.report');
    expect(inside(bench)).toBe('a b c');
    bench.move('sub.b-report-tables', { target: 'sub.one', targetHandle: 'file' });
    bench.draw('sub.d', 'sub.one', 'file');
    expect(bench.inView('sub.one', 'file')).toBe('sub.d');
    // The message's Undo brings the replaced link back; then the draw and the move are undone.
    press('Undo');
    expect(bench.inView('sub.one', 'file')).toBe('sub.b');
    bench.undo();
    bench.undo();
    bench.undo();
    expect(inside(bench)).toBe('a b c');
  });

  it('the message\'s Undo puts a moved link back in its place', () => {
    const bench = enter([link('a'), link('b'), link('c'), link('d', 'one', 'file')]);
    bench.move('sub.b-report-tables', { target: 'sub.one', targetHandle: 'file' });
    expect(messages()[0]).toMatch(REPLACED);
    press('Undo');
    expect(innerEdges(bench).filter(edge => edge.to.input === 'tables').map(edge => edge.from.node)).toEqual(['a', 'b', 'c']);
  });

  it('a paste with links stands in order there too', () => {
    const bench = enter([link('a'), link('b'), link('c')]);
    const { view } = bench.now;
    const payload = serializeSelection(view.nodes, view.edges, ['sub.b', 'sub.report'], { prefix: 'sub.' })!;
    const made = instantiate(payload, { x: 0, y: 0 }, { withIncoming: true, path: ['sub'], canLink: () => true });
    act(() => view.emitView([...view.nodes, ...made.nodes], [...view.edges, ...made.edges]));
    const report = made.idMap.get('report')!.slice('sub.'.length);
    const pasted = innerEdges(bench).filter(edge => edge.to.node === report).map(edge => edge.from.node);
    expect(pasted).toEqual(['a', made.idMap.get('b')!.slice('sub.'.length), 'c']);
  });

  it('the message about a second link can keep only the new one there too', () => {
    const bench = enter([link('a')]);
    bench.draw('sub.b', 'sub.report');
    press('Keep only the new one');
    expect(inside(bench)).toBe('b');
  });

  it('a link of the inputs panel joins the links inside, and the message offers nothing it could not do', () => {
    const bench = enter([link('a')]);
    bench.draw(PANEL, 'sub.report', 'tables', ADD_PORT_HANDLE);
    expect(inside(bench)).toBe('a');
    expect(getSubgraphPorts(bench.tab().nodes[1], 'input_ports').map(port => port.innerSlot)).toEqual(['tables']);
    expect(messages()).toEqual(['Tables now has 2 links, used in the order they were drawn']);
    expect(getNotificationsSnapshot()[0].actions).toEqual([]);
  });

  it('a link drawn beside one of the panel offers nothing either', () => {
    const bench = enter([], ['p']);
    bench.draw('sub.a', 'sub.report');
    expect(inside(bench)).toBe('a');
    expect(messages()).toEqual(['Tables now has 2 links, used in the order they were drawn']);
    expect(getNotificationsSnapshot()[0].actions).toEqual([]);
  });

  it('a panel link still takes over an input for one value', () => {
    const bench = enter([link('a', 'one', 'file')]);
    bench.draw(PANEL, 'sub.one', 'file', ADD_PORT_HANDLE);
    expect(inside(bench)).toBe('');
    expect(messages()).toEqual([]);
  });

  it('another order changes the links inside only, not the ports', () => {
    const bench = enter([link('a'), link('b')], ['p']);
    act(() => bench.now.edits.orderLinks(['sub.b-report-tables', 'sub.a-report-tables']));
    expect(inside(bench)).toBe('b a');
    expect(getSubgraphPorts(bench.tab().nodes[1], 'input_ports')).toHaveLength(1);
  });

  it('a cut that is pasted beside other links brings its port back to an input that gathers, not to one for one value', () => {
    const gathers = (target: WorkflowNode | undefined, input: string) => inputGathers(target, target && catalogue[target.type], input);
    for (const [input, target, comesBack] of [['tables', 'report', true], ['file', 'one', false]] as const) {
      const root = { nodes: [node('x'), hosted([], ['p'], input)], edges: [link('x', 'sub', 'p')] };
      const boundary = boundaryOfCut(root, ['sub'], new Set([`sub.${target}`]))!;
      // Cut: the node is gone, its port with it. Pasted: a new node, already fed from inside.
      const pasted = { ...node('sub.new', target === 'report' ? 'report' : 'single') };
      const view = [{ ...node('sub.a') }, pasted];
      const emptied = { nodes: [root.nodes[0], { ...root.nodes[1], params: { ...root.nodes[1].params, input_ports: [] } }], edges: [] };
      const after = writeViewBack(emptied.nodes, [], ['sub'], view, [{ ...link('sub.a', 'sub.new', input), id: 'sub.l' }]);
      const restored = restoreBoundary(after, ['sub'], boundary, new Map([[target, 'sub.new']]), gathers);
      expect(getSubgraphPorts(restored.nodes[1], 'input_ports').map(port => port.innerNodeId)).toEqual(comesBack ? ['new'] : []);
      expect(restored.missing).toBe(comesBack ? 0 : 1);
    }
  });
});

/** Both actions load on first use. */
const regrouped = (action: () => void) => act(async () => {
  action();
  await import('../components/canvas/hooks/regroup');
});

describe('making a subgraph of a report and unpacking it', () => {
  it('gives the links their first order again', async () => {
    const bench = open({ edges: [link('c'), link('a'), link('b')] });
    await regrouped(() => bench.now.view.convertSelection(['report', 'one']));
    const host = bench.tab().nodes.find(item => item.type === 'subgraph')!;
    expect(getSubgraphPorts(host, 'input_ports')).toHaveLength(3);
    expect(bench.tab().edges.map(edge => edge.from.node)).toEqual(['c', 'a', 'b']);
    await regrouped(() => bench.now.view.unpackSubgraphNode(host.id));
    expect(bench.links()).toBe('c a b');
  });

  // Inside, the run takes the ports first, in their order, then the links there
  // (test_gathering_inputs.py); unpacked, the report has to get the same list.
  it.each([
    ['the ports before the links inside', ['p', 'q'], [], 'x y c d'],
    ['that also where the links from outside have places of their own', ['p', 'q'], [0, 1], 'x y c d'],
    ['the order of the ports, not of the links onto them', ['q', 'p'], [], 'y x c d'],
  ])('unpacked it keeps %s', async (_, ports, [first, second], expected) => {
    const inner = [link('c', 'report', 'tables', 0), link('d', 'report', 'tables', 1), link('a', 'report', 'images', 4)];
    const bench = open({ nodes: [node('x'), node('y'), hosted(inner, ports)], edges: [link('x', 'sub', 'p', first), link('y', 'sub', 'q', second)] });
    await regrouped(() => bench.now.view.unpackSubgraphNode('sub'));
    expect(bench.links()).toBe(expected);
    expect(bench.tab().edges.filter(edge => edge.to.input === 'tables').map(edge => edge.order)).toEqual([0, 1, 2, 3]);
    // An input no port leads to keeps the places it has.
    expect(bench.tab().edges.find(edge => edge.to.input === 'images')).toEqual(inner[2]);
    // A link drawn next still comes last.
    bench.draw('b');
    expect(bench.links()).toBe(`${expected} b`);
  });

  it('a link drawn inside meanwhile stays behind the ones that came from outside', async () => {
    const bench = open();
    bench.draw('a');
    bench.draw('b');
    // Put in another order, the links have the places 2 and 3; the one drawn inside, behind two ports, gets 2.
    act(() => bench.now.edits.orderLinks(bench.tab().edges.map(edge => edge.id).reverse()));
    await regrouped(() => bench.now.view.convertSelection(['report', 'd']));
    const host = bench.tab().nodes.find(item => item.type === 'subgraph')!;
    bench.enter(host.id);
    bench.draw(`${host.id}.d`, `${host.id}.report`);
    expect(innerEdges(bench).map(edge => [edge.from.node, edge.order])).toEqual([['d', 2]]);
    act(() => store.set(resetSubgraphNavAtom));
    await regrouped(() => bench.now.view.unpackSubgraphNode(host.id));
    expect(bench.links()).toBe('b a d');
  });
});
