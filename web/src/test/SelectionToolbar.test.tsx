import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, type RefObject } from 'react';
import { ReactFlow, ReactFlowProvider, type Node as RFNode } from '@xyflow/react';
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type { CanvasActions, GraphNode, WorkflowCanvasRef } from '../components/canvas/canvasModel';
import SelectionToolbar from '../components/canvas/SelectionToolbar';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import { setLanguage } from '../i18n';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import { CanvasHarness, measureCanvasInTests, trimNode, type HarnessHandle } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const toolbars = () => document.querySelectorAll('[role="toolbar"]');
const buttonNames = () => within(screen.getByRole('toolbar', { name: 'Selection' })).getAllByRole('button').map(button => button.getAttribute('aria-label'));

async function mount() {
  const harness = createRef<HarnessHandle>();
  const canvas: RefObject<HarnessHandle | null> = harness;
  const commands = installTestCommands({
    get canvas() { return canvas.current?.canvas ?? null; },
    get hasSelection() { return (canvas.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
  });
  onTestFinished(commands.dispose);
  const frame = { id: 'g', type: 'group', position: [-40, 300] as [number, number], params: {}, ui: { title: 'Reads', width: 700, height: 260 } };
  const nodes = [trimNode('a', 0, 0), trimNode('b', 400, 0), trimNode('c', 800, 0), frame, trimNode('d', 0, 360, { parentId: 'g' })];
  const view = render(<CanvasHarness ref={harness} nodes={nodes} edges={[]} />);
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  return { view, harness: harness as RefObject<HarnessHandle> };
}

async function select(ids: string[]) {
  act(() => requestNodeSelection(ids));
  await waitFor(() => expect(toolbars()).toHaveLength(1));
}

describe('the selection toolbar', () => {
  beforeEach(async () => {
    await setLanguage('en');
    getDefaultStore().set(resetSubgraphNavAtom);
  });

  it('is not there without a selection, and there is only ever one', async () => {
    await mount();
    expect(toolbars()).toHaveLength(0);
    await select(['a', 'b']);
    expect(toolbars()).toHaveLength(1);
  });

  it('offers one node Run, Rename, Duplicate, Collapse, Bypass, Colour, Delete, the Inspector and More, each with an icon and a tooltip with its shortcut', async () => {
    await mount();
    await select(['a']);

    expect(buttonNames()).toEqual(['Run node', 'Rename', 'Duplicate', 'Collapse', 'Bypass', 'Delete', 'Inspector', 'More']);
    expect(screen.getByLabelText('Change colour')).toHaveAttribute('type', 'color');
    const bar = screen.getByRole('toolbar', { name: 'Selection' });
    for (const button of within(bar).getAllByRole('button')) expect(button.querySelector('svg')).not.toBeNull();
    expect(within(bar).getByRole('button', { name: 'Rename' })).toHaveAttribute('title', 'Rename (F2)');
    expect(within(bar).getByRole('button', { name: 'Duplicate' })).toHaveAttribute('title', 'Duplicate (Ctrl+D)');
    expect(within(bar).getByRole('button', { name: 'Bypass' })).toHaveAttribute('title', 'Bypass (Ctrl+B)');
    expect(within(bar).getByRole('button', { name: 'Collapse' })).toHaveAttribute('title', 'Collapse (Alt+C)');
    expect(within(bar).getByRole('button', { name: 'Delete' })).toHaveAttribute('title', 'Delete (Delete)');
    expect(within(bar).getByRole('button', { name: 'Inspector' })).toHaveAttribute('title', 'Inspector (F4)');
    expect(within(bar).getByRole('button', { name: 'Inspector' })).toHaveAttribute('aria-pressed', 'false');
  });

  it('offers several nodes Run selected, Duplicate, Group, an Align menu, Bypass, Delete and More', async () => {
    await mount();
    await select(['a', 'b', 'c']);

    expect(buttonNames()).toEqual(['Run selected nodes', 'Duplicate', 'Group selection', 'Align', 'Bypass', 'Delete', 'More']);
    fireEvent.click(screen.getByRole('button', { name: 'Align' }));
    const menu = await screen.findByRole('menu', { name: 'Align' });
    expect(within(menu).getAllByRole('menuitem').map(row => row.querySelector('.bio-context-item-label')?.textContent)).toEqual([
      'Align left', 'Align horizontal centres', 'Align right', 'Align top', 'Align vertical centres', 'Align bottom',
      'Distribute horizontally', 'Distribute vertically',
    ]);
  });

  it('offers a group frame Rename, Ungroup, Colour, Delete frame and More; More opens the frame menu', async () => {
    await mount();
    await select(['g']);

    expect(buttonNames()).toEqual(['Rename', 'Ungroup', 'Delete frame', 'More']);
    fireEvent.click(screen.getByRole('button', { name: 'More' }));
    const menu = await screen.findByRole('menu');
    expect(within(menu).getByRole('menuitem', { name: /^Delete frame and contents/ })).toBeInTheDocument();
    expect(within(menu).getByRole('menuitem', { name: /^Select contents/ })).toBeInTheDocument();
  });

  it('leaves a lone reroute dot alone, which has nothing to rename, run or collapse', async () => {
    const commands = installTestCommands({});
    onTestFinished(commands.dispose);
    const reroute = { id: 'r', type: 'reroute', position: [300, 40] as [number, number], params: {}, ui: { title: '' } };
    const view = render(<CanvasHarness nodes={[trimNode('a', 0, 0), reroute]} edges={[]} />);
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(2));

    act(() => requestNodeSelection(['r']));
    await waitFor(() => expect(view.container.querySelector('.react-flow__node[data-id="r"]')).toHaveClass('selected'));
    expect(toolbars()).toHaveLength(0);
    await select(['a', 'r']);
    expect(buttonNames()).toContain('Duplicate');
  });

  it('runs its commands on the selection: Bypass presses, Rename edits the title in place', async () => {
    const { view, harness } = await mount();
    await select(['a']);

    fireEvent.click(screen.getByRole('button', { name: 'Bypass' }));
    await waitFor(() => expect(harness.current.nodes()[0].ui?.bypassed).toBe(true));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Bypass' })).toHaveAttribute('aria-pressed', 'true'));

    fireEvent.click(screen.getByRole('button', { name: 'Rename' }));
    const field = await screen.findByRole('textbox', { name: 'Title' });
    expect(view.container.querySelector('.react-flow__node[data-id="a"]')!.contains(field)).toBe(true);
  });
});

describe('the selection toolbar while something is dragged', () => {
  function graph(id: string): GraphNode {
    return {
      id, type: 'trim', category: 'trimming', width: 220, height: 0, inputs: [], outputs: [], params: {},
      linkedParams: [], meta: null, color: '#64748b', muted: false, bypassed: false, collapsed: false,
      pinned: false, shape: 'round', title: id, visualOnly: false, isSubgraph: false,
    };
  }

  it('shows nothing of a selection React Flow no longer holds, as for the render after a click on a frame', async () => {
    const canvas = { actions: {} as CanvasActions, getSelectedNodeIds: () => ['g'] } as unknown as WorkflowCanvasRef;
    const commands = installTestCommands({ canvas, hasSelection: true });
    onTestFinished(commands.dispose);
    const nodes = (selected: string): RFNode[] => ['a', 'g'].map((id, index) => ({
      id, type: 'bio', position: { x: index * 300, y: 0 }, selected: id === selected, data: { g: graph(id) },
    }));
    const view = (selected: string, handed: string[]) => (
      <ReactFlowProvider>
        <ReactFlow nodes={nodes(selected)} nodeTypes={{ bio: () => <div>node</div> }}>
          <SelectionToolbar selectedIds={handed} dragging={false} onColor={vi.fn()} onMore={vi.fn()} />
        </ReactFlow>
      </ReactFlowProvider>
    );
    const { rerender } = render(view('a', ['a']));
    await waitFor(() => expect(toolbars()).toHaveLength(1));

    // React Flow has the frame selected; the canvas still hands the node selected before.
    rerender(view('g', ['a']));
    await waitFor(() => expect(toolbars()).toHaveLength(0));
    rerender(view('g', ['g']));
    await waitFor(() => expect(toolbars()).toHaveLength(1));
  });

  it('steps aside while nodes are dragged and comes back when they are dropped', async () => {
    const canvas = { actions: {} as CanvasActions, getSelectedNodeIds: () => ['a'] } as unknown as WorkflowCanvasRef;
    const commands = installTestCommands({ canvas, hasSelection: true });
    onTestFinished(commands.dispose);
    const nodes: RFNode[] = [{ id: 'a', type: 'bio', position: { x: 0, y: 0 }, selected: true, data: { g: graph('a') } }];
    const view = (dragging: boolean) => (
      <ReactFlowProvider>
        <ReactFlow nodes={nodes} nodeTypes={{ bio: () => <div>a</div> }}>
          <SelectionToolbar selectedIds={['a']} dragging={dragging} onColor={vi.fn()} onMore={vi.fn()} />
        </ReactFlow>
      </ReactFlowProvider>
    );
    const { rerender } = render(view(false));
    await waitFor(() => expect(toolbars()).toHaveLength(1));

    rerender(view(true));
    expect(toolbars()).toHaveLength(0);
    rerender(view(false));
    await waitFor(() => expect(toolbars()).toHaveLength(1));
  });
});
