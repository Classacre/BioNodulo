import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, type RefObject } from 'react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import { clipboardText, resetClipboardMirror, serializeSelection } from '../components/canvas/clipboard';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { toast } from '../state/notifications';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { WorkflowNode } from '../types';
import { contentNodeWidth, nodeTextMeasure } from '../components/canvas/portLabels';
import { CanvasHarness, link, measureCanvasInTests, trimInfo, trimNode, type HarnessHandle } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const nodeEl = (container: HTMLElement, id: string) => container.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`);
const selectedIds = (container: HTMLElement) => [...container.querySelectorAll<HTMLElement>('.react-flow__node.selected')].map(el => el.dataset.id);

/** A key press on the page, the way the editor's one key listener sees it. */
function press(init: KeyboardEventInit, target: EventTarget = document.body): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}

/**
 * A mouse event as d3-drag (React Flow's node drag) needs it: it follows the
 * pointer through listeners on `event.view`, which jsdom will not take as an
 * init member.
 */
function mouse(type: 'mousedown' | 'mousemove' | 'mouseup', target: EventTarget, init: MouseEventInit) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, ...init });
  Object.defineProperty(event, 'view', { value: window });
  act(() => { target.dispatchEvent(event); });
}

/** The copy, cut or paste event a browser fires for its own key, with a clipboard behind it. */
function clipboardEvent(type: 'copy' | 'cut' | 'paste', text = '', files: File[] = []): { event: Event; written: () => string } {
  let stored = text;
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clipboardData', {
    value: {
      files, items: files.map(() => ({ kind: 'file' })),
      getData: () => stored, setData: (_type: string, value: string) => { stored = value; },
    },
  });
  return { event, written: () => stored };
}

async function mount(nodes: WorkflowNode[], edges = [link('a', 'b')]) {
  const harness = createRef<HarnessHandle>();
  const canvas: RefObject<HarnessHandle | null> = harness;
  const commands = installTestCommands({
    get canvas() { return canvas.current?.canvas ?? null; },
    get hasSelection() { return (canvas.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
  });
  onTestFinished(commands.dispose);
  const view = render(<CanvasHarness ref={harness} nodes={nodes} edges={edges} />);
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  return { view, harness: harness as RefObject<HarnessHandle> };
}

async function select(container: HTMLElement, ids: string[]) {
  act(() => requestNodeSelection(ids));
  await waitFor(() => expect(selectedIds(container).sort()).toEqual([...ids].sort()));
}

const three = () => [trimNode('a', 0, 0), trimNode('b', 400, 0), trimNode('c', 0, 300)];

describe('canvas editing commands', () => {
  beforeEach(async () => {
    await setLanguage('en');
    getDefaultStore().set(resetSubgraphNavAtom);
    resetClipboardMirror();
  });
  afterEach(() => {
    setSetting('bionodulo.viewportLocked', false);
    vi.restoreAllMocks();
  });

  it('Ctrl+A selects every node and claims the key, so no page text is selected; in a field it is left alone', async () => {
    const { view } = await mount(three());

    const event = press({ key: 'a', code: 'KeyA', ctrlKey: true });
    expect(event.defaultPrevented).toBe(true);
    await waitFor(() => expect(selectedIds(view.container).sort()).toEqual(['a', 'b', 'c']));

    const field = document.createElement('input');
    document.body.append(field);
    try {
      expect(press({ key: 'a', code: 'KeyA', ctrlKey: true }, field).defaultPrevented).toBe(false);
    } finally {
      field.remove();
    }
  });

  it('Ctrl+D duplicates the selection with the links between it, beside it, selected, as one undo step', async () => {
    const { view, harness } = await mount(three());
    await select(view.container, ['a', 'b']);
    const before = harness.current.historySteps();

    press({ key: 'd', code: 'KeyD', ctrlKey: true });

    await waitFor(() => expect(harness.current.nodes()).toHaveLength(5));
    const copies = harness.current.nodes().slice(3);
    for (const copy of copies) expect(copy.id).toMatch(/^trim_[0-9a-f]{8}$/);
    const copyEdge = harness.current.edges().find(edge => edge.from.node === copies[0].id);
    expect(copyEdge).toMatchObject({ to: { node: copies[1].id, input: 'reads' } });
    // Beside the originals, not on them: a and b span x 0..620 at y 0..90.
    expect(copies.every(copy => copy.position[0] >= 620 || copy.position[1] >= 90)).toBe(true);
    expect(harness.current.historySteps() - before).toBe(1);
    await waitFor(() => expect(selectedIds(view.container).sort()).toEqual(copies.map(copy => copy.id).sort()));
  });

  it('Alt+drag leaves a copy of the dragged nodes and their links behind, in the same undo step as the move', async () => {
    const { view, harness } = await mount(three());
    await select(view.container, ['a', 'b']);
    const before = harness.current.historySteps();
    const a = nodeEl(view.container, 'a')!;

    // React Flow drags through d3-drag: press on the node, move and let go on the window.
    mouse('mousedown', a, { buttons: 1, clientX: 10, clientY: 10 });
    mouse('mousemove', window, { buttons: 1, altKey: true, clientX: 12, clientY: 10 });
    mouse('mousemove', window, { buttons: 1, altKey: true, clientX: 212, clientY: 110 });
    // The copies are on the canvas from the start of the drag.
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(5));
    mouse('mouseup', window, { clientX: 212, clientY: 110 });

    await waitFor(() => expect(harness.current.nodes()).toHaveLength(5));
    const [movedA, movedB, c, ...copies] = harness.current.nodes();
    expect([movedA.position, movedB.position, c.position]).toEqual([[200, 100], [600, 100], [0, 300]]);
    expect(copies.map(copy => copy.position)).toEqual([[0, 0], [400, 0]]);
    for (const copy of copies) expect(copy.id).toMatch(/^trim_[0-9a-f]{8}$/);
    expect(harness.current.edges()).toContainEqual(expect.objectContaining({
      from: { node: copies[0].id, output: 'trimmed' }, to: { node: copies[1].id, input: 'reads' },
    }));
    expect(harness.current.edges().filter(edge => edge.from.node === 'a')).toHaveLength(1);
    expect(harness.current.historySteps() - before).toBe(1);
  });

  it('a drag without Alt moves the nodes and leaves no copy', async () => {
    const { view, harness } = await mount(three());
    await select(view.container, ['a']);
    const a = nodeEl(view.container, 'a')!;
    mouse('mousedown', a, { buttons: 1, clientX: 10, clientY: 10 });
    mouse('mousemove', window, { buttons: 1, clientX: 12, clientY: 10 });
    mouse('mousemove', window, { buttons: 1, clientX: 112, clientY: 10 });
    mouse('mouseup', window, { clientX: 112, clientY: 10 });
    await waitFor(() => expect(harness.current.nodes()[0].position).toEqual([100, 0]));
    expect(harness.current.nodes()).toHaveLength(3);
  });

  it('Ctrl+B bypasses every selected node, a mixed selection all on; again all off; Ctrl+M mutes and ends a bypass', async () => {
    const { view, harness } = await mount([trimNode('a', 0, 0, { ui: { bypassed: true } }), trimNode('b', 400, 0), trimNode('c', 0, 300)]);
    await select(view.container, ['a', 'b', 'c']);
    const flags = (flag: 'bypassed' | 'muted') => harness.current.nodes().map(node => Boolean(node.ui?.[flag]));

    press({ key: 'b', code: 'KeyB', ctrlKey: true });
    await waitFor(() => expect(flags('bypassed')).toEqual([true, true, true]));
    expect(view.container.querySelectorAll('.bio-node.bypassed')).toHaveLength(3);
    expect(screen.getAllByText('Bypassed')).toHaveLength(3);

    press({ key: 'b', code: 'KeyB', ctrlKey: true });
    await waitFor(() => expect(flags('bypassed')).toEqual([false, false, false]));

    await select(view.container, ['a']);
    press({ key: 'b', code: 'KeyB', ctrlKey: true });
    await waitFor(() => expect(flags('bypassed')).toEqual([true, false, false]));
    press({ key: 'm', code: 'KeyM', ctrlKey: true });
    await waitFor(() => expect(flags('muted')).toEqual([true, false, false]));
    expect(flags('bypassed')).toEqual([false, false, false]);
    await waitFor(() => expect(view.container.querySelector('.react-flow__edge.bio-edge-muted')).not.toBeNull());
    expect(screen.getByText('Muted')).toBeInTheDocument();
  });

  it('shows a muted template node (meta.muted) as muted, and Ctrl+M unmutes it for the engine too', async () => {
    const templateNode = { ...trimNode('a', 0, 0), meta: { muted: true } } as WorkflowNode;
    const { view, harness } = await mount([templateNode, trimNode('b', 400, 0)]);
    expect(nodeEl(view.container, 'a')!.querySelector('.bio-node')).toHaveClass('muted');

    await select(view.container, ['a']);
    press({ key: 'm', code: 'KeyM', ctrlKey: true });

    await waitFor(() => expect(harness.current.nodes()[0].ui?.muted).toBe(false));
    expect((harness.current.nodes()[0] as { meta?: Record<string, unknown> }).meta).toEqual({});
    await waitFor(() => expect(nodeEl(view.container, 'a')!.querySelector('.bio-node')).not.toHaveClass('muted'));
  });

  it('Ctrl+C then Ctrl+V pastes the copy with its links at the pointer, selected; Ctrl+Shift+V also brings the links from outside', async () => {
    const nodes = [trimNode('src', 0, 0), trimNode('a', 400, 0), trimNode('b', 800, 0)];
    const { view, harness } = await mount(nodes, [link('src', 'a'), link('a', 'b')]);
    await select(view.container, ['a', 'b']);

    const copyKey = press({ key: 'c', code: 'KeyC', ctrlKey: true });
    // The key is left to the browser, whose copy event carries the clipboard.
    expect(copyKey.defaultPrevented).toBe(false);
    const copy = clipboardEvent('copy');
    act(() => { window.dispatchEvent(copy.event); });
    expect(copy.event.defaultPrevented).toBe(true);
    const copied = copy.written();
    expect(JSON.parse(copied).bionodulo.nodes.map((node: WorkflowNode) => node.id)).toEqual(['a', 'b']);

    const host = view.container.querySelector<HTMLElement>('.workflow-canvas-host')!;
    fireEvent.mouseMove(host, { clientX: 100, clientY: 500 });
    press({ key: 'v', code: 'KeyV', ctrlKey: true });
    await act(async () => { window.dispatchEvent(clipboardEvent('paste', copied).event); });

    await waitFor(() => expect(harness.current.nodes()).toHaveLength(5));
    const pasted = harness.current.nodes().slice(3);
    const at = harness.current.canvas!.screenToFlow({ x: 100, y: 500 });
    expect(Math.min(...pasted.map(node => node.position[0]))).toBe(Math.round(at.x));
    expect(Math.min(...pasted.map(node => node.position[1]))).toBe(Math.round(at.y));
    expect(harness.current.edges().filter(edge => pasted.some(node => node.id === edge.to.node))).toHaveLength(1);
    await waitFor(() => expect(selectedIds(view.container).sort()).toEqual(pasted.map(node => node.id).sort()));

    press({ key: 'V', code: 'KeyV', ctrlKey: true, shiftKey: true });
    await act(async () => { window.dispatchEvent(clipboardEvent('paste', copied).event); });
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(7));
    const withLinks = harness.current.nodes().slice(5);
    const fed = harness.current.edges().filter(edge => withLinks.some(node => node.id === edge.to.node));
    expect(fed.map(edge => edge.from.node).sort()).toEqual(['src', withLinks.find(node => fed.some(edge => edge.from.node === node.id))!.id].sort());
  });

  it('a paste of anything else adds no node, and a paste of files is left to the media paste', async () => {
    const { harness } = await mount(three());
    press({ key: 'v', code: 'KeyV', ctrlKey: true });
    await act(async () => { window.dispatchEvent(clipboardEvent('paste', 'plain words').event); });
    expect(harness.current.nodes()).toHaveLength(3);

    const nodesPayload = clipboardText(serializeSelection(three(), [], ['a'])!);
    press({ key: 'v', code: 'KeyV', ctrlKey: true });
    const withFiles = clipboardEvent('paste', nodesPayload, [new File(['x'], 'reads.fastq')]).event;
    await act(async () => { window.dispatchEvent(withFiles); });
    expect(withFiles.defaultPrevented).toBe(false);
    expect(harness.current.nodes()).toHaveLength(3);
  });

  it('Delete keeps a pinned node and says so once; a frame selected alone goes and its nodes stay', async () => {
    const info = vi.spyOn(toast, 'info');
    const frame: WorkflowNode = { id: 'g', type: 'group', position: [-40, 200], params: {}, ui: { title: 'Frame', width: 700, height: 300 } };
    const nodes = [
      trimNode('a', 0, 0, { ui: { pinned: true } }), trimNode('b', 400, 0), frame,
      trimNode('c', 0, 260, { parentId: 'g' }), trimNode('d', 300, 260, { parentId: 'g' }),
    ];
    const { view, harness } = await mount(nodes, []);
    expect(nodeEl(view.container, 'a')!.querySelector('[role="img"][aria-label^="Pinned"]')).not.toBeNull();

    await select(view.container, ['a', 'b']);
    press({ key: 'Delete', code: 'Delete' });
    await waitFor(() => expect(harness.current.nodes().map(node => node.id)).toEqual(['a', 'g', 'c', 'd']));
    expect(info).toHaveBeenCalledExactlyOnceWith('Pinned nodes were kept');

    await select(view.container, ['g']);
    press({ key: 'Backspace', code: 'Backspace' });
    await waitFor(() => expect(harness.current.nodes().map(node => node.id)).toEqual(['a', 'c', 'd']));
    expect(harness.current.nodes().every(node => !node.parentId)).toBe(true);
    expect(harness.current.nodes().find(node => node.id === 'c')!.position).toEqual([0, 260]);
  });

  it('Delete frame and contents removes the frame and its nodes', async () => {
    const frame: WorkflowNode = { id: 'g', type: 'group', position: [-40, -60], params: {}, ui: { width: 700, height: 300 } };
    const { harness } = await mount([frame, trimNode('c', 0, 0, { parentId: 'g' }), trimNode('e', 900, 0)], []);
    await act(async () => { await executeCommand('canvas.deleteFrameAndContents', { nodeId: 'g' }); });
    expect(harness.current.nodes().map(node => node.id)).toEqual(['e']);
  });

  it('Fit width to labels makes a node as wide as a new one of its kind, as one undo step, and leaves one that fits', async () => {
    const objectInfo = {
      ...trimInfo,
      wide: {
        id: 'wide', display_name: 'Wide', category: 'trimming',
        input_types: { required: { paired_end_reads_of_the_sample: { type: 'FASTQ' } } },
        return_names: ['trimmed_and_filtered_reads'], return_types: ['FASTQ'],
      },
    };
    const nodes = [
      { id: 'w', type: 'wide', position: [0, 0], params: {}, ui: { width: 520 } } as WorkflowNode,
      trimNode('a', 0, 300),
    ];
    const harness = createRef<HarnessHandle>();
    const commands = installTestCommands({
      get canvas() { return harness.current?.canvas ?? null; },
      get hasSelection() { return (harness.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
    });
    onTestFinished(commands.dispose);
    const view = render(<CanvasHarness ref={harness} nodes={nodes} edges={[]} objectInfo={objectInfo} />);
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(2));
    await select(view.container, ['w', 'a']);
    const steps = harness.current!.historySteps();

    await act(async () => { await executeCommand('canvas.fitWidth'); });
    const width = harness.current!.nodes()[0].ui?.width;
    expect(width).toBe(contentNodeWidth(objectInfo.wide, {}, nodeTextMeasure()));
    expect(width).toBeGreaterThan(220);
    expect(width).toBeLessThan(520);
    // The trim node already is as wide as its labels need.
    expect(harness.current!.nodes()[1].ui?.width).toBeUndefined();
    expect(harness.current!.historySteps()).toBe(steps + 1);

    // Nothing left to fit: no undo step.
    await act(async () => { await executeCommand('canvas.fitWidth'); });
    expect(harness.current!.historySteps()).toBe(steps + 1);
  });

  it('a double-click on the header of a collapsed node, beside its title, expands it; on the title it renames', async () => {
    const { view, harness } = await mount([trimNode('a', 0, 0, { ui: { collapsed: true } }), trimNode('b', 400, 0)]);
    const header = nodeEl(view.container, 'a')!.querySelector<HTMLElement>('.bio-node-header')!;

    fireEvent.doubleClick(header.querySelector('.bio-node-title')!);
    expect(await screen.findByRole('textbox', { name: 'Title' })).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Title' }), { key: 'Escape' });
    expect(harness.current.nodes()[0].ui?.collapsed).toBe(true);

    fireEvent.doubleClick(header);
    await waitFor(() => expect(harness.current.nodes()[0].ui?.collapsed).toBe(false));
  });

  it('F2 renames the one selected node in place; Enter keeps the title', async () => {
    const { view, harness } = await mount(three());
    await select(view.container, ['b']);

    press({ key: 'F2', code: 'F2' });
    const field = await screen.findByRole('textbox', { name: 'Title' });
    expect(nodeEl(view.container, 'b')!.contains(field)).toBe(true);
    fireEvent.change(field, { target: { value: 'Second trim' } });
    fireEvent.keyDown(field, { key: 'Enter' });

    await waitFor(() => expect(harness.current.nodes()[1].ui?.title).toBe('Second trim'));
  });

  it('Align left gives three nodes the same x; Distribute horizontally equalises the gaps; a pinned node stays', async () => {
    const nodes = [trimNode('a', 0, 0), trimNode('b', 130, 200), trimNode('c', 900, 400, { ui: { pinned: true } }), trimNode('d', 1500, 0)];
    const { view, harness } = await mount(nodes, []);
    await select(view.container, ['a', 'b', 'c']);
    await act(async () => { await executeCommand('canvas.align.left'); });
    expect(harness.current.nodes().map(node => node.position[0])).toEqual([0, 0, 900, 1500]);

    await select(view.container, ['a', 'b', 'd']);
    await act(async () => { await executeCommand('canvas.distribute.h'); });
    const xs = harness.current.nodes().map(node => node.position[0]);
    // Equal gaps between a (0), b and d (1500) of width 220.
    expect(xs[1]).toBe(Math.round((0 + 220 + 1500) / 2 - 110));
  });

  it('Shift+1 fits, Ctrl+0 goes to 100 %; with the view locked they leave the camera and say it is locked, with Unlock', async () => {
    const info = vi.spyOn(toast, 'info');
    const { harness } = await mount(three());
    const camera = () => harness.current.canvas!.getViewport();
    act(() => harness.current.canvas!.setViewport({ x: 10, y: 20, scale: 0.5 }));

    act(() => setSetting('bionodulo.viewportLocked', true));
    press({ key: '!', code: 'Digit1', shiftKey: true });
    press({ key: '0', code: 'Digit0', ctrlKey: true });
    expect(camera()).toEqual({ x: 10, y: 20, scale: 0.5 });
    expect(info).toHaveBeenCalledWith('The view is locked', expect.objectContaining({ id: 'canvas-view-locked' }));
    const unlock = info.mock.calls[0][1]!.actions![0];
    expect(unlock.label).toBe('Unlock');
    act(() => unlock.onClick('canvas-view-locked'));

    press({ key: '0', code: 'Digit0', ctrlKey: true });
    await waitFor(() => expect(camera().scale).toBe(1));
  });

  it('with the view locked, the camera an undo step brings is not applied; unlocked it is', async () => {
    const info = vi.spyOn(toast, 'info');
    const { harness } = await mount(three());
    const canvas = harness.current.canvas!;
    act(() => canvas.setViewport({ x: 10, y: 20, scale: 0.5 }));

    act(() => setSetting('bionodulo.viewportLocked', true));
    act(() => canvas.setViewport({ x: 500, y: 500, scale: 2 }));
    expect(canvas.getViewport()).toEqual({ x: 10, y: 20, scale: 0.5 });
    // An undo is not a request to move the camera, so nothing is said.
    expect(info).not.toHaveBeenCalled();

    act(() => setSetting('bionodulo.viewportLocked', false));
    act(() => canvas.setViewport({ x: 500, y: 500, scale: 2 }));
    expect(canvas.getViewport()).toEqual({ x: 500, y: 500, scale: 2 });
  });
});

describe('the clipboard payload of the canvas', () => {
  it('is what a copy of the nodes produces, for any other copy to paste', () => {
    const nodes = [trimNode('a', 0, 0), trimNode('b', 400, 0)];
    const payload = serializeSelection(nodes, [link('a', 'b')], ['a', 'b'])!;
    expect(JSON.parse(clipboardText(payload)).bionodulo.edges).toHaveLength(1);
  });
});
