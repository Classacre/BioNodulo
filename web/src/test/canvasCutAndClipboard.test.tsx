import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, type RefObject } from 'react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import {
  clipboardText, readClipboard, resetClipboardMirror, serializeSelection, writeClipboard, type ClipboardPayload,
} from '../components/canvas/clipboard';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import { setLanguage } from '../i18n';
import { toast } from '../state/notifications';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';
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
const ids = (nodes: readonly WorkflowNode[]) => nodes.map(node => node.id);

function press(init: KeyboardEventInit, target: EventTarget = document.body): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}

/** The copy, cut or paste event a browser fires for its own key, with a clipboard behind it. */
function clipboardEvent(type: 'copy' | 'cut' | 'paste', text = ''): { event: Event; written: () => string } {
  let stored = text;
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clipboardData', {
    value: { files: [], items: [], getData: () => stored, setData: (_type: string, value: string) => { stored = value; } },
  });
  return { event, written: () => stored };
}

/** A key that the browser answers with a clipboard event, and that event; what it put on the clipboard. */
function clipboardKey(key: 'c' | 'x', type: 'copy' | 'cut'): { prevented: boolean; text: string } {
  press({ key, code: `Key${key.toUpperCase()}`, ctrlKey: true });
  const fired = clipboardEvent(type);
  act(() => { window.dispatchEvent(fired.event); });
  return { prevented: fired.event.defaultPrevented, text: fired.written() };
}

async function pasteText(text: string, withLinks = false) {
  press({ key: withLinks ? 'V' : 'v', code: 'KeyV', ctrlKey: true, shiftKey: withLinks });
  await act(async () => { window.dispatchEvent(clipboardEvent('paste', text).event); });
}

const payloadOf = (text: string) => (JSON.parse(text) as { bionodulo: ClipboardPayload }).bionodulo;

async function mount(nodes: WorkflowNode[], edges: WorkflowEdge[] = [], objectInfo: ObjectInfo = trimInfo) {
  const harness = createRef<HarnessHandle>();
  const canvas: RefObject<HarnessHandle | null> = harness;
  const commands = installTestCommands({
    get canvas() { return canvas.current?.canvas ?? null; },
    get hasSelection() { return (canvas.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
  });
  onTestFinished(commands.dispose);
  const view = render(<CanvasHarness ref={harness} nodes={nodes} edges={edges} objectInfo={objectInfo} />);
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__edge')).toHaveLength(edges.length));
  return { view, harness: harness as RefObject<HarnessHandle> };
}

async function select(container: HTMLElement, wanted: string[]) {
  act(() => requestNodeSelection(wanted));
  await waitFor(() => expect(selectedIds(container).sort()).toEqual([...wanted].sort()));
}

function frame(id: string, x: number, y: number, width: number, height: number): WorkflowNode {
  return { id, type: 'group', position: [x, y], params: {}, ui: { title: 'Frame', width, height } };
}

beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(resetSubgraphNavAtom);
  resetClipboardMirror();
});
afterEach(() => {
  vi.restoreAllMocks();
  window.getSelection()?.removeAllRanges();
});

describe('Cut removes exactly what it puts on the clipboard', () => {
  it('a frame selected on its own goes with its nodes and their link; a paste brings one copy of each', async () => {
    const nodes = [frame('g', -40, 200, 700, 300), trimNode('c', 0, 260, { parentId: 'g' }), trimNode('d', 300, 260, { parentId: 'g' }), trimNode('e', 900, 0)];
    const { view, harness } = await mount(nodes, [link('c', 'd')]);
    await select(view.container, ['g']);
    const before = harness.current.historySteps();

    const cut = clipboardKey('x', 'cut');

    expect(cut.prevented).toBe(true);
    expect(ids(payloadOf(cut.text).nodes)).toEqual(['g', 'c', 'd']);
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['e']));
    expect(harness.current.edges()).toEqual([]);
    expect(harness.current.historySteps() - before).toBe(1);

    await pasteText(cut.text);
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(4));
    const [, ...pasted] = harness.current.nodes();
    const copyOfFrame = pasted.find(node => node.type === 'group')!;
    expect(pasted.filter(node => node.type === 'trim').map(node => node.parentId)).toEqual([copyOfFrame.id, copyOfFrame.id]);
    expect(harness.current.edges()).toHaveLength(1);
  });

  it('a pinned node stays and is not copied, and says so; the paste adds only what went', async () => {
    const info = vi.spyOn(toast, 'info');
    const { view, harness } = await mount([trimNode('p', 0, 0, { ui: { pinned: true } }), trimNode('a', 400, 0), trimNode('b', 800, 0)]);
    await select(view.container, ['p', 'a']);

    const cut = clipboardKey('x', 'cut');

    expect(ids(payloadOf(cut.text).nodes)).toEqual(['a']);
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['p', 'b']));
    expect(info).toHaveBeenCalledExactlyOnceWith('Pinned nodes were kept');

    await pasteText(cut.text);
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(3));
    expect(harness.current.nodes().filter(node => node.ui?.pinned)).toHaveLength(1);
  });

  it('a frame with a pinned node goes without it: the pinned node stays outside any frame and is not on the clipboard', async () => {
    const info = vi.spyOn(toast, 'info');
    const nodes = [frame('g', -40, -60, 700, 300), trimNode('c', 0, 0, { parentId: 'g', ui: { pinned: true } }), trimNode('d', 300, 0, { parentId: 'g' })];
    const { view, harness } = await mount(nodes, [link('c', 'd')]);
    await select(view.container, ['g']);

    const cut = clipboardKey('x', 'cut');

    const copied = payloadOf(cut.text);
    expect(copied.nodes.map(node => [node.id, node.parentId])).toEqual([['g', undefined], ['d', 'g']]);
    // The link from the pinned node into d is one from outside, for Paste with links.
    expect(copied.incoming.map(edge => [edge.from.node, edge.to.node])).toEqual([['c', 'd']]);
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['c']));
    expect(harness.current.nodes()[0].parentId).toBeUndefined();
    expect(harness.current.nodes()[0].position).toEqual([0, 0]);
    expect(info).toHaveBeenCalledExactlyOnceWith('Pinned nodes were kept');

    await pasteText(cut.text);
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(3));
    expect(harness.current.nodes().filter(node => node.type === 'trim')).toHaveLength(2);
  });

  it('a plain selection goes with the link between its nodes; the paste brings both back once, linked', async () => {
    const { view, harness } = await mount([trimNode('a', 0, 0), trimNode('b', 400, 0), trimNode('c', 0, 300)], [link('a', 'b')]);
    await select(view.container, ['a', 'b']);
    const before = harness.current.historySteps();

    const cut = clipboardKey('x', 'cut');

    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['c']));
    expect(harness.current.edges()).toEqual([]);
    expect(harness.current.historySteps() - before).toBe(1);

    await pasteText(cut.text);
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(3));
    const [, first, second] = harness.current.nodes();
    expect(harness.current.edges()).toEqual([expect.objectContaining({ from: { node: first.id, output: 'trimmed' }, to: { node: second.id, input: 'reads' } })]);
  });

  it('what is pasted into the same workflow is the same nodes, so a comment or a Retry step that names one still does; a second paste is a copy', async () => {
    const { view, harness } = await mount([trimNode('a', 0, 0), trimNode('b', 400, 0)], [link('a', 'b')]);
    await select(view.container, ['a', 'b']);
    const cut = clipboardKey('x', 'cut');
    await waitFor(() => expect(harness.current.nodes()).toEqual([]));

    await pasteText(cut.text);
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['a', 'b']));
    await pasteText(cut.text);
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(4));
    for (const id of ids(harness.current.nodes()).slice(2)) expect(id).toMatch(/^trim_[0-9a-f]{8}$/);
  });

  it('cut out of another workflow they get new ids: what this one says of a node of that id is about another', async () => {
    const { view, harness } = await mount([trimNode('a', 0, 0), trimNode('b', 400, 0)]);
    await select(view.container, ['a']);
    const cut = clipboardKey('x', 'cut');
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['b']));
    await pasteText(clipboardText({ ...payloadOf(cut.text), cutFrom: 'another workflow' }));
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(2));
    expect(harness.current.nodes()[1].id).toMatch(/^trim_[0-9a-f]{8}$/);
  });
});

describe('Ctrl+C and Ctrl+X after text was selected elsewhere on the page', () => {
  /** A line of the run log, selected with the mouse. */
  function selectLogLine(): HTMLElement {
    const line = document.createElement('div');
    line.textContent = 'ERROR trim failed: no reads';
    document.body.append(line);
    onTestFinished(() => line.remove());
    const range = document.createRange();
    range.selectNodeContents(line);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    return line;
  }

  it('a press on the canvas ends that selection, so the selected nodes are copied', async () => {
    const { view } = await mount([trimNode('a', 0, 0), trimNode('b', 400, 0)]);
    selectLogLine();
    fireEvent.pointerDown(nodeEl(view.container, 'a')!);
    await select(view.container, ['a', 'b']);

    expect(window.getSelection()!.isCollapsed).toBe(true);
    const copy = clipboardKey('c', 'copy');
    expect(copy.prevented).toBe(true);
    expect(ids(payloadOf(copy.text).nodes)).toEqual(['a', 'b']);
  });

  it('the same for Ctrl+X: the nodes are cut', async () => {
    const { view, harness } = await mount([trimNode('a', 0, 0), trimNode('b', 400, 0), trimNode('c', 0, 300)]);
    selectLogLine();
    fireEvent.pointerDown(nodeEl(view.container, 'b')!);
    await select(view.container, ['a', 'b']);

    const cut = clipboardKey('x', 'cut');
    expect(ids(payloadOf(cut.text).nodes)).toEqual(['a', 'b']);
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['c']));
  });

  it('text just selected, with nothing pressed on the canvas since, is still the browser\'s to copy', async () => {
    const { view } = await mount([trimNode('a', 0, 0)]);
    await select(view.container, ['a']);
    const line = selectLogLine();

    const copy = clipboardKey('c', 'copy');
    expect(copy.prevented).toBe(false);
    expect(copy.text).toBe('');
    expect(window.getSelection()!.toString()).toBe(line.textContent);
  });

  it('a press in a field on the canvas leaves the page selection alone', async () => {
    const { view } = await mount([trimNode('a', 0, 0)]);
    const field = document.createElement('input');
    view.container.querySelector('.workflow-canvas-host')!.append(field);
    const line = selectLogLine();

    fireEvent.pointerDown(field);
    expect(window.getSelection()!.toString()).toBe(line.textContent);
  });
});

describe('a menu or the toolbar acts on what it was opened on', () => {
  const graph = () => [trimNode('x', 0, 0), trimNode('y', 400, 0), trimNode('z', 0, 300)];
  const edgeEl = (container: HTMLElement) => container.querySelector<HTMLElement>('.react-flow__edge')!;

  async function selectLink(container: HTMLElement) {
    fireEvent.click(edgeEl(container));
    await waitFor(() => expect(edgeEl(container)).toHaveClass('selected'));
  }

  it('a right-click on a node outside the selection selects it alone, and the link selected before no longer', async () => {
    const { view, harness } = await mount(graph(), [link('x', 'y')]);
    await selectLink(view.container);

    fireEvent.contextMenu(nodeEl(view.container, 'z')!);

    await waitFor(() => expect(selectedIds(view.container)).toEqual(['z']));
    expect(edgeEl(view.container)).not.toHaveClass('selected');
    await act(async () => { await executeCommand('canvas.delete', { nodeId: 'z' }); });
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['x', 'y']));
    expect(harness.current.edges()).toHaveLength(1);
  });

  it('Ctrl+X after that right-click cuts the node and leaves the link', async () => {
    const { view, harness } = await mount(graph(), [link('x', 'y')]);
    await selectLink(view.container);
    fireEvent.contextMenu(nodeEl(view.container, 'z')!);
    await waitFor(() => expect(selectedIds(view.container)).toEqual(['z']));
    fireEvent.keyDown(document.body, { key: 'Escape' });

    const cut = clipboardKey('x', 'cut');
    expect(ids(payloadOf(cut.text).nodes)).toEqual(['z']);
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['x', 'y']));
    expect(harness.current.edges()).toHaveLength(1);
  });

  it('Delete from a node menu or the toolbar leaves a link selected beside the node; the Delete key takes both', async () => {
    const { view, harness } = await mount([...graph(), trimNode('w', 400, 300)], [link('x', 'y')]);
    await selectLink(view.container);
    // Selected through the canvas's own request, which leaves the link as it was.
    await select(view.container, ['z']);
    expect(edgeEl(view.container)).toHaveClass('selected');

    await act(async () => { await executeCommand('canvas.delete', { nodeId: 'z' }); });
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['x', 'y', 'w']));
    expect(harness.current.edges()).toHaveLength(1);

    await select(view.container, ['w']);
    expect(edgeEl(view.container)).toHaveClass('selected');
    fireEvent.click(within(screen.getByRole('toolbar', { name: 'Selection' })).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['x', 'y']));
    expect(harness.current.edges()).toHaveLength(1);

    await select(view.container, ['x']);
    expect(edgeEl(view.container)).toHaveClass('selected');
    press({ key: 'Delete', code: 'Delete' });
    await waitFor(() => expect(ids(harness.current.nodes())).toEqual(['y']));
    expect(harness.current.edges()).toEqual([]);
  });

  it('the Delete key with only a link selected deletes the link', async () => {
    const { view, harness } = await mount(graph(), [link('x', 'y')]);
    await selectLink(view.container);
    press({ key: 'Delete', code: 'Delete' });
    await waitFor(() => expect(harness.current.edges()).toEqual([]));
    expect(harness.current.nodes()).toHaveLength(3);
  });
});

describe('Paste with links', () => {
  const catalogue: ObjectInfo = {
    ...trimInfo,
    count: {
      id: 'count', display_name: 'Count', category: 'quantification',
      input_types: { required: { reads: { type: 'FASTQ' } } },
      return_names: ['counts'], return_types: ['COUNT_MATRIX'],
    },
  };
  // In another workflow, x was fed by the trim node "src".
  const copied = serializeSelection([trimNode('src', 0, 0), trimNode('x', 400, 0)], [link('src', 'x')], ['x'])!;

  it('links the copy from the node of that id only when it is of the type it was and has that output', async () => {
    const info = vi.spyOn(toast, 'info');
    const { harness } = await mount([{ id: 'src', type: 'count', position: [0, 0], params: {} }], [], catalogue);

    await pasteText(clipboardText(copied), true);

    await waitFor(() => expect(harness.current.nodes()).toHaveLength(2));
    expect(harness.current.edges()).toEqual([]);
    expect(info).toHaveBeenCalledWith('1 link to or from the copy was left out: the node at its other end is not here or does not fit');
  });

  it('links it where that node is the one it was', async () => {
    const info = vi.spyOn(toast, 'info');
    const { harness } = await mount([trimNode('src', 0, 0)], [], catalogue);

    await pasteText(clipboardText(copied), true);

    await waitFor(() => expect(harness.current.nodes()).toHaveLength(2));
    const copy = harness.current.nodes()[1];
    expect(harness.current.edges()).toEqual([expect.objectContaining({ from: { node: 'src', output: 'trimmed' }, to: { node: copy.id, input: 'reads' } })]);
    expect(info).not.toHaveBeenCalled();
  });
});

describe('the in-memory copy, where the system clipboard cannot be written', () => {
  const payloadA = serializeSelection([trimNode('a', 0, 0)], [], ['a'])!;
  const payloadB = serializeSelection([trimNode('b', 0, 0)], [], ['b'])!;
  const payloadC = serializeSelection([trimNode('c', 0, 0)], [], ['c'])!;

  beforeEach(() => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
  });

  it('is pasted when the system clipboard holds an older copy of this tab', async () => {
    // Ctrl+C on A reaches the system clipboard; the menu's Copy on B cannot.
    writeClipboard(payloadA, clipboardEvent('copy').event as ClipboardEvent);
    writeClipboard(payloadB);

    const read = await readClipboard(clipboardEvent('paste', clipboardText(payloadA)).event as ClipboardEvent);
    expect(read.payload).toEqual(payloadB);
  });

  it('gives way to a copy made since, in another tab', async () => {
    writeClipboard(payloadA, clipboardEvent('copy').event as ClipboardEvent);
    writeClipboard(payloadB);

    const read = await readClipboard(clipboardEvent('paste', clipboardText(payloadC)).event as ClipboardEvent);
    expect(read.payload).toEqual(payloadC);
  });
});
