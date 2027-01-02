// Typing in node fields: a commit must not take the focus or the next click
// away, and the keyboard moves between the fields of one node.
//
// What went wrong (live session a, B4.1 and B4.2): committing a field rebuilt
// React Flow nodes without their measurement. React Flow hides a node until it
// has measured it again (visibility: hidden), and a hidden control cannot take
// the focus or a click: the first click after a commit was lost and Tab sent
// the focus to the page. Every node was rebuilt that way on every commit then;
// now only the edited node is, with its measurement, except when its handles
// change: a value that shows or hides other parameters rebuilt it without one.
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { useState } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import NodeWidgets from '../components/canvas/NodeWidgets';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { canvasLowDetailAtom } from '../components/canvas/ZoomLod';
import { BioNodeActionsContext, type BioNodeActions } from '../components/canvas/bioNodeActions';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
import { partitionParams } from '../utils/paramVisibility';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const objectInfo: ObjectInfo = {
  text: {
    id: 'text', display_name: 'Text', category: 'primitive',
    input_types: { required: { value: { type: 'STRING', default: '', multiline: true } } },
    return_names: ['value'], return_types: ['STRING'],
  },
  show: {
    id: 'show', display_name: 'Show', category: 'utils',
    input_types: { required: { value: { type: '*' } }, optional: { show_type: { type: 'BOOLEAN', default: true } } },
    return_names: ['value'], return_types: ['STRING'],
  },
  // Its mode shows a second field.
  query: {
    id: 'query', display_name: 'Query', category: 'utils',
    input_types: { optional: {
      mode: { type: 'STRING', options: ['simple', 'regex'], default: 'simple' },
      pattern: { type: 'STRING', default: '', displayOptions: { show: { mode: ['regex'] } } },
    } },
    return_names: ['result'], return_types: ['STRING'],
  },
};

// jsdom has no layout. Give the pane and every node a size and report it as
// soon as React Flow observes a node, so nodes are measured as in a browser.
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
afterEach(cleanup);

/** The editor around the canvas: it keeps the nodes the canvas hands up. */
function Editor({ initial, changes }: { initial: WorkflowNode[]; changes: WorkflowNode[][] }) {
  const [nodes, setNodes] = useState(initial);
  return <WorkflowCanvas nodes={nodes} edges={[]} objectInfo={objectInfo} workflowId="focus" workflowName="Focus"
    onNodesChange={next => { changes.push(next); setNodes(next); }} onEdgesChange={vi.fn()} onPushHistory={vi.fn()}
    snapToGrid={false} showMinimap={false} />;
}

const nodeElement = (container: HTMLElement, id: string) => container.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!;
const fieldIn = (container: HTMLElement, id: string, key: string) =>
  container.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"] [data-widget="${key}"] :is(input, select, textarea)`)!;

async function measured(container: HTMLElement, ids: string[]) {
  await waitFor(() => { for (const id of ids) expect(nodeElement(container, id)).toHaveStyle({ visibility: 'visible' }); });
}

describe('a commit on blur', () => {
  it('lets the first click after typing in a multi-line field reach a control in another node', async () => {
    const changes: WorkflowNode[][] = [];
    const view = render(<Editor changes={changes} initial={[
      { id: 'a', type: 'text', position: [0, 0], params: {} },
      { id: 'b', type: 'show', position: [300, 0], params: {} },
    ]} />);
    await measured(view.container, ['a', 'b']);
    const textarea = fieldIn(view.container, 'a', 'value');
    const checkbox = fieldIn(view.container, 'b', 'show_type') as HTMLInputElement;
    act(() => textarea.focus());
    fireEvent.change(textarea, { target: { value: 'x' } });

    // Pressing on the checkbox moves the focus to it, which commits the text.
    fireEvent.pointerDown(checkbox);
    fireEvent.mouseDown(checkbox);
    act(() => checkbox.focus());
    expect(changes.at(-1)?.find(node => node.id === 'a')?.params.value).toBe('x');

    // Neither node was hidden for a new measurement: the click lands.
    expect(nodeElement(view.container, 'a')).toHaveStyle({ visibility: 'visible' });
    expect(nodeElement(view.container, 'b')).toHaveStyle({ visibility: 'visible' });
    expect(fieldIn(view.container, 'b', 'show_type')).toBe(checkbox);
    expect(document.activeElement).toBe(checkbox);
    fireEvent.click(checkbox);
    expect(changes.at(-1)?.find(node => node.id === 'b')?.params.show_type).toBe(false);
  });

  it('keeps a node measured, and its field focused, when a value shows another parameter', async () => {
    const changes: WorkflowNode[][] = [];
    const view = render(<Editor changes={changes} initial={[{ id: 'q', type: 'query', position: [0, 0], params: {} }]} />);
    await measured(view.container, ['q']);
    const mode = fieldIn(view.container, 'q', 'mode');
    act(() => mode.focus());

    fireEvent.change(mode, { target: { value: 'regex' } });

    expect(fieldIn(view.container, 'q', 'pattern')).not.toBeNull();
    expect(nodeElement(view.container, 'q')).toHaveStyle({ visibility: 'visible' });
    expect(fieldIn(view.container, 'q', 'mode')).toBe(mode);
    expect(document.activeElement).toBe(mode);
  });
});

// Zoomed out, a node body mounts the connection points of its linked
// parameters only, so a node measured then has no bounds for the others.
describe('a link made while zoomed out', () => {
  afterEach(() => { getDefaultStore().set(canvasLowDetailAtom, false); });

  it('marks the canvas host with its level as soon as the canvas is there', async () => {
    const view = render(<Editor changes={[]} initial={[{ id: 'a', type: 'text', position: [0, 0], params: {} }]} />);
    await measured(view.container, ['a']);
    expect(view.container.querySelector('.workflow-canvas-host')).toHaveAttribute('data-lod', 'high');
  });

  it('is drawn when it ends on a shown parameter of a node measured while zoomed out', async () => {
    const api: { addNode?: (node: WorkflowNode) => void; setEdges?: (edges: WorkflowEdge[]) => void } = {};
    function LinkEditor() {
      const [nodes, setNodes] = useState<WorkflowNode[]>([{ id: 'a', type: 'text', position: [0, 0], params: { value: 'x' } }]);
      const [edges, setEdges] = useState<WorkflowEdge[]>([]);
      api.addNode = node => setNodes(previous => [...previous, node]);
      api.setEdges = setEdges;
      return <WorkflowCanvas nodes={nodes} edges={edges} objectInfo={objectInfo} workflowId="lod" workflowName="Zoomed out"
        onNodesChange={setNodes} onEdgesChange={setEdges} onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />;
    }
    const view = render(<LinkEditor />);
    await measured(view.container, ['a']);
    act(() => getDefaultStore().set(canvasLowDetailAtom, true));
    act(() => api.addNode!({ id: 'b', type: 'text', position: [300, 0], params: {} }));
    await measured(view.container, ['b']);
    const pointOf = (key: string) => nodeElement(view.container, 'b').querySelector(`[data-port="in:${key}"]`);
    expect(pointOf('value')).toBeNull();
    const logged = vi.spyOn(console, 'error');

    act(() => api.setEdges!([{ id: 'a-b', from: { node: 'a', output: 'value' }, to: { node: 'b', input: 'value' } }]));

    await waitFor(() => expect(view.container.querySelector('.react-flow__edge[data-id="a-b"]')).not.toBeNull());
    expect(pointOf('value')).not.toBeNull();
    // React Flow never looked for the link's end among bounds that lack it (error 008).
    expect(logged.mock.calls.map(call => String(call[1] ?? call[0]))).not.toContainEqual(expect.stringContaining('[008]'));
    logged.mockRestore();
  });
});

// The keyboard in a node body, without the canvas around it.
const form: NodeMetadata = {
  id: 'form', display_name: 'Form', category: 'utils',
  input_types: { optional: {
    first: { type: 'STRING', default: '' },
    notes: { type: 'STRING', default: '', multiline: true },
    count: { type: 'INT', default: 3 },
    last: { type: 'STRING', default: 'z' },
  } },
};

function body(params: Record<string, unknown> = {}) {
  const setParam = vi.fn();
  const actions = { setParam, setParamsExpanded: vi.fn() } as unknown as BioNodeActions;
  render(<ReactFlowProvider><BioNodeActionsContext.Provider value={actions}>
    <NodeWidgets nodeId="n" meta={form} params={params} linked={[]} layers={partitionParams(form, params, [], 'compact')} expanded={undefined} />
  </BioNodeActionsContext.Provider></ReactFlowProvider>);
  return { setParam };
}

const field = (label: string) => screen.getByLabelText(label);

describe('the keyboard in a node body', () => {
  it('moves with Tab to the next field of the node and with Shift+Tab back, round the node', () => {
    body();
    act(() => field('First').focus());
    fireEvent.keyDown(field('First'), { key: 'Tab' });
    expect(field('Notes')).toHaveFocus();
    fireEvent.keyDown(field('Notes'), { key: 'Tab' });
    expect(field('Count')).toHaveFocus();
    fireEvent.keyDown(field('Count'), { key: 'Tab', shiftKey: true });
    expect(field('Notes')).toHaveFocus();
    fireEvent.keyDown(field('Notes'), { key: 'Tab' });
    fireEvent.keyDown(field('Count'), { key: 'Tab' });
    fireEvent.keyDown(field('Last'), { key: 'Tab' });
    expect(field('First')).toHaveFocus();
    fireEvent.keyDown(field('First'), { key: 'Tab', shiftKey: true });
    expect(field('Last')).toHaveFocus();
  });

  it('goes on with Tab to what a run left on the step, and back from the first field to the header', () => {
    const params = {};
    render(<ReactFlowProvider><BioNodeActionsContext.Provider value={{} as BioNodeActions}>
      <div className="bio-node">
        <div className="bio-node-header"><button>eye</button></div>
        <NodeWidgets nodeId="n" meta={form} params={params} linked={[]} layers={partitionParams(form, params, [], 'compact')} expanded={undefined} />
        <div className="bio-node-results"><button>genes.tsv</button><button>Next result</button></div>
      </div>
    </BioNodeActionsContext.Provider></ReactFlowProvider>);
    act(() => field('Last').focus());
    fireEvent.keyDown(field('Last'), { key: 'Tab' });
    expect(screen.getByText('genes.tsv')).toHaveFocus();
    act(() => field('First').focus());
    fireEvent.keyDown(field('First'), { key: 'Tab', shiftKey: true });
    expect(screen.getByText('eye')).toHaveFocus();
  });

  it('commits a typed value when Tab leaves its field', () => {
    const { setParam } = body();
    act(() => field('First').focus());
    fireEvent.change(field('First'), { target: { value: 'reads' } });
    fireEvent.keyDown(field('First'), { key: 'Tab' });
    expect(setParam).toHaveBeenCalledExactlyOnceWith('n', 'first', 'reads', true);
    expect(field('Notes')).toHaveFocus();
  });

  it('commits with Enter in a one-line field and leaves it for no other field; Enter in a text box is a new line', () => {
    const { setParam } = body();
    act(() => field('First').focus());
    fireEvent.change(field('First'), { target: { value: 'reads' } });
    fireEvent.keyDown(field('First'), { key: 'Enter' });
    expect(setParam).toHaveBeenCalledExactlyOnceWith('n', 'first', 'reads', true);
    expect(document.activeElement).toBe(document.body);
    act(() => field('Notes').focus());
    fireEvent.keyDown(field('Notes'), { key: 'Enter' });
    expect(field('Notes')).toHaveFocus();
  });

  it('puts back what a field held when it was focused with Escape, and leaves it', () => {
    const { setParam } = body({ last: 'kept' });
    act(() => field('Last').focus());
    fireEvent.change(field('Last'), { target: { value: 'typed' } });
    fireEvent.keyDown(field('Last'), { key: 'Escape' });
    expect(field('Last')).toHaveValue('kept');
    expect(field('Last')).not.toHaveFocus();
    expect(setParam).not.toHaveBeenCalled();
  });
});
