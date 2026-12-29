// The Inspector's list of the links into an input that gathers values, beside
// the canvas on a real tab with its real undo history: what it shows is the
// order of the run, and each button is one undo step.
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { getDefaultStore } from 'jotai';
import { useRef, useState } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useCanvasEditing } from '../app/useCanvasEditing';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import InspectorPanel from '../features/inspector/InspectorPanel';
import { inspectorTabAtom } from '../features/inspector/inspectorState';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
import { getSubgraphPorts } from '../utils/subgraphView';
import { measureCanvasInTests } from './helpers/canvasHarness';
import { installTestCommands, type TestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const catalogue: ObjectInfo = Object.fromEntries(([
  { id: 'source', display_name: 'Source', category: 'input', input_types: {}, return_names: ['file_path'], return_types: ['FILE'] },
  {
    id: 'report', display_name: 'Report', category: 'reporting',
    input_types: { optional: {
      tables: { type: 'FILE', multiple: true }, one: { type: 'FILE' },
      labels: { type: 'STRING', multiple: true, default: '' }, title: { type: 'STRING', default: 'T' },
    } },
    return_names: ['page'], return_types: ['HTML_REPORT'],
  },
] satisfies NodeMetadata[]).map(meta => [meta.id, meta]));

const node = (id: string, type = 'source', extra: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type, position: [0, 0], params: {}, ui: { title: `Step ${id}` }, ...extra });
const link = (from: string, input = 'tables'): WorkflowEdge => (
  { id: `${from}-${input}`, from: { node: from, output: 'file_path' }, to: { node: 'report', input } });

type Editor = ReturnType<typeof useWorkflow> & { history: ReturnType<typeof useCanvasEditing>['history']; canvas: WorkflowCanvasRef | null };
const api: { current: Editor | null } = { current: null };

function EditorWithInspector() {
  const editor = useWorkflow();
  const [owner] = useState(() => ({}));
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const { canvasProps, history } = useCanvasEditing({
    owner, workflow: editor.activeWorkflow, objectInfo: catalogue, canvasRef,
    edit: partial => editor.editWorkflow(editor.activeIndex, partial),
  });
  api.current = { ...editor, history, get canvas() { return canvasRef.current; } };
  return (
    <>
      <WorkflowCanvas ref={canvasRef} {...canvasProps} />
      <InspectorPanel host={{ objectInfo: catalogue, focusNode: vi.fn() }} onClose={vi.fn()} />
    </>
  );
}

const store = getDefaultStore();
let commands: TestCommands;

beforeAll(() => { Element.prototype.scrollIntoView ??= () => undefined; });
beforeEach(async () => {
  localStorage.clear();
  await setLanguage('en');
  store.set(resetSubgraphNavAtom);
  store.set(inspectorTabAtom, 'parameters');
  commands = installTestCommands({ get canvas() { return api.current?.canvas ?? null; } } as Parameters<typeof installTestCommands>[0]);
});
afterEach(() => commands.dispose());

const links = () => api.current!.activeWorkflow.edges;
const order = (input = 'tables') => links().filter(edge => edge.to.input === input).map(edge => edge.from.node).join(' ');
const list = (name = 'Links into Tables') => screen.getByRole('region', { name });
/** The rows as they read: place, source and output. */
const rows = (name?: string) => within(list(name)).getAllByRole('listitem').map(row => row.textContent);
const button = (name: string) => screen.getByRole('button', { name });

async function open(edges: WorkflowEdge[], nodes = [node('a'), node('b'), node('c'), node('report', 'report')], enter?: string) {
  render(<EditorWithInspector />);
  act(() => { api.current!.addWorkflow({ id: 'wf', version: '2.0', app: 'bionodulo', name: 'Report', description: '', nodes, edges, outputs: {} }); });
  if (enter) act(() => api.current!.canvas!.actions.enterSubgraph(enter));
  const shown = enter ? `${enter}.report` : 'report';
  await waitFor(() => expect(document.querySelector(`.react-flow__node[data-id="${shown}"]`)).not.toBeNull());
  act(() => requestNodeSelection([shown]));
  // The outline goes once the canvas has published the selection.
  await screen.findByRole('tab', { name: 'Parameters' });
}

describe('the links into an input that gathers', () => {
  it('stand above the parameters, in the order of the run, by source and output', async () => {
    await open([link('c'), link('a'), link('b')]);
    expect(rows()).toEqual(['1Step cFile path', '2Step aFile path', '3Step bFile path']);
    const search = screen.getByRole('searchbox');
    expect(list().compareDocumentPosition(search) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(button('Move Step c up in the list')).toBeDisabled();
    expect(button('Move Step b down in the list')).toBeDisabled();
    expect(button('Move Step a up in the list')).toBeEnabled();
  });

  it('move up and down as one undo step each, and the keyboard stays on the row', async () => {
    const user = userEvent.setup();
    await open([link('a'), link('b'), link('c')]);

    act(() => button('Move Step c up in the list').focus());
    await user.keyboard('{Enter}');
    expect(order()).toBe('a c b');
    expect(button('Move Step c up in the list')).toHaveFocus();
    await user.keyboard(' ');
    expect(order()).toBe('c a b');
    // First now: up is off, so the focus is on its other button, and Tab goes on from there.
    expect(button('Move Step c up in the list')).toBeDisabled();
    expect(button('Move Step c down in the list')).toHaveFocus();
    await user.tab();
    expect(button('Remove the link from Step c')).toHaveFocus();

    act(() => { api.current!.history.undo(); });
    expect(order()).toBe('a c b');
    act(() => { api.current!.history.undo(); });
    expect(order()).toBe('a b c');
    expect(rows()).toEqual(['1Step aFile path', '2Step bFile path', '3Step cFile path']);
    expect(api.current!.history.canUndo()).toBe(false);
    act(() => { api.current!.history.redo(); });
    expect(order()).toBe('a c b');
  });

  it('go one at a time, and with one left there is no list and the keyboard goes to the search box', async () => {
    const user = userEvent.setup();
    await open([link('a'), link('b'), link('c')]);
    await user.click(button('Remove the link from Step b'));
    expect(order()).toBe('a c');
    expect(button('Remove the link from Step c')).toHaveFocus();
    act(() => { api.current!.history.undo(); });
    expect(order()).toBe('a b c');
    await user.click(button('Remove the link from Step b'));
    await user.click(button('Remove the link from Step c'));
    expect(screen.queryByRole('region', { name: 'Links into Tables' })).toBeNull();
    expect(screen.getByRole('searchbox')).toHaveFocus();
  });

  it('have no list with one link, nor for an input for one value', async () => {
    await open([link('a'), link('a', 'one'), link('b', 'one')]);
    expect(screen.queryByRole('region', { name: /^Links into/ })).toBeNull();
  });

  it('of a parameter say in its row how many there are', async () => {
    await open([link('a', 'labels'), link('b', 'labels'), link('c')]);
    expect(rows('Links into Labels')).toHaveLength(2);
    expect(screen.getByText('Set by 2 links, listed above')).toBeInTheDocument();
    act(() => api.current!.canvas!.actions.removeEdge('b-labels'));
    expect(screen.getByText('Set by the link from Step a (File path)')).toBeInTheDocument();
  });

  it('inside a subgraph start with the ports that lead there, which have no buttons', async () => {
    const user = userEvent.setup();
    const inner = { nodes: [node('a'), node('b'), node('report', 'report')], edges: [link('a'), link('b')] };
    const host = node('sub', 'subgraph', { params: {
      workflow: inner, input_ports: [{ name: 'lane', type: 'FILE', innerNodeId: 'report', innerSlot: 'tables' }], output_ports: [],
    } });
    await open([], [host], 'sub');
    expect(rows()).toEqual(['1Subgraph inputslane', '2Step aFile path', '3Step bFile path']);
    expect(within(within(list()).getAllByRole('listitem')[0]).queryAllByRole('button')).toEqual([]);
    expect(button('Move Step a up in the list')).toBeDisabled();

    await user.click(button('Move Step b up in the list'));
    const sub = api.current!.activeWorkflow.nodes[0];
    expect((sub.params.workflow as { edges: WorkflowEdge[] }).edges.map(edge => edge.from.node)).toEqual(['b', 'a']);
    expect(getSubgraphPorts(sub, 'input_ports')).toHaveLength(1);
    expect(rows()).toEqual(['1Subgraph inputslane', '2Step bFile path', '3Step aFile path']);
  });
});

describe('the ports of a node with such inputs', () => {
  it('are marked on the canvas, a parameter\'s connection point too, and no others', async () => {
    await open([link('a', 'labels'), link('b', 'labels')]);
    const marked = () => Array.from(document.querySelectorAll<HTMLElement>('.react-flow__handle[data-gathers]')).map(handle => handle.dataset.port);
    await waitFor(() => expect(marked()).toEqual(['in:tables', 'in:labels']));
  });

  it('keep every link drawn when the node is collapsed', async () => {
    await open([link('a'), link('b'), link('c')]);
    await waitFor(() => expect(document.querySelectorAll('.react-flow__edge')).toHaveLength(3));
    act(() => api.current!.canvas!.actions.toggleCollapse(['report']));
    await waitFor(() => expect(document.querySelector('[data-node-id="report"]')).toHaveClass('bio-node-collapsed'));
    expect(document.querySelectorAll('.react-flow__edge')).toHaveLength(3);
  });
});
