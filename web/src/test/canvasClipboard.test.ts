import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  CLIPBOARD_STORAGE_KEY,
  clipboardText,
  instantiate,
  parseClipboardText,
  readClipboard,
  resetClipboardMirror,
  serializeSelection,
  writeClipboard,
} from '../components/canvas/clipboard';
import type { WorkflowEdge, WorkflowNode } from '../types';

const size = () => ({ width: 200, height: 100 });

function node(id: string, x: number, y: number, extra: Partial<WorkflowNode> = {}): WorkflowNode {
  return { id, type: 'trim', position: [x, y], params: { quality: 20 }, ui: { title: id }, ...extra };
}
function edge(from: string, to: string, input = 'reads'): WorkflowEdge {
  return { id: `${from}->${to}`, from: { node: from, output: 'trimmed' }, to: { node: to, input } };
}

// source -> a -> b, a -> outside; frame g holds c and d.
const nodes: WorkflowNode[] = [
  node('source', 0, 0),
  node('a', 300, 0),
  node('b', 600, 0),
  node('outside', 900, 0),
  { id: 'g', type: 'group', position: [0, 400], params: {}, ui: { title: 'Frame', width: 600, height: 300 } },
  node('c', 40, 460, { parentId: 'g' }),
  node('d', 300, 460, { parentId: 'g' }),
];
const edges: WorkflowEdge[] = [edge('source', 'a'), edge('a', 'b'), edge('a', 'outside'), edge('c', 'd')];

/** A clipboard event the way a browser hands one to a paste or copy listener. */
function clipboardEvent(text = '', files: File[] = []): ClipboardEvent {
  const store = new Map<string, string>([['text/plain', text]]);
  const data = {
    files,
    items: files.map(file => ({ kind: 'file', getAsFile: () => file })),
    getData: (type: string) => store.get(type) ?? '',
    setData: vi.fn((type: string, value: string) => { store.set(type, value); }),
  };
  return { clipboardData: data, preventDefault: vi.fn() } as unknown as ClipboardEvent;
}

describe('copying a selection', () => {
  it('keeps the links between the copied nodes and, apart, the links that came in from outside', () => {
    const payload = serializeSelection(nodes, edges, ['a', 'b'], { sizeOf: size })!;

    expect(payload).toMatchObject({ v: 1, kind: 'bionodulo/nodes' });
    expect(payload.nodes.map(n => n.id)).toEqual(['a', 'b']);
    expect(payload.edges.map(e => e.id)).toEqual(['a->b']);
    expect(payload.incoming.map(e => e.id)).toEqual(['source->a']);
    expect(payload.bbox).toEqual({ x: 300, y: 0, width: 500, height: 100 });
  });

  it('brings the nodes of a selected frame, and leaves a node whose frame stays behind on its own', () => {
    const framed = serializeSelection(nodes, edges, ['g'], { sizeOf: size })!;
    expect(framed.nodes.map(n => [n.id, n.parentId])).toEqual([['g', undefined], ['c', 'g'], ['d', 'g']]);
    expect(framed.edges.map(e => e.id)).toEqual(['c->d']);

    const alone = serializeSelection(nodes, edges, ['c'], { sizeOf: size })!;
    expect(alone.nodes).toHaveLength(1);
    expect(alone.nodes[0].parentId).toBeUndefined();
  });

  it('takes the level prefix off, so the copy pastes into any level', () => {
    const prefixed = nodes.slice(0, 3).map(n => ({ ...n, id: `sub.${n.id}` }));
    const links = [edge('sub.source', 'sub.a'), edge('sub.a', 'sub.b')].map(e => ({ ...e, id: `sub.${e.id}` }));
    const payload = serializeSelection(prefixed, links, ['sub.a', 'sub.b'], { prefix: 'sub.', sizeOf: size })!;

    expect(payload.nodes.map(n => n.id)).toEqual(['a', 'b']);
    expect(payload.edges[0]).toMatchObject({ from: { node: 'a' }, to: { node: 'b' } });
    expect(payload.incoming[0].from.node).toBe('source');
  });

  it('copies nothing when only boundary panels or unknown ids are selected', () => {
    const panel: WorkflowNode = { id: 'sub.__subgraph_io_inputs__', type: '__subgraph_io_inputs__', position: [0, 0], params: {} };
    expect(serializeSelection([panel], [], [panel.id, 'gone'], { prefix: 'sub.' })).toBeNull();
  });
});

describe('pasting a copy', () => {
  const payload = serializeSelection(nodes, edges, ['a', 'b', 'g'], { sizeOf: size })!;

  it('makes fresh <type>_<8 hex> ids, keeps the layout from the point asked for, and remaps the links and frames', () => {
    const made = instantiate(payload, { x: 1000, y: 1000 });

    expect(made.nodes).toHaveLength(5);
    for (const n of made.nodes) expect(n.id).toMatch(new RegExp(`^${n.type}_[0-9a-f]{8}$`));
    expect(new Set(made.nodes.map(n => n.id)).size).toBe(5);
    expect(made.nodes.every(n => !['a', 'b', 'g', 'c', 'd'].includes(n.id))).toBe(true);
    const byOld = (id: string) => made.nodes.find(n => n.id === made.idMap.get(id))!;
    // The copy's top-left corner (x 0 from the frame, y 0 from a) lands on the point.
    expect(byOld('g').position).toEqual([1000, 1400]);
    expect(byOld('a').position).toEqual([1300, 1000]);
    expect(byOld('c').parentId).toBe(byOld('g').id);
    expect(made.edges.map(e => [e.from.node, e.to.node])).toEqual([
      [byOld('a').id, byOld('b').id],
      [byOld('c').id, byOld('d').id],
    ]);
    // The original is untouched.
    expect(payload.nodes[0].id).toBe('a');
  });

  it('brings back the links from outside only with links, and only where their source fits; it counts the others', () => {
    expect(instantiate(payload, { x: 0, y: 0 }).edges).toHaveLength(2);
    const asked: unknown[] = [];
    const withLinks = instantiate(payload, { x: 0, y: 0 }, {
      withIncoming: true,
      canLink: (link, target, fromType) => { asked.push([link.from, target.id, fromType]); return true; },
    });
    const incoming = withLinks.edges.find(e => e.from.node === 'source')!;
    expect(incoming.to.node).toBe(withLinks.idMap.get('a'));
    expect(incoming.to.input).toBe('reads');
    // It is asked about the source and output the copy recorded, with the type that source had.
    expect(asked).toEqual([[{ node: 'source', output: 'trimmed' }, withLinks.idMap.get('a'), 'trim']]);
    expect(withLinks.unlinked).toBe(0);

    const refused = instantiate(payload, { x: 0, y: 0 }, { withIncoming: true, canLink: () => false });
    expect(refused.edges).toHaveLength(2);
    expect(refused.unlinked).toBe(1);
  });

  it('puts the level prefix on new ids, on link ids and on sources from outside', () => {
    const made = instantiate(payload, { x: 0, y: 0 }, {
      prefix: 'sub.', withIncoming: true, canLink: link => link.from.node === 'sub.source',
    });

    expect(made.edges).toHaveLength(3);
    for (const n of made.nodes) expect(n.id.startsWith('sub.')).toBe(true);
    for (const e of made.edges) {
      expect(e.id.startsWith('sub.')).toBe(true);
      expect(e.from.node.startsWith('sub.')).toBe(true);
    }
  });
});

describe('the clipboard', () => {
  const payload = serializeSelection(nodes, edges, ['a', 'b'], { sizeOf: size })!;
  const clipboard = { writeText: vi.fn(), readText: vi.fn() };

  beforeEach(() => {
    resetClipboardMirror();
    clipboard.writeText.mockReset().mockResolvedValue(undefined);
    clipboard.readText.mockReset();
    Object.defineProperty(navigator, 'clipboard', { value: clipboard, configurable: true });
  });
  afterEach(() => resetClipboardMirror());

  it('reads back only its own text', () => {
    expect(parseClipboardText(clipboardText(payload))).toEqual(payload);
    for (const text of ['', 'hello', '{"bionodulo":{"v":2}}', '{not json', JSON.stringify({ bionodulo: { ...payload, nodes: [] } })]) {
      expect(parseClipboardText(text)).toBeNull();
    }
  });

  it('reads no copy with a node a paste cannot place, and leaves out a link that is not one', () => {
    const [first] = payload.nodes;
    for (const node of [{ ...first, position: undefined }, { ...first, position: [1, 'x'] }, { ...first, id: 7 }, { ...first, params: null }, null]) {
      expect(parseClipboardText(JSON.stringify({ bionodulo: { ...payload, nodes: [node, ...payload.nodes.slice(1)] } }))).toBeNull();
    }
    const text = JSON.stringify({ bionodulo: { ...payload, edges: [...payload.edges, { from: 'a' }, null] } });
    expect(parseClipboardText(text)!.edges).toEqual(payload.edges);
  });

  it('leaves out a link from outside that is not a link', () => {
    const withIncoming = serializeSelection(nodes, edges, ['a'], { sizeOf: size })!;
    const text = JSON.stringify({ bionodulo: { ...withIncoming, incoming: [...withIncoming.incoming, { from: 'source' }, null, { ...withIncoming.incoming[0], fromType: 3 }] } });
    expect(parseClipboardText(text)!.incoming).toEqual(withIncoming.incoming);
  });

  it('writes a copy into the copy event a key fired, and keeps it in this tab', () => {
    const event = clipboardEvent();
    writeClipboard(payload, event);

    expect(event.clipboardData!.setData).toHaveBeenCalledWith('text/plain', clipboardText(payload));
    expect(event.preventDefault).toHaveBeenCalled();
    expect(clipboard.writeText).not.toHaveBeenCalled();
    expect(sessionStorage.getItem(CLIPBOARD_STORAGE_KEY)).toBe(clipboardText(payload));
  });

  it('reads a paste event at once, and leaves a clipboard of files to the media paste', async () => {
    await expect(readClipboard(clipboardEvent(clipboardText(payload)))).resolves.toEqual({ payload, hasFiles: false });
    await expect(readClipboard(clipboardEvent('plain words'))).resolves.toEqual({ payload: null, hasFiles: false });
    const file = new File(['x'], 'reads.fastq');
    await expect(readClipboard(clipboardEvent(clipboardText(payload), [file]))).resolves.toEqual({ payload: null, hasFiles: true });
  });

  it('copies from a menu through the system clipboard and pastes from it; text copied later wins', async () => {
    writeClipboard(payload);
    expect(clipboard.writeText).toHaveBeenCalledWith(clipboardText(payload));
    await Promise.resolve();

    clipboard.readText.mockResolvedValue(clipboardText(payload));
    await expect(readClipboard()).resolves.toMatchObject({ payload });
    clipboard.readText.mockResolvedValue('copied from somewhere else');
    await expect(readClipboard()).resolves.toMatchObject({ payload: null });
  });

  it("falls back on this tab's copy when the browser refuses the system clipboard", async () => {
    clipboard.writeText.mockRejectedValue(new Error('denied'));
    writeClipboard(payload);
    await Promise.resolve();

    clipboard.readText.mockRejectedValue(new Error('denied'));
    await expect(readClipboard()).resolves.toMatchObject({ payload });
    // The write was refused, so an older system clipboard does not hide the copy.
    clipboard.readText.mockResolvedValue('older text');
    await expect(readClipboard()).resolves.toMatchObject({ payload });
    await expect(readClipboard(clipboardEvent('older text'))).resolves.toMatchObject({ payload });
  });

  it('survives a reload of the module in the same tab through session storage', async () => {
    sessionStorage.setItem(CLIPBOARD_STORAGE_KEY, clipboardText(payload));
    clipboard.readText.mockRejectedValue(new Error('denied'));
    await expect(readClipboard()).resolves.toMatchObject({ payload });
  });
});
