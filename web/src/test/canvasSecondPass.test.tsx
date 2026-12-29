// The node body and the canvas, second pass: a new node joins its frame by the
// size it is drawn at, a drop writes only what was dragged, a field another
// field switches on comes up at once, the file picker stays quick in a large
// folder, a decimal comma is read, a cut inside a subgraph keeps the level's
// ports for Paste with links, Arrange keeps clear of frames, and header and
// frame titles can be read on any colour they carry.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, forwardRef, useImperativeHandle, useRef, useState, type RefObject } from 'react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { executeCommand } from '../commands/registry';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { clipboardText, parseClipboardText, resetClipboardMirror, type ClipboardPayload } from '../components/canvas/clipboard';
import { restoreBoundary, type CutBoundary } from '../components/canvas/model/cutBoundary';
import { arrangeNodes } from '../components/canvas/model/arrange';
import { GROUP_PAD } from '../components/canvas/model/layout';
import { GROUP_DEFAULT_COLOR } from '../utils/nodeColor';
import { toGraphNode } from '../components/canvas/model/toGraphNode';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import WorkspaceFilePicker from '../components/canvas/WorkspaceFilePicker';
import { addNodesToActiveWorkflow, createNodeFromMeta, requestNodeSelection } from '../features/canvasInput/createNode';
import { newNodeSize } from '../features/canvasInput/placement';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import i18n, { setLanguage } from '../i18n';
import { BUILT_IN_PALETTES, completePalette } from '../state/palettes';
import { toast } from '../state/notifications';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { nodeColor } from '../utils/nodeColor';
import { NODE_CATEGORIES } from '../utils/nodeCategories';
import { partitionParams } from '../utils/paramVisibility';
import { validateNumber } from '../utils/paramValidation';
import {
  ALL_TYPE_COLORS, DARK_TEXT_ON_COLOR, TEXT_CONTRAST, contrastRatio, frameTitleColor, hexColor, parseColor, textColorOn,
} from '../utils/typeColors';
import { estimateNodeHeight } from '../utils/workflowThumbnail';
import { measureCanvasInTests, trimInfo, trimNode } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

type PortLink = CutBoundary['ports'][number]['links'][number];

// The picker's folder: 2,000 files listed backwards, and two folders.
const LISTING = {
  path: 'reads',
  entries: [
    ...Array.from({ length: 2000 }, (_, i) => {
      const name = `sample_${String(1999 - i).padStart(5, '0')}_R1.fastq.gz`;
      return { name, path: `reads/${name}`, type: 'file' };
    }),
    { name: 'qc', path: 'reads/qc', type: 'directory' },
    { name: 'Archive', path: 'reads/Archive', type: 'directory' },
  ],
};
vi.mock('../api/client', () => ({
  apiGet: vi.fn(async (url: string) => {
    if (url.startsWith('/workspace/files')) return LISTING;
    throw new Error('offline');
  }),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

// Every node is drawn 220 x 90.
measureCanvasInTests();

const catalogue = normalizeObjectInfo(rawMetadata);
const at = (nodes: readonly WorkflowNode[], id: string) => nodes.find(node => node.id === id)!;
const frame = (id: string, x: number, y: number, width: number, height: number, extra: Partial<WorkflowNode['ui']> = {}): WorkflowNode => (
  { id, type: 'group', position: [x, y], params: {}, ui: { title: 'Frame', width, height, ...extra } }
);
let workflowCount = 0;
const workflowOf = (nodes: WorkflowNode[], edges: WorkflowEdge[] = []): Workflow => ({
  id: `second-pass-${(workflowCount += 1)}`, name: 'Second pass', app: 'bionodulo', version: '2.0', outputs: {}, nodes, edges,
});

/** The canvas as the app has it: the workflow, its undo history and a way for the room to change it. */
interface AppHandle {
  canvas: WorkflowCanvasRef | null;
  nodes: () => WorkflowNode[];
  edges: () => WorkflowEdge[];
  /** A change that arrives from the room: the workflow changes without this tab's history. */
  remote: (nodes: WorkflowNode[]) => void;
  undo: () => void;
}

const AppCanvas = forwardRef<AppHandle, { initial: Workflow; info: ObjectInfo }>(function AppCanvas({ initial, info }, ref) {
  const [workflow, setWorkflow] = useState(initial);
  const latest = useRef(workflow);
  const [owner] = useState(() => ({}));
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const history = useOwnedWorkflowHistory({
    owner, documentId: initial.id!, workflow, getViewport: () => undefined,
    apply: snapshot => {
      latest.current = { ...latest.current, nodes: snapshot.nodes, edges: snapshot.edges };
      setWorkflow(latest.current);
    },
  });
  const change = (patch: Partial<Workflow>) => {
    if (!history.queuePatch(patch)) return;
    latest.current = { ...latest.current, ...patch };
    setWorkflow(latest.current);
  };
  useImperativeHandle(ref, () => ({
    get canvas() { return canvasRef.current; },
    nodes: () => latest.current.nodes,
    edges: () => latest.current.edges,
    remote: nodes => { latest.current = { ...latest.current, nodes }; setWorkflow(latest.current); },
    undo: history.undo,
  }), [history.undo]);
  return (
    <WorkflowCanvas
      ref={canvasRef} nodes={workflow.nodes} edges={workflow.edges} objectInfo={info}
      workflowId={initial.id} workflowName="Second pass"
      onNodesChange={nodes => change({ nodes })} onEdgesChange={edges => change({ edges })}
      onPushHistory={history.pushHistory} onBeginHistory={history.begin} onEndHistory={history.end}
      snapToGrid={false} showMinimap={false}
    />
  );
});

async function mountCanvas(workflow: Workflow, info: ObjectInfo = trimInfo): Promise<RefObject<AppHandle>> {
  const app = createRef<AppHandle>();
  const commands = installTestCommands({
    get canvas() { return app.current?.canvas ?? null; },
    get hasSelection() { return (app.current?.canvas?.getSelectedNodeIds().length ?? 0) > 0; },
  });
  onTestFinished(commands.dispose);
  const view = render(<AppCanvas ref={app} initial={workflow} info={info} />);
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(workflow.nodes.length));
  // At 100 % from the origin, a screen pixel is a flow unit.
  act(() => app.current!.canvas!.setViewport({ x: 0, y: 0, scale: 1 }));
  return app as RefObject<AppHandle>;
}

const nodeEl = (id: string) => document.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!;

/** A mouse event as d3-drag (React Flow's node drag) needs it. */
function mouse(type: 'mousedown' | 'mousemove' | 'mouseup', target: EventTarget, init: MouseEventInit) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, ...init });
  Object.defineProperty(event, 'view', { value: window });
  act(() => { target.dispatchEvent(event); });
}

/** Presses a node and drags it by (dx, dy) screen pixels; the drop is left to the test. */
function startDrag(id: string, dx: number, dy: number) {
  mouse('mousedown', nodeEl(id), { buttons: 1, clientX: 10, clientY: 10 });
  mouse('mousemove', window, { buttons: 1, clientX: 12, clientY: 10 });
  mouse('mousemove', window, { buttons: 1, clientX: 10 + dx, clientY: 10 + dy });
}
const drop = (dx: number, dy: number) => mouse('mouseup', window, { clientX: 10 + dx, clientY: 10 + dy });

/** Where React Flow draws a node, relative to its parent. */
function drawnAt(id: string): [number, number] {
  const [, x, y] = /translate\(([-\d.]+)px, ?([-\d.]+)px\)/.exec(nodeEl(id).style.transform)!.map(Number);
  return [x, y];
}

beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(resetSubgraphNavAtom);
  resetClipboardMirror();
});

describe('a new node and the frame it lands in', () => {
  // Forty optional fields, all at their defaults: the body shows "40 more" and nothing else.
  const many: NodeMetadata = {
    id: 'many', display_name: 'Many fields', category: 'utils',
    input_types: { optional: Object.fromEntries(Array.from({ length: 40 }, (_, i) => [`p${i + 1}`, { type: 'INT', default: 0 }])) },
    return_names: ['out'], return_types: ['STRING'],
  };
  const addInto = (frameNode: WorkflowNode, node: WorkflowNode) => {
    let committed: WorkflowNode[] = [];
    addNodesToActiveWorkflow({
      activeWorkflowRef: { current: workflowOf([frameNode]) },
      commitHistoryPatch: patch => { committed = patch.nodes!; return true; },
    }, [node]);
    return committed;
  };

  it('is sized as its body draws it, not with every field it has', () => {
    const node = createNodeFromMeta(many, { position: { x: 100, y: 120 } });
    const drawn = estimateNodeHeight(node, many, []);
    expect(newNodeSize(node, many)).toEqual({ width: 220, height: drawn });
    // The header, one port row, the "40 more" row and the padding.
    expect(drawn).toBeLessThan(120);
  });

  it('with 40 fields, dropped inside a 700 x 500 frame, joins it and leaves the frame as it was', () => {
    const node = createNodeFromMeta(many, { position: { x: 100, y: 120 } });
    const committed = addInto(frame('g', 0, 0, 700, 500), node);
    expect(at(committed, node.id).parentId).toBe('g');
    expect(at(committed, 'g').ui).toMatchObject({ width: 700, height: 500 });
  });

  it('grows the frame only as far as the node is drawn, with the padding', () => {
    // From 450 down: 50 of its ~90 px lie on the frame, more than half of it.
    const node = createNodeFromMeta(many, { position: { x: 100, y: 450 } });
    const committed = addInto(frame('g', 0, 0, 700, 500), node);
    expect(at(committed, node.id).parentId).toBe('g');
    expect(at(committed, 'g').ui!.height).toBe(450 + estimateNodeHeight(node, many, []) + GROUP_PAD);
  });

  it('a catalogue tool with 90 fields joins the frame it lies wholly inside', () => {
    const meta = catalogue.mmseqs2_taxonomy_assignment;
    expect(meta).toBeTruthy();
    const node = createNodeFromMeta(meta, { position: { x: 100, y: 120 } });
    const committed = addInto(frame('g', 0, 0, 700, 500), node);
    expect(at(committed, node.id).parentId).toBe('g');
    expect(at(committed, 'g').ui).toMatchObject({ width: 700, height: 500 });
  });
});

describe('a drop in a shared session', () => {
  it('writes only the dragged node; a node a collaborator moved into a frame meanwhile keeps that place and frame', async () => {
    const app = await mountCanvas(workflowOf([frame('g', 0, 400, 600, 300), trimNode('a', 0, 0), trimNode('b', 700, 0)]));

    startDrag('a', 0, 200);
    act(() => app.current.remote(app.current.nodes().map(node => (
      node.id === 'b' ? { ...node, position: [100, 450] as [number, number], parentId: 'g' } : node
    ))));
    drop(0, 200);

    await waitFor(() => expect(at(app.current.nodes(), 'a').position[1]).not.toBe(0));
    expect(at(app.current.nodes(), 'a').position[1]).toBeCloseTo(200, -1);
    expect(at(app.current.nodes(), 'b')).toMatchObject({ position: [100, 450], parentId: 'g' });
    expect(at(app.current.nodes(), 'g').ui).toMatchObject({ width: 600, height: 300 });
    // And the canvas draws b where the room put it.
    await waitFor(() => expect(drawnAt('b')).toEqual([100, 450]));
  });

  it('a dragged frame carries its nodes, but not one a collaborator moved during the drag', async () => {
    const app = await mountCanvas(workflowOf([
      frame('g', 0, 0, 700, 300), trimNode('c', 40, 60, { parentId: 'g' }), trimNode('d', 400, 60, { parentId: 'g' }),
    ]));
    act(() => requestNodeSelection(['g']));
    await waitFor(() => expect(app.current.canvas!.getSelectedNodeIds()).toEqual(['g']));

    startDrag('g', 100, 0);
    act(() => app.current.remote(app.current.nodes().map(node => (
      node.id === 'd' ? { ...node, position: [1200, 60] as [number, number] } : node
    ))));
    drop(100, 0);

    await waitFor(() => expect(at(app.current.nodes(), 'g').position[0]).not.toBe(0));
    const shift = at(app.current.nodes(), 'g').position[0];
    expect(at(app.current.nodes(), 'c')).toMatchObject({ position: [40 + shift, 60], parentId: 'g' });
    // Off the frame now, so out of it, at the place the room gave it.
    expect(at(app.current.nodes(), 'd').position).toEqual([1200, 60]);
    expect(at(app.current.nodes(), 'd').parentId).toBeUndefined();
  });

  it('an arrow-key nudge writes only the nudged node', async () => {
    const app = await mountCanvas(workflowOf([trimNode('a', 0, 0), trimNode('b', 700, 0)]));
    fireEvent.keyDown(nodeEl('a'), { key: 'Enter' });
    await waitFor(() => expect(app.current.canvas!.getSelectedNodeIds()).toEqual(['a']));

    fireEvent.keyDown(nodeEl('a'), { key: 'ArrowRight' });
    act(() => app.current.remote(app.current.nodes().map(node => (
      node.id === 'b' ? { ...node, position: [700, 900] as [number, number] } : node
    ))));

    await waitFor(() => expect(at(app.current.nodes(), 'a').position).toEqual([5, 0]), { timeout: 2000 });
    expect(at(app.current.nodes(), 'b').position).toEqual([700, 900]);
  });
});

describe('a parameter another parameter switches on', () => {
  const where = (meta: NodeMetadata, params: Record<string, unknown>, key: string) => {
    const layers = partitionParams(meta, params, [], 'compact');
    return (['shown', 'more', 'advanced'] as const).find(layer => layers[layer].some(entry => entry.key === key)) ?? 'absent';
  };

  it('HTTP Request: the bearer token, the user name and password, and the body come up with the choice that brings them', () => {
    const http = catalogue.http_request;
    expect(where(http, { auth_mode: 'bearer' }, 'bearer_token')).toBe('shown');
    expect(where(http, { auth_mode: 'basic' }, 'username')).toBe('shown');
    expect(where(http, { auth_mode: 'basic' }, 'password')).toBe('shown');
    expect(where(http, { body_format: 'json' }, 'body')).toBe('shown');
    for (const key of ['bearer_token', 'username', 'password', 'body']) expect(where(http, {}, key)).toBe('absent');
  });

  it('Freyja: the sample name comes up when it is to be typed', () => {
    const freyja = catalogue.freyja_demix;
    expect(where(freyja, {}, 'sample_name')).toBe('absent');
    expect(where(freyja, { sample_name_source: 'manual' }, 'sample_name')).toBe('shown');
  });

  it('a field that shows with the default as well keeps its place when the choice changes', () => {
    const meta: NodeMetadata = {
      id: 'table', display_name: 'Table', category: 'utils',
      input_types: { optional: {
        format: { type: 'STRING', options: ['csv', 'tsv', 'json'], default: 'csv' },
        delimiter_note: { type: 'STRING', default: '', displayOptions: { show: { format: ['csv', 'tsv'] } } },
        ...Object.fromEntries(['p1', 'p2', 'p3', 'p4', 'p5', 'p6'].map(key => [key, { type: 'INT', default: 0 }])),
      } },
    };
    expect(where(meta, {}, 'delimiter_note')).toBe('more');
    expect(where(meta, { format: 'tsv' }, 'delimiter_note')).toBe('more');
  });
});

describe('the file picker in a folder of 2,000 files', () => {
  afterEach(() => vi.restoreAllMocks());

  it('draws its first 300 entries, folders first, and says how to find the rest', async () => {
    render(<WorkspaceFilePicker onPick={() => {}} onClose={() => {}} />);
    await waitFor(() => expect(document.querySelectorAll('.file-picker-row')).toHaveLength(300));
    const names = [...document.querySelectorAll('.file-picker-name')].map(el => el.textContent);
    expect(names.slice(0, 3)).toEqual(['Archive', 'qc', 'sample_00000_R1.fastq.gz']);
    expect(screen.getByRole('status')).toHaveTextContent('The first 300 of 2002 are shown. Type in the filter to narrow the list.');
  });

  it('finds an entry beyond the first 300 by its name, without sorting the folder again', async () => {
    const onPick = vi.fn();
    render(<WorkspaceFilePicker onPick={onPick} onClose={() => {}} />);
    await waitFor(() => expect(document.querySelectorAll('.file-picker-row')).toHaveLength(300));
    const sort = vi.spyOn(Array.prototype, 'sort');

    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'sample_01999' } });

    expect(sort.mock.contexts.filter(array => (array as unknown[]).length > 100)).toEqual([]);
    const rows = document.querySelectorAll('.file-picker-row');
    expect(rows).toHaveLength(1);
    expect(screen.queryByRole('status')).toBeNull();
    fireEvent.click(rows[0]);
    expect(onPick).toHaveBeenCalledWith('reads/sample_01999_R1.fastq.gz');
  });
});

describe('a number typed with a decimal comma', () => {
  const float = { type: 'FLOAT' };

  it('reads one comma as the decimal point', () => {
    expect(validateNumber('0,5', float)).toEqual({ value: 0.5 });
    expect(validateNumber('-2,25', float)).toEqual({ value: -2.25 });
    expect(validateNumber('0,125', float)).toEqual({ value: 0.125 });
    expect(validateNumber('1,5', { type: 'INT' })).toEqual({ error: 'not-integer' });
  });

  it('still refuses thousands separators and mixed marks, and says what it expects', async () => {
    for (const text of ['1,000', '12,500', '1,000,000', '1.234,5', '1,234.5', '1,2,3']) {
      expect(validateNumber(text, float)).toEqual({ error: 'not-a-number' });
    }
    expect(i18n.t('canvas.field.notANumber')).toBe('Enter a number, like 1500 or 0.5');
    await setLanguage('es');
    expect(i18n.t('canvas.field.notANumber')).toBe('Introduce un número, como 1500 o 0,5');
  });
});

describe('Cut and Paste with links inside a subgraph', () => {
  const info: ObjectInfo = {
    python_code: {
      id: 'python_code', display_name: 'Python', category: 'utils',
      input_types: { optional: { data: { type: 'ANY' } } },
      return_names: ['result', 'out'], return_types: ['ANY', 'ANY'],
    },
  };
  const tool = (id: string, x: number, y = 0): WorkflowNode => ({ id, type: 'python_code', position: [x, y], params: {} });
  // inputA -> sub1 (port in__innerX__data -> innerX.data); innerX -> innerY; sub1 (port out__innerY__result <- innerY.result) -> sink.
  const workflow = () => workflowOf([
    tool('inputA', 0, 100),
    {
      id: 'sub1', type: 'subgraph', position: [300, 100], ui: { title: 'My Sub' },
      params: {
        workflow: {
          version: '2.0', app: 'bionodulo', name: 'Sub', description: '', outputs: {},
          nodes: [tool('innerX', 0), tool('innerY', 400)],
          edges: [{ id: 'e-xy', from: { node: 'innerX', output: 'result' }, to: { node: 'innerY', input: 'data' } }],
        },
        input_ports: [{ name: 'in__innerX__data', type: 'ANY', innerNodeId: 'innerX', innerSlot: 'data' }],
        output_ports: [{ name: 'out__innerY__result', type: 'ANY', innerNodeId: 'innerY', innerSlot: 'result' }],
      },
    },
    tool('sink', 700, 100),
  ], [
    { id: 'e1', from: { node: 'inputA', output: 'out' }, to: { node: 'sub1', input: 'in__innerX__data' } },
    { id: 'e2', from: { node: 'sub1', output: 'out__innerY__result' }, to: { node: 'sink', input: 'data' } },
  ]);
  const sub = (app: RefObject<AppHandle>) => at(app.current.nodes(), 'sub1');
  const inner = (app: RefObject<AppHandle>) => (sub(app).params.workflow as { nodes: WorkflowNode[] }).nodes;
  const rootLinks = (app: RefObject<AppHandle>) => app.current.edges().map(edge => `${edge.from.node}.${edge.from.output}->${edge.to.node}.${edge.to.input}`);

  async function enterSub(): Promise<RefObject<AppHandle>> {
    const app = await mountCanvas(workflow(), info);
    fireEvent.doubleClick((await screen.findByText('My Sub')).closest('.bio-node')!);
    await waitFor(() => expect(document.querySelector('.bio-node[data-node-id="sub1.innerX"]')).not.toBeNull());
    return app;
  }
  async function cut(app: RefObject<AppHandle>, id: string) {
    act(() => requestNodeSelection([`sub1.${id}`]));
    await waitFor(() => expect(app.current.canvas!.getSelectedNodeIds()).toEqual([`sub1.${id}`]));
    await act(async () => { await executeCommand('canvas.cut'); });
    await waitFor(() => expect(inner(app).some(node => node.id === id)).toBe(false));
  }

  it('brings back the input port the cut took, on the pasted node, and the link to it on the level above', async () => {
    const app = await enterSub();
    await cut(app, 'innerX');
    expect(sub(app).params.input_ports).toEqual([]);
    expect(rootLinks(app)).toEqual(['sub1.out__innerY__result->sink.data']);

    await act(async () => { await executeCommand('canvas.pasteWithLinks', { at: { x: 0, y: 300 } }); });
    await waitFor(() => expect(inner(app)).toHaveLength(2));

    const pasted = inner(app).find(node => node.id !== 'innerY')!;
    expect(sub(app).params.input_ports).toEqual([{ name: 'in__innerX__data', type: 'ANY', innerNodeId: pasted.id, innerSlot: 'data' }]);
    expect(rootLinks(app)).toEqual(['sub1.out__innerY__result->sink.data', 'inputA.out->sub1.in__innerX__data']);

    // The paste and the port it brought back are one step.
    act(() => app.current.undo());
    expect(inner(app).map(node => node.id)).toEqual(['innerY']);
    expect(sub(app).params.input_ports).toEqual([]);
    expect(rootLinks(app)).toEqual(['sub1.out__innerY__result->sink.data']);
  });

  it('brings back an output port and the links it fed on the level above', async () => {
    const app = await enterSub();
    await cut(app, 'innerY');
    expect(sub(app).params.output_ports).toEqual([]);

    await act(async () => { await executeCommand('canvas.pasteWithLinks', { at: { x: 400, y: 300 } }); });
    await waitFor(() => expect(inner(app)).toHaveLength(2));

    const pasted = inner(app).find(node => node.id !== 'innerX')!;
    expect(sub(app).params.output_ports).toEqual([{ name: 'out__innerY__result', type: 'ANY', innerNodeId: pasted.id, innerSlot: 'result' }]);
    expect(rootLinks(app)).toContain('sub1.out__innerY__result->sink.data');
  });

  it('a plain Paste leaves them out, as it leaves out every link from outside', async () => {
    const app = await enterSub();
    await cut(app, 'innerX');
    await act(async () => { await executeCommand('canvas.paste', { at: { x: 0, y: 300 } }); });
    await waitFor(() => expect(inner(app)).toHaveLength(2));
    expect(sub(app).params.input_ports).toEqual([]);
    expect(rootLinks(app)).toEqual(['sub1.out__innerY__result->sink.data']);
  });

  it('a second Paste with links does not make the port twice, and says the link was left out', async () => {
    const app = await enterSub();
    await cut(app, 'innerX');
    await act(async () => { await executeCommand('canvas.pasteWithLinks', { at: { x: 0, y: 300 } }); });
    await waitFor(() => expect(inner(app)).toHaveLength(2));
    const info = vi.spyOn(toast, 'info');
    onTestFinished(() => info.mockRestore());
    await act(async () => { await executeCommand('canvas.pasteWithLinks', { at: { x: 0, y: 600 } }); });
    await waitFor(() => expect(inner(app)).toHaveLength(3));
    expect(sub(app).params.input_ports).toHaveLength(1);
    expect(rootLinks(app).filter(link => link.endsWith('sub1.in__innerX__data'))).toHaveLength(1);
    expect(info).toHaveBeenCalledWith('1 link to or from the copy was left out: the node at its other end is not here or does not fit');
  });

  it('says so when a Paste with links on another level leaves out the link an output port fed', async () => {
    const app = await enterSub();
    await cut(app, 'innerY');
    expect(rootLinks(app)).toEqual(['inputA.out->sub1.in__innerX__data']);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    await waitFor(() => expect(document.querySelector('.bio-node[data-node-id="sink"]')).not.toBeNull());
    const info = vi.spyOn(toast, 'info');
    onTestFinished(() => info.mockRestore());

    await act(async () => { await executeCommand('canvas.pasteWithLinks', { at: { x: 0, y: 400 } }); });
    await waitFor(() => expect(app.current.nodes()).toHaveLength(4));

    // Neither the port nor the link to sink comes back on the root level, and
    // neither does the link from innerX, which is not on it: two links left out.
    expect(sub(app).params.output_ports).toEqual([]);
    expect(rootLinks(app)).toEqual(['inputA.out->sub1.in__innerX__data']);
    expect(info).toHaveBeenCalledWith('2 links to or from the copy were left out: the nodes at their other ends are not here or do not fit');
  });

  it('counts the recorded links not made again, in both directions, and a port without links as none', () => {
    const graph = workflow();
    const ports = (graph.nodes[1].params as { input_ports: Record<string, unknown>[]; output_ports: Record<string, unknown>[] });
    const cutPort = (direction: 'input' | 'output', links: PortLink[]) => ({
      direction, entry: { ...(direction === 'input' ? ports.input_ports[0] : ports.output_ports[0]) }, index: 0,
      node: direction === 'input' ? 'innerX' : 'innerY', slot: direction === 'input' ? 'data' : 'result', links,
    });
    const intoSub: PortLink = { ...graph.edges[0], otherType: 'python_code' };
    const toSink: PortLink = { ...graph.edges[1], otherType: 'python_code' };
    const emptied = (wf: Workflow) => {
      const host = wf.nodes[1];
      const params = { ...host.params, input_ports: [], output_ports: [], workflow: { ...(host.params.workflow as object), nodes: [] } };
      return { nodes: [wf.nodes[0], { ...host, params }, wf.nodes[2]], edges: [] as WorkflowEdge[] };
    };
    const idMap = new Map([['innerX', 'sub1.px'], ['innerY', 'sub1.py']]);
    const boundary: CutBoundary = { path: ['sub1'], ports: [cutPort('input', [intoSub]), cutPort('output', [toSink])] };

    // On the level of the cut, both ports and both links come back.
    expect(restoreBoundary(emptied(graph), ['sub1'], boundary, idMap).missing).toBe(0);
    // On another level, every recorded link is left out, the one out of the copy too.
    expect(restoreBoundary(emptied(graph), [], boundary, idMap).missing).toBe(2);
    // A restored port whose link cannot be made again (sink is now of another type) counts that link.
    const changed = emptied(graph);
    changed.nodes[2] = { ...changed.nodes[2], type: 'trim' };
    const back = restoreBoundary(changed, ['sub1'], boundary, idMap);
    expect(back.missing).toBe(1);
    expect(back.edges.map(edge => edge.id)).toEqual(['e1']);
    // An input port no link fed leaves out nothing, wherever it is pasted.
    const bare: CutBoundary = { path: ['sub1'], ports: [cutPort('input', [])] };
    expect(restoreBoundary(emptied(graph), [], bare, idMap).missing).toBe(0);
    expect(restoreBoundary(emptied(graph), ['sub1'], bare, idMap).missing).toBe(0);
  });

  it('travels with the copy on the clipboard, and a malformed one is left out', () => {
    const payload: ClipboardPayload = {
      v: 1, kind: 'bionodulo/nodes', nodes: [tool('innerX', 0)], edges: [], incoming: [], bbox: { x: 0, y: 0, width: 220, height: 90 },
      boundary: { path: ['sub1'], ports: [{
        direction: 'input', entry: { name: 'in__innerX__data', type: 'ANY', innerNodeId: 'innerX', innerSlot: 'data' }, index: 0,
        node: 'innerX', slot: 'data', links: [{ id: 'e1', from: { node: 'inputA', output: 'out' }, to: { node: 'sub1', input: 'in__innerX__data' }, otherType: 'python_code' }],
      }] },
    };
    expect(parseClipboardText(clipboardText(payload))?.boundary).toEqual(payload.boundary);
    const broken = { ...payload, boundary: { path: ['sub1'], ports: [{ direction: 'sideways' }] } } as unknown as ClipboardPayload;
    expect(parseClipboardText(clipboardText(broken))).not.toHaveProperty('boundary');
  });
});

describe('Arrange with frames', () => {
  const size = () => ({ width: 220, height: 90 });
  const rectOf = (node: WorkflowNode) => ({
    x: node.position[0], y: node.position[1], width: node.ui?.width ?? 220, height: node.ui?.height ?? 90,
  });
  const overlap = (a: ReturnType<typeof rectOf>, b: ReturnType<typeof rectOf>) =>
    a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  const start = () => [
    frame('g', 0, 0, 600, 300), trimNode('c', 40, 60, { parentId: 'g' }), trimNode('p', -700, 900, { ui: { pinned: true } }),
    ...Array.from({ length: 12 }, (_, i) => trimNode(`l${i}`, i === 0 ? -300 : 900 + i * 300, i === 0 ? 0 : 500)),
  ];

  it('packs the loose nodes clear of every frame, the nodes in it and the pinned nodes', () => {
    const arranged = arrangeNodes(start(), [], size, 16 / 9);
    const staying = arranged.filter(node => ['g', 'c', 'p'].includes(node.id));
    expect(staying).toEqual(start().filter(node => ['g', 'c', 'p'].includes(node.id)));
    const loose = arranged.filter(node => node.id.startsWith('l'));
    const hits = loose.flatMap(node => staying.filter(other => overlap(rectOf(node), rectOf(other))).map(other => `${node.id} on ${other.id}`));
    expect(hits).toEqual([]);
  });

  it('leaves the packing where it was when nothing is in its way', () => {
    const nodes = Array.from({ length: 4 }, (_, i) => trimNode(`l${i}`, 100 + i * 50, 200));
    const withFrameAway = [frame('far', 5000, 5000, 400, 300), ...nodes];
    const alone = arrangeNodes(nodes, [], size, 16 / 9);
    const beside = arrangeNodes(withFrameAway, [], size, 16 / 9).slice(1);
    expect(beside.map(node => node.position)).toEqual(alone.map(node => node.position));
  });

  it('on the canvas, leaves no loose node on a frame and no node in a frame it is not on', async () => {
    const app = await mountCanvas(workflowOf(start()));
    await act(async () => { app.current.canvas!.autoLayout(); });
    const nodes = app.current.nodes();
    const g = at(nodes, 'g');
    expect(g.ui).toMatchObject({ width: 600, height: 300 });
    for (const node of nodes.filter(n => n.id.startsWith('l'))) {
      expect(node.parentId).toBeUndefined();
      expect(overlap(rectOf(node), rectOf(g))).toBe(false);
    }
    expect(at(nodes, 'c')).toMatchObject({ position: [40, 60], parentId: 'g' });
  });
});

describe('header and frame title colours', () => {
  const light = ['#ff0', '#fde04780', 'yellow', 'YELLOW', 'rgb(253, 224, 71)', 'rgb(253 224 71 / 50%)', 'hsl(50, 98%, 64%)', 'lightgoldenrodyellow'];

  it('reads every form a node colour can take', () => {
    expect(parseColor('#ff0')).toEqual([255, 255, 0]);
    expect(parseColor('#fde04780')).toEqual([253, 224, 71]);
    expect(parseColor('#FDE047')).toEqual([253, 224, 71]);
    expect(parseColor('#fe08')).toEqual([255, 238, 0]);
    expect(parseColor('yellow')).toEqual([255, 255, 0]);
    expect(parseColor('rgba(253,224,71,0.5)')).toEqual([253, 224, 71]);
    expect(hexColor('hsl(120 100% 25%)')).toBe('#008000');
    expect(hexColor('rebeccapurple')).toBe('#663399');
    for (const nonsense of ['', 'not a colour', '#12', '#ggg', 'rgb(1,2)', 'hsl(10, 20, 30)', 'url(x)']) expect(parseColor(nonsense)).toBeNull();
  });

  it('puts dark text on light colours in short hex, alpha hex, rgb(), hsl() or by name, at 4.5:1', () => {
    for (const color of light) {
      expect(textColorOn(color)).toBe(DARK_TEXT_ON_COLOR);
      expect(contrastRatio(textColorOn(color), hexColor(color)!)).toBeGreaterThanOrEqual(TEXT_CONTRAST);
    }
    expect(textColorOn('#1e3a8a')).toBe('#ffffff');
    expect(textColorOn('navy')).toBe('#ffffff');
    expect(textColorOn('not a colour')).toBe('#ffffff');
  });

  it('draws a node whose colour cannot be read in its category colour, so its title is chosen for what is drawn', () => {
    const meta = catalogue.http_request;
    const options = { objectInfo: catalogue, defaultShape: 'rounded', fallbackTitle: 'Node', paramDensity: 'compact' as const };
    const node = (color: string): WorkflowNode => ({ id: 'n', type: 'http_request', position: [0, 0], params: {}, ui: { color } });
    expect(toGraphNode(node('not a colour'), { inputs: new Set(), outputs: new Set() }, options).graph.color).toBe(nodeColor(meta));
    expect(toGraphNode(node('#ff0'), { inputs: new Set(), outputs: new Set() }, options).graph.color).toBe('#ff0');
  });

  it('gives a frame title 4.5:1 on the frame\'s tint over the canvas of every built-in palette', () => {
    const colors = [
      ...ALL_TYPE_COLORS, ...NODE_CATEGORIES.map(category => category.color), GROUP_DEFAULT_COLOR,
      '#fde047', '#ffffff', '#000000', '#808080', ...light, 'not a colour',
    ];
    // Fluorescence draws the title a step nearer to white (styles/fluorescence.css).
    const lift = /\.bio-group-node-label \{ color: color-mix\(in srgb, var\(--bio-group-title-dark\) (\d+)%, white\)/
      .exec(readFileSync(resolve(__dirname, '../styles/fluorescence.css'), 'utf8'));
    const share = Number(lift?.[1]) / 100;
    const drawn = (paletteId: string, title: string) => (paletteId === 'fluorescence'
      ? hexColor(`rgb(${parseColor(title)!.map(value => value * share + 255 * (1 - share)).join(' ')})`)!
      : title);
    const misses: string[] = [];
    for (const palette of BUILT_IN_PALETTES) {
      const mode = palette.mode ?? 'light';
      const canvas = parseColor(completePalette(palette)[mode].canvas)!;
      for (const color of colors) {
        const tint = parseColor(color) ?? parseColor(frameTitleColor(color, mode))!;
        const body = hexColor(`rgb(${canvas.map((value, i) => value + (tint[i] - value) * 0.09).join(' ')})`)!;
        const title = drawn(palette.id, frameTitleColor(color, mode));
        const ratio = contrastRatio(title, body);
        if (ratio < TEXT_CONTRAST) misses.push(`${palette.id} ${color} -> ${title} on ${body}: ${ratio.toFixed(2)}`);
      }
    }
    expect(misses).toEqual([]);
    // A yellow frame on the light canvas: the title, not the frame's own yellow.
    expect(contrastRatio('#fde047', '#eef3f4')).toBeLessThan(1.5);
    expect(frameTitleColor('#fde047', 'light')).not.toBe('#fde047');
    // A colour that already reads is kept.
    expect(frameTitleColor('#1e3a8a', 'light')).toBe('#1e3a8a');
  });

  it('hands the frame its titles in both palettes, and the default frame colour for one it cannot read', async () => {
    await mountCanvas(workflowOf([
      frame('yellow', 0, 0, 400, 200, { color: '#fde047' }), frame('odd', 0, 400, 400, 200, { color: 'not a colour' }),
    ]));
    const style = (id: string) => nodeEl(id).querySelector<HTMLElement>('.bio-group-node')!.style;
    expect(style('yellow').getPropertyValue('--bio-group-title-light')).toBe(frameTitleColor('#fde047', 'light'));
    expect(style('yellow').getPropertyValue('--bio-group-title-dark')).toBe(frameTitleColor('#fde047', 'dark'));
    expect(style('odd').getPropertyValue('--bio-group-color')).toBe(GROUP_DEFAULT_COLOR);
    expect(style('odd').getPropertyValue('--bio-group-title-light')).toBe(frameTitleColor(GROUP_DEFAULT_COLOR, 'light'));
  });
});
