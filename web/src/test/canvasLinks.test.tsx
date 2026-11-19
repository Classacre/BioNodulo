import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { getSetting, setSetting } from '../settings/store';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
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

function canvas(objectInfo: ObjectInfo) {
  return <WorkflowCanvas nodes={nodes} edges={edges} objectInfo={objectInfo} workflowId="stored" workflowName="Stored"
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
