import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createRef, type RefObject } from 'react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import QuickAdd from '../components/canvas/QuickAdd';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { executeCommand } from '../commands/registry';
import {
  closeQuickAdd, isEmptyCanvasTarget, openQuickAdd, quickAddAtom, quickAddPosition, type QuickAddState,
} from '../features/canvasInput/quickAdd';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { toggleNodeBookmark, bookmarkedNodeIds } from '../state/nodeBookmarks';
import type { NodeMetadata, ObjectInfo, WorkflowNode } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const meta = (id: string, name: string, inputs: Record<string, string>, outputs: string[]): NodeMetadata => ({
  id, display_name: name, category: 'alignment', description: `${name} does its job`,
  input_types: { required: Object.fromEntries(Object.entries(inputs).map(([key, type]) => [key, { type }])) },
  return_names: outputs.map(type => type.toLowerCase()), return_types: outputs,
});

const objectInfo: ObjectInfo = {
  sort_bam: meta('sort_bam', 'Sort BAM', { bam: 'BAM' }, ['BAM']),
  index_bam: meta('index_bam', 'Index BAM', { bam: 'BAM' }, ['BAI']),
  call_variants: meta('call_variants', 'Call variants', { bam: 'BAM', reference: 'FASTA' }, ['VCF']),
  trim_reads: meta('trim_reads', 'Trim reads', { reads: 'FASTQ' }, ['FASTQ']),
  string_primitive: meta('string_primitive', 'String', {}, ['STRING']),
};

const searchBox = () => screen.getByRole('combobox', { name: 'Search for a node to add' });
const dialog = () => screen.queryByRole('dialog', { name: 'Add node' });
const optionNames = () => screen.queryAllByRole('option').map(option => option.querySelector('.quick-add-option-title')?.textContent);

function mount(onAdd = vi.fn(), hostRef: RefObject<HTMLElement | null> = { current: null }) {
  render(<ReactFlowProvider><QuickAdd objectInfo={objectInfo} hostRef={hostRef} onAdd={onAdd} /></ReactFlowProvider>);
  return onAdd;
}

// Quick Add's search loads on first use.
beforeAll(() => loadNodeSearches());

beforeEach(() => {
  localStorage.removeItem('bionodulo.recentNodes');
  for (const id of bookmarkedNodeIds()) toggleNodeBookmark(id);
});
afterEach(() => {
  act(() => closeQuickAdd());
});

describe('Quick Add', () => {
  it('opens with the caret in the search box; typing and Enter add the top hit at the point it was opened for', async () => {
    const onAdd = mount();
    act(() => openQuickAdd({ flow: { x: 120, y: 340 }, screen: { x: 60, y: 70 } }));

    expect(dialog()).not.toBeNull();
    expect(searchBox()).toHaveFocus();
    await userEvent.type(searchBox(), 'sort');
    expect(optionNames()[0]).toBe('Sort BAM');
    expect(screen.getAllByRole('option')[0]).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{Enter}');

    expect(onAdd).toHaveBeenCalledTimes(1);
    const [added, request] = onAdd.mock.calls[0] as [NodeMetadata, QuickAddState];
    expect(added.id).toBe('sort_bam');
    expect(request.flow).toEqual({ x: 120, y: 340 });
    expect(dialog()).toBeNull();
    // The node now heads the recent list.
    expect(JSON.parse(localStorage.getItem('bionodulo.recentNodes') ?? '[]')[0]).toBe('sort_bam');
  });

  it('closes on Escape without adding anything', async () => {
    const onAdd = mount();
    act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 } }));
    await userEvent.type(searchBox(), 'sort');
    await userEvent.keyboard('{Escape}');

    expect(dialog()).toBeNull();
    expect(onAdd).not.toHaveBeenCalled();
  });

  it('keeps its keys from the canvas shortcuts, moves the active row with the arrows, and adds a clicked row', async () => {
    const onAdd = mount();
    const pageKeys = vi.fn();
    window.addEventListener('keydown', pageKeys);
    act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 } }));
    await userEvent.type(searchBox(), 'bam');
    // Delete at the end of the query and Ctrl+Z change nothing here; on the canvas they would.
    await userEvent.keyboard('{ArrowDown}{Delete}{Control>}z{/Control}');
    window.removeEventListener('keydown', pageKeys);

    expect(pageKeys).not.toHaveBeenCalled();
    const options = screen.getAllByRole('option');
    expect(options[1]).toHaveAttribute('aria-selected', 'true');
    expect(searchBox()).toHaveAttribute('aria-activedescendant', options[1].id);
    expect(options.map(option => option.getAttribute('aria-posinset'))).toEqual(options.map((_, index) => String(index + 1)));
    expect(options.every(option => option.getAttribute('aria-setsize') === String(options.length))).toBe(true);
    expect(within(screen.getByRole('listbox')).queryAllByRole('button')).toHaveLength(0);

    expect(options.length).toBeGreaterThanOrEqual(2);
    const last = options[options.length - 1];
    const lastName = last.querySelector('.quick-add-option-title')?.textContent;
    await userEvent.click(last);
    expect(onAdd).toHaveBeenCalledTimes(1);
    expect((onAdd.mock.calls[0][0] as NodeMetadata).display_name).toBe(lastName);
    expect(dialog()).toBeNull();
  });

  it('lists only the nodes that fit a dangling link, under a chip that lifts the filter', async () => {
    mount();
    act(() => openQuickAdd({
      flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 },
      pending: { nodeId: 'aligner', handleId: 'bam', handleType: 'source', dataType: 'BAM' },
    }));

    expect(screen.getByText('accepts BAM')).toBeVisible();
    expect(screen.getByText('Nodes that fit')).toBeVisible();
    expect(optionNames()).toEqual(['Call variants', 'Index BAM', 'Sort BAM']);
    await userEvent.type(searchBox(), 'r');
    expect(optionNames()).not.toContain('Trim reads');

    // Tab reaches the chip's remove button; removing it lists every node again.
    await userEvent.tab();
    const remove = screen.getByRole('button', { name: 'Remove filter: accepts BAM' });
    expect(remove).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(screen.queryByText('accepts BAM')).toBeNull();
    expect(searchBox()).toHaveFocus();
    expect(optionNames()).toContain('Trim reads');
  });

  it('lists the nodes that give the type a link drawn from an input needs', () => {
    mount();
    act(() => openQuickAdd({
      flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 },
      pending: { nodeId: 'caller', handleId: 'reads', handleType: 'target', dataType: 'FASTQ' },
    }));

    expect(screen.getByText('produces FASTQ')).toBeVisible();
    expect(optionNames()).toEqual(['Trim reads']);
  });

  it('shows the recent nodes, then the favourites, before anything is typed', () => {
    localStorage.setItem('bionodulo.recentNodes', JSON.stringify(['trim_reads', 'sort_bam']));
    toggleNodeBookmark('call_variants');
    toggleNodeBookmark('sort_bam');
    mount();
    act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 } }));

    const groups = screen.getAllByRole('group');
    expect(groups.map(group => group.getAttribute('aria-labelledby') && document.getElementById(group.getAttribute('aria-labelledby')!)?.textContent))
      .toEqual(['Recent', 'Favourites']);
    expect(optionNames()).toEqual(['Trim reads', 'Sort BAM', 'Call variants']);
    expect(screen.getByText('Enter to add · Esc to close')).toBeVisible();
  });

  it('closes when the pointer is pressed outside it', () => {
    mount();
    act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 0, y: 0 } }));
    fireEvent.pointerDown(searchBox());
    expect(dialog()).not.toBeNull();

    act(() => { fireEvent.pointerDown(document.body); });
    expect(dialog()).toBeNull();
  });
});

describe('where Quick Add opens', () => {
  const area = { left: 100, top: 50, right: 1100, bottom: 650 };
  const size = { width: 360, height: 300 };

  it('opens below and to the right of the pointer', () => {
    expect(quickAddPosition({ x: 300, y: 100 }, size, area)).toEqual({ x: 304, y: 104, height: 300 });
  });

  it('flips left and up near the right and bottom edges, and stays inside the canvas', () => {
    const at = quickAddPosition({ x: 1080, y: 630 }, size, area);
    expect(at).toEqual({ x: 1080 - 4 - 360, y: 630 - 4 - 300, height: 300 });
  });

  it('where it fits neither below nor above the pointer, takes the side with more room and that much height', () => {
    // 434 px below the pointer (minus the margin), 196 above.
    const below = quickAddPosition({ x: 120, y: 200 }, { width: 360, height: 580 }, area);
    expect(below).toEqual({ x: 124, y: 204, height: 650 - 8 - 204 });

    const above = quickAddPosition({ x: 120, y: 500 }, { width: 360, height: 580 }, area);
    expect(above).toEqual({ x: 124, y: 58, height: 500 - 4 - 58 });
    expect(above.y + above.height).toBe(496);
  });

  it('moves off the minimap the shortest way that keeps it inside', () => {
    const minimap = { left: 880, top: 480, right: 1090, bottom: 640 };
    const at = quickAddPosition({ x: 1080, y: 630 }, size, area, [minimap]);
    const box = { left: at.x, top: at.y, right: at.x + size.width, bottom: at.y + at.height };

    expect(box.right <= minimap.left || box.bottom <= minimap.top).toBe(true);
    expect(box.left).toBeGreaterThanOrEqual(area.left);
    expect(box.top).toBeGreaterThanOrEqual(area.top);
  });

  // At 1024 x 700 the empty search opened beside the zoom buttons and moved
  // 16 px aside once its results made it reach down to them.
  it('keeps one place while its list grows: it is kept off a cover for the height it can grow to', () => {
    const canvas = { left: 64, top: 76, right: 1024, bottom: 700 };
    const controls = { left: 78, top: 555, right: 106, bottom: 686 };
    const empty = quickAddPosition({ x: 94, y: 264 }, { width: 358, height: 118 }, canvas, [controls], 420);
    const full = quickAddPosition({ x: 94, y: 264 }, { width: 358, height: 420 }, canvas, [controls], 420);
    expect(empty.x).toBe(full.x);
    expect(empty.y).toBe(full.y);
    expect(full.x).toBeGreaterThanOrEqual(controls.right);
  });

  it('takes a double-click on the pane or inside a group frame, not on a node or a frame\'s title', () => {
    const pane = document.createElement('div');
    pane.className = 'react-flow__pane';
    const group = document.createElement('div');
    group.className = 'react-flow__node react-flow__node-group';
    group.innerHTML = '<div class="bio-group-node"><div class="bio-group-node-label">Title</div></div>';
    const node = document.createElement('div');
    node.className = 'react-flow__node react-flow__node-bio';
    node.innerHTML = '<div class="bio-node"></div>';

    expect(isEmptyCanvasTarget(pane)).toBe(true);
    expect(isEmptyCanvasTarget(group.querySelector('.bio-group-node'))).toBe(true);
    expect(isEmptyCanvasTarget(group.querySelector('.bio-group-node-label'))).toBe(false);
    expect(isEmptyCanvasTarget(node.querySelector('.bio-node'))).toBe(false);
    expect(isEmptyCanvasTarget(null)).toBe(false);
  });
});

describe('the canvas.quickAdd command', () => {
  let commands: TestCommands;
  afterEach(() => commands.dispose());

  it('opens at the point a menu passes, else in the middle of the visible canvas', async () => {
    const canvas = { getViewportRect: () => ({ x: 100, y: 200, width: 800, height: 400 }) } as unknown as WorkflowCanvasRef;
    commands = installTestCommands({ canvas });

    await executeCommand('canvas.quickAdd');
    expect(getDefaultStore().get(quickAddAtom)).toMatchObject({ flow: { x: 500, y: 400 } });

    await executeCommand('canvas.quickAdd', { at: { x: -40, y: 75 } });
    expect(getDefaultStore().get(quickAddAtom)).toMatchObject({ flow: { x: -40, y: 75 } });
  });
});

describe('on the canvas', () => {
  const nodes: WorkflowNode[] = [{ id: 'first', type: 'sort_bam', position: [0, 0], params: {}, ui: { title: 'First' } }];

  it('a double-click on empty canvas adds the chosen node with its corner at the point, in one undo step', async () => {
    const onNodesChange = vi.fn();
    const onPushHistory = vi.fn();
    const ref = createRef<WorkflowCanvasRef>();
    const view = render(<WorkflowCanvas ref={ref} nodes={nodes} edges={[]} objectInfo={objectInfo}
      workflowId="quick" workflowName="Quick" onNodesChange={onNodesChange} onEdgesChange={vi.fn()}
      onPushHistory={onPushHistory} snapToGrid={false} showMinimap={false} />);
    await screen.findByText('First');

    fireEvent.doubleClick(view.container.querySelector('.react-flow__pane')!, { clientX: 600, clientY: 420 });
    expect(searchBox()).toHaveFocus();
    await userEvent.type(searchBox(), 'index');
    await userEvent.keyboard('{Enter}');

    expect(dialog()).toBeNull();
    expect(onNodesChange).toHaveBeenCalledTimes(1);
    const added = onNodesChange.mock.calls[0][0] as WorkflowNode[];
    expect(added).toHaveLength(2);
    expect(added[1]).toMatchObject({ type: 'index_bam', position: [600, 420] });
    // One step: what was pending before is flushed first, then the add is pushed.
    expect(onPushHistory).toHaveBeenCalledTimes(2);
  });

  it('brackets the add as one group when the history offers groups', async () => {
    const calls: string[] = [];
    const view = render(<WorkflowCanvas nodes={nodes} edges={[]} objectInfo={objectInfo}
      workflowId="quick" workflowName="Quick" onNodesChange={() => calls.push('change')} onEdgesChange={vi.fn()}
      onPushHistory={() => calls.push('push')} onBeginHistory={() => calls.push('begin')} onEndHistory={() => calls.push('end')}
      snapToGrid={false} showMinimap={false} />);
    await screen.findByText('First');

    fireEvent.doubleClick(view.container.querySelector('.react-flow__pane')!, { clientX: 600, clientY: 420 });
    await userEvent.type(searchBox(), 'index');
    await userEvent.keyboard('{Enter}');

    expect(dialog()).toBeNull();
    expect(calls).toEqual(['begin', 'change', 'end']);
  });

  it('a double-click on a node does not open it', async () => {
    render(<WorkflowCanvas nodes={nodes} edges={[]} objectInfo={objectInfo}
      workflowId="quick" workflowName="Quick" onNodesChange={vi.fn()} onEdgesChange={vi.fn()}
      onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />);

    fireEvent.doubleClick(await screen.findByText('First'));
    expect(dialog()).toBeNull();
  });
});
