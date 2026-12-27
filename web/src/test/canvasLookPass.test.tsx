// What the live look of the editor found on the canvas and the node body, and
// how it now behaves: a paste keeps the view unless the copy would be out of
// sight; an emptied required field is marked; comment and log popovers stay
// inside the canvas; the node count is the shown level's; the node body keeps
// its columns and its port labels apart, and the port tooltip speaks in words.
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { createRef, useState, type RefObject } from 'react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import { resetClipboardMirror } from '../components/canvas/clipboard';
import { startTitleEdit } from '../components/canvas/InlineTitle';
import { COMMENT_POPOVER } from '../components/canvas/NodeComments';
import { LOG_POPOVER, popoverPosition, type PopoverAnchor, type PopoverPlacement } from '../components/canvas/popoverPlacement';
import NodeWidgets from '../components/canvas/NodeWidgets';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import ParamControl from '../components/canvas/ParamControl';
import { BioNodeActionsContext, type BioNodeActions } from '../components/canvas/bioNodeActions';
import { typeInWords } from '../components/canvas/CanvasTooltip';
import { handUpGraph, type Graph } from '../components/canvas/hooks/useSubgraphView';
import { restoreBoundary, type CutBoundary } from '../components/canvas/model/cutBoundary';
import { distinctChars, distinctWidth, portColumns } from '../components/canvas/portLabels';
import { useWorkflowSummary } from '../components/layout/status-island/WorkflowStats';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';
import i18n, { setLanguage } from '../i18n';
import * as logging from '../state/logging';
import { enterSubgraphAtom, resetSubgraphNavAtom } from '../state/subgraphNav';
import type { InputSpec, NodeMetadata, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { revealCamera, type FrameCover } from '../utils/cameraPolicy';
import { requiredParamUnset } from '../utils/paramValidation';
import { partitionParams } from '../utils/paramVisibility';
import { CanvasHarness, link, measureCanvasInTests, trimInfo, trimNode, type HarnessHandle } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(resetSubgraphNavAtom);
  resetClipboardMirror();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

// A 1024 x 700 window: the canvas below the tab bar, right of the rail, with
// the zoom buttons in its bottom-left corner and the minimap in the bottom-right.
const COVER: FrameCover = {
  width: 960, height: 624,
  edges: { top: 0, right: 0, bottom: 0, left: 0 },
  corners: [{ x: 15, y: 470, width: 32, height: 140 }, { x: 790, y: 480, width: 160, height: 130 }],
};
const onScreen = (camera: { x: number; y: number; zoom: number }, box: { x: number; y: number; width: number; height: number }) => ({
  left: box.x * camera.zoom + camera.x, top: box.y * camera.zoom + camera.y,
  right: (box.x + box.width) * camera.zoom + camera.x, bottom: (box.y + box.height) * camera.zoom + camera.y,
});

describe('a paste keeps the view', () => {
  const camera = { x: -100, y: -50, zoom: 0.72 };

  it('moves nothing when the copy is in sight', () => {
    expect(revealCamera(COVER, camera, { x: 400, y: 200, width: 220, height: 120 }, 0.1)).toBeNull();
  });

  it('pans by the least that brings a copy in, at the same zoom, never raising it', () => {
    const box = { x: 1300, y: 300, width: 220, height: 120 };
    const moved = revealCamera(COVER, camera, box, 0.1)!;
    expect(moved.zoom).toBe(0.72);
    expect(moved.y).toBe(camera.y);
    const shown = onScreen(moved, box);
    expect(shown.right).toBeLessThanOrEqual(COVER.width);
    // Only as far as the margin a fit keeps: the copy ends near the right edge, not in the middle.
    expect(shown.right).toBeGreaterThan(COVER.width - 60);
  });

  it('keeps the copy clear of the minimap it would land under', () => {
    const box = { x: 1300, y: 820, width: 220, height: 120 };
    const moved = revealCamera(COVER, camera, box, 0.1)!;
    expect(moved.zoom).toBe(0.72);
    const shown = onScreen(moved, box);
    const map = COVER.corners[1];
    const clear = shown.bottom <= map.y || shown.right <= map.x;
    expect(clear).toBe(true);
  });

  it('lowers the zoom only for a copy larger than the canvas, and only as far as it must', () => {
    const big = { x: 0, y: 0, width: 2400, height: 400 };
    const moved = revealCamera(COVER, camera, big, 0.1)!;
    expect(moved.zoom).toBeLessThan(0.72);
    expect(moved.zoom).toBeGreaterThan(0.3);
    // Never raised, even when the copy is small and far away at a low zoom.
    const low = revealCamera(COVER, { x: 0, y: 0, zoom: 0.3 }, { x: 5000, y: 0, width: 100, height: 60 }, 0.1)!;
    expect(low.zoom).toBe(0.3);
  });

  async function mount(nodes: WorkflowNode[], edges: WorkflowEdge[] = []) {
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

  it('on the canvas: a paste in sight leaves the camera; one out of sight pans it at the same zoom', async () => {
    const { view, harness } = await mount([trimNode('a', 100, 100)]);
    act(() => requestNodeSelection(['a']));
    await waitFor(() => expect(view.container.querySelector('.react-flow__node.selected')).not.toBeNull());
    act(() => harness.current.canvas!.setViewport({ x: 0, y: 0, scale: 0.72 }));
    await act(async () => { await executeCommand('canvas.copy'); });

    await act(async () => { await executeCommand('canvas.paste', { at: { x: 400, y: 300 } }); });
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(2));
    expect(harness.current.canvas!.getViewport()).toEqual({ x: 0, y: 0, scale: 0.72 });

    await act(async () => { await executeCommand('canvas.paste', { at: { x: 4000, y: 300 } }); });
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(3));
    await waitFor(() => expect(harness.current.canvas!.getViewport().x).toBeLessThan(-2000), { timeout: 2000 });
    expect(harness.current.canvas!.getViewport()).toMatchObject({ y: 0, scale: 0.72 });
  });

  it('Cut then Paste hands up no link to a node that is gone, so nothing is dropped or logged', async () => {
    const logged = vi.spyOn(logging, 'logError');
    // As the app holds a tab: each half the canvas hands up is applied on its
    // own and the tab normalised, which drops (and logs) a link to a missing node.
    const canvasRef = createRef<WorkflowCanvasRef>();
    let held: OpenWorkflow = normalizeWorkflow({
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'Look',
      nodes: [trimNode('a', 0, 0), trimNode('b', 400, 0)], edges: [link('a', 'b')],
    } as unknown as Workflow);
    function Tab() {
      const [wf, setWf] = useState(held);
      const apply = (partial: Partial<Workflow>) => setWf(prev => { held = normalizeWorkflow({ ...prev, ...partial }); return held; });
      return (
        <WorkflowCanvas ref={canvasRef} nodes={wf.nodes} edges={wf.edges} objectInfo={trimInfo} workflowId="wf" workflowName="Look"
          onNodesChange={nodes => apply({ nodes })} onEdgesChange={edges => apply({ edges })} onPushHistory={() => undefined}
          onExecuteSelected={() => undefined} snapToGrid={false} showMinimap={false} />
      );
    }
    const commands = installTestCommands({ get canvas() { return canvasRef.current; }, hasSelection: true });
    onTestFinished(commands.dispose);
    const view = render(<Tab />);
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(2));
    act(() => requestNodeSelection(['b']));
    await waitFor(() => expect(view.container.querySelector('.react-flow__node.selected')).not.toBeNull());

    await act(async () => { await executeCommand('canvas.cut'); });
    await waitFor(() => expect(held.nodes.map(node => node.id)).toEqual(['a']));
    expect(held.edges).toEqual([]);
    await act(async () => { await executeCommand('canvas.paste', { at: { x: 400, y: 300 } }); });
    await waitFor(() => expect(held.nodes).toHaveLength(2));
    expect(logged.mock.calls.filter(([scope]) => scope === 'workflow.edges.dropped')).toEqual([]);
  });
});

describe('a new document is handed up in halves that never leave a link dangling', () => {
  const node = (id: string): WorkflowNode => ({ id, type: 'trim', position: [0, 0], params: {} });
  const edge = (from: string, to: string): WorkflowEdge => link(from, to);
  const run = (root: Graph, next: Graph) => {
    const steps: string[] = [];
    let state = root;
    const check = () => {
      const ids = new Set(state.nodes.map(n => n.id));
      expect(state.edges.every(e => ids.has(e.from.node) && ids.has(e.to.node)), JSON.stringify(state)).toBe(true);
    };
    handUpGraph(root, next,
      nodes => { steps.push('nodes'); state = { ...state, nodes }; check(); },
      edges => { steps.push('edges'); state = { ...state, edges }; check(); });
    expect(state).toEqual(next);
    return steps;
  };

  it('links that go before the nodes they leave', () => {
    expect(run({ nodes: [node('a'), node('b')], edges: [edge('a', 'b')] }, { nodes: [node('a')], edges: [] })).toEqual(['edges', 'nodes']);
  });

  it('links that come after the nodes they join', () => {
    expect(run({ nodes: [node('a')], edges: [] }, { nodes: [node('a'), node('b')], edges: [edge('a', 'b')] })).toEqual(['nodes', 'edges']);
  });

  it('both at once: the links that can stay first, then the nodes, then the rest', () => {
    const root = { nodes: [node('a'), node('b'), node('c')], edges: [edge('a', 'b'), edge('b', 'c')] };
    const next = { nodes: [node('a'), node('c'), node('s')], edges: [edge('a', 's'), edge('s', 'c')] };
    expect(run(root, next)).toEqual(['edges', 'nodes', 'edges']);
  });

  it('only a half that changed', () => {
    const nodes = [node('a')];
    const edges: WorkflowEdge[] = [];
    expect(run({ nodes, edges }, { nodes: [node('a'), node('b')], edges })).toEqual(['nodes']);
    expect(run({ nodes, edges }, { nodes, edges: [edge('a', 'a')] })).toEqual(['edges']);
  });
});

describe('an emptied required field is marked on the node', () => {
  const file: InputSpec = { type: 'STRING', accept: '.fastq' } as InputSpec;
  const mountField = (spec: InputSpec, optional = false, value: unknown = '') => {
    const onCommit = vi.fn();
    const view = render(<ReactFlowProvider><ParamControl variant="node" pKey="path" spec={spec} value={value} optional={optional} onCommit={onCommit} /></ReactFlowProvider>);
    return { view, onCommit, input: () => view.container.querySelector<HTMLInputElement>('input[type="text"]')! };
  };

  it('says Required as the placeholder of an empty required path, red only once an edit has left it empty', () => {
    const { input, onCommit, view } = mountField(file);
    expect(input()).toHaveAttribute('placeholder', 'Required');
    expect(input()).toHaveAttribute('aria-required', 'true');
    // Just added: not red before the user has touched it, as a number's reason shows only after an edit.
    expect(input()).not.toHaveAttribute('aria-invalid');

    fireEvent.focus(input());
    fireEvent.change(input(), { target: { value: 'reads.fastq' } });
    fireEvent.blur(input());
    expect(onCommit).toHaveBeenLastCalledWith('reads.fastq');
    view.rerender(<ReactFlowProvider><ParamControl variant="node" pKey="path" spec={file} value="reads.fastq" optional={false} onCommit={onCommit} /></ReactFlowProvider>);
    expect(input()).not.toHaveAttribute('aria-invalid');

    fireEvent.focus(input());
    fireEvent.change(input(), { target: { value: '' } });
    fireEvent.blur(input());
    view.rerender(<ReactFlowProvider><ParamControl variant="node" pKey="path" spec={file} value="" optional={false} onCommit={onCommit} /></ReactFlowProvider>);
    expect(input()).toHaveAttribute('aria-invalid', 'true');

    // It follows the text: typing a path takes the mark away.
    fireEvent.change(input(), { target: { value: 'r' } });
    expect(input()).not.toHaveAttribute('aria-invalid');
  });

  it('does the same for a required number without a default; an optional one or one with a default is never marked', () => {
    const number = { type: 'INT' } as InputSpec;
    const { input, view, onCommit } = mountField(number, false, 4);
    fireEvent.focus(input());
    fireEvent.change(input(), { target: { value: '' } });
    fireEvent.blur(input());
    expect(onCommit).toHaveBeenLastCalledWith(undefined);
    view.rerender(<ReactFlowProvider><ParamControl variant="node" pKey="path" spec={number} value={undefined} optional={false} onCommit={onCommit} /></ReactFlowProvider>);
    expect(input()).toHaveAttribute('aria-invalid', 'true');
    cleanup();

    const optional = mountField({ type: 'STRING' } as InputSpec, true);
    expect(optional.input()).not.toHaveAttribute('placeholder', 'Required');
    cleanup();
    const withDefault = mountField({ type: 'INT', default: 3 } as InputSpec, false, undefined);
    fireEvent.focus(withDefault.input());
    fireEvent.change(withDefault.input(), { target: { value: '' } });
    fireEvent.blur(withDefault.input());
    expect(withDefault.input()).not.toHaveAttribute('aria-invalid');
  });

  it.each(['node', 'inspector'] as const)('does not call a text required whose declared default is empty, in the %s', variant => {
    const field = (spec: InputSpec) => {
      const onCommit = vi.fn();
      const control = (value: string) => <ParamControl variant={variant} pKey="value" spec={spec} value={value} optional={false} onCommit={onCommit} />;
      const view = render(control('case'));
      const input = view.container.querySelector<HTMLInputElement>('input[type="text"]')!;
      fireEvent.focus(input);
      fireEvent.change(input, { target: { value: '' } });
      fireEvent.blur(input);
      expect(onCommit).toHaveBeenLastCalledWith('');
      view.rerender(control(''));
      return input;
    };
    // Value of Filter Rows.
    const mayBeEmpty = field({ type: 'STRING', default: '' });
    expect(mayBeEmpty).not.toHaveAttribute('placeholder', 'Required');
    expect(mayBeEmpty).not.toHaveAttribute('aria-required');
    expect(mayBeEmpty).not.toHaveAttribute('aria-invalid');
    cleanup();
    // Without a default nobody said that it may be empty, and an input file has to be there.
    for (const spec of [{ type: 'STRING' }, { type: 'STRING', default: '', accept: '.fastq' }] as InputSpec[]) {
      const required = field(spec);
      expect(required).toHaveAttribute('placeholder', 'Required');
      expect(required).toHaveAttribute('aria-required', 'true');
      expect(required).toHaveAttribute('aria-invalid', 'true');
      cleanup();
    }
  });

  it('is one rule: required, not linked, and no value of its own or from a default', () => {
    expect(requiredParamUnset({ required: true, linked: false, value: '  ', spec: {} })).toBe(true);
    expect(requiredParamUnset({ required: true, linked: false, value: undefined, spec: { default: '' } })).toBe(true);
    expect(requiredParamUnset({ required: true, linked: false, value: undefined, spec: { default: 'hg38' } })).toBe(false);
    expect(requiredParamUnset({ required: true, linked: true, value: '', spec: {} })).toBe(false);
    expect(requiredParamUnset({ required: false, linked: false, value: '', spec: {} })).toBe(false);
    expect(requiredParamUnset({ required: true, linked: false, value: 0, spec: {} })).toBe(false);
  });
});

describe('popovers stay inside the canvas', () => {
  // The canvas of a 1024 x 700 window: below the tab bar, right of the rail.
  const area: PopoverAnchor = { left: 64, top: 76, right: 1024, bottom: 700 };
  const corners: Record<string, PopoverAnchor> = {
    'top left': { left: 70, top: 80, right: 290, bottom: 330 },
    'top right': { left: 800, top: 80, right: 1020, bottom: 330 },
    'bottom left': { left: 70, top: 440, right: 290, bottom: 690 },
    'bottom right': { left: 800, top: 440, right: 1020, bottom: 690 },
  };
  const boxOf = (placement: PopoverPlacement) => {
    const top = placement.top ?? 700 - placement.bottom! - placement.maxHeight;
    return { left: placement.left, top, right: placement.left + placement.width, bottom: top + placement.maxHeight };
  };
  const overlap = (a: PopoverAnchor, b: PopoverAnchor) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

  for (const [size, name] of [[COMMENT_POPOVER, 'comment'], [LOG_POPOVER, 'log']] as const) {
    for (const [corner, node] of Object.entries(corners)) {
      it(`the ${name} popover of a node in the ${corner} corner is wholly in the canvas and beside its node`, () => {
        const box = boxOf(popoverPosition(node, area, 700, size));
        expect(box.left).toBeGreaterThanOrEqual(area.left);
        expect(box.top).toBeGreaterThanOrEqual(area.top);
        expect(box.right).toBeLessThanOrEqual(area.right);
        expect(box.bottom).toBeLessThanOrEqual(area.bottom);
        expect(overlap(box, node)).toBe(false);
      });
    }
  }
});

describe('the node count', () => {
  const tool = (id: string, extra: Partial<WorkflowNode> = {}): WorkflowNode => ({ id, type: 'fastqc', position: [0, 0], params: {}, ...extra });
  const workflow = {
    id: 'wf', version: '2.0', app: 'bionodulo', name: 'Count', edges: [],
    nodes: [
      tool('a'), tool('b'), tool('c'), tool('d'), tool('e'), tool('frame', { type: 'group' }),
      tool('sub', { type: 'subgraph', params: { workflow: { nodes: [tool('i1'), tool('i2'), tool('n', { type: 'note' })], edges: [link('i1', 'i2')] } } }),
    ],
  } as unknown as Workflow;

  it('leaves frames, notes and reroutes out, and counts the level shown: inside a subgraph, its nodes', () => {
    const top = { ...workflow, nodes: workflow.nodes.filter(node => node.id !== 'sub') };
    expect(renderHook(() => useWorkflowSummary(top)).result.current).toMatchObject({ nodes: 5, groups: 1 });
    act(() => getDefaultStore().set(enterSubgraphAtom, { owner: 'wf', level: { nodeId: 'sub', title: 'Sub' } }));
    expect(renderHook(() => useWorkflowSummary(workflow)).result.current).toMatchObject({ nodes: 2, edges: 1, groups: 0 });
  });
});

describe('the node body', () => {
  const meta: NodeMetadata = {
    id: 'tool', display_name: 'Tool', category: 'qc',
    input_types: {
      required: { reads: { type: 'STRING' } },
      optional: {
        threads: { type: 'INT', default: 1 },
        minimum_adapter_overlap_length: { type: 'INT', default: 3, advanced: true },
        notes: { type: 'STRING', default: '', multiline: true },
        ...Object.fromEntries(['label', 'prefix', 'suffix', 'format', 'mode'].map(key => [key, { type: 'STRING', default: '' }])),
      },
    },
    return_names: [], return_types: [],
  } as unknown as NodeMetadata;
  const actions = { setParam: vi.fn(), setParamsExpanded: vi.fn() } as unknown as BioNodeActions;
  const widgets = (expanded: 'more' | 'all' | undefined) => (
    <ReactFlowProvider><BioNodeActionsContext.Provider value={actions}>
      <NodeWidgets nodeId="n" meta={meta} params={{}} linked={[]} layers={partitionParams(meta, {}, [], 'compact')} expanded={expanded} />
    </BioNodeActionsContext.Provider></ReactFlowProvider>
  );
  const sizers = (container: HTMLElement) => [...container.querySelectorAll('.bio-widget-sizer-label')].map(label => label.textContent);

  it('keeps the labels of hidden rows in the label column, with no height, so opening a layer moves no column', () => {
    const closed = render(widgets(undefined));
    // A text box of several lines has its label on its own row and holds no place in the column.
    expect(sizers(closed.container)).toEqual(expect.arrayContaining(['Threads', 'Minimum adapter overlap length']));
    expect(sizers(closed.container)).not.toContain('Notes');
    cleanup();
    const open = render(widgets('all'));
    expect(sizers(open.container)).toEqual([]);
    expect(screen.getByText('Minimum adapter overlap length')).toHaveClass('bio-widget-label');
  });

  it('gives each port label what tells it from the others of its node', () => {
    expect(distinctChars(['Adapter sequence read 1', 'Adapter sequence read 2', 'Reads'])).toEqual([23, 23, 1]);
    expect(distinctChars(['Reads', 'Reads paired'])).toEqual([5, 6]);
    const measure = (text: string) => text.length * 7;
    // "Adapter sequence read 1" and "... 2" need all 23 characters each.
    expect(distinctWidth(['Adapter sequence read 1', 'Adapter sequence read 2'], measure)).toBe(23 * 7);
    expect(distinctWidth(['Reads', 'Report'], measure)).toBe(4 * 7);
  });

  it('lays the port rows out so each column keeps what tells its labels apart while the row has room', () => {
    expect(portColumns(100, 80, 300)).toBe('minmax(100px, max-content) minmax(80px, max-content)');
    // No room for both: the columns share the row as their labels need, with no floor.
    expect(portColumns(200, 180, 300)).toBe('minmax(0, max-content) minmax(0, max-content)');
  });

  it('names a port\'s type in words', () => {
    const t = i18n.t.bind(i18n);
    expect(typeInWords('FASTQ_LIST', t)).toBe('FASTQ list');
    expect(typeInWords('INT', t)).toBe('Whole number');
    expect(typeInWords('', t)).toBe('Any type');
    expect(typeInWords('STRING', t)).toBe('Text');
  });
});

describe('the selection toolbar while a title is renamed', () => {
  it('steps aside for the time of the edit and comes back after it', async () => {
    const harness = createRef<HarnessHandle>();
    const commands = installTestCommands({ get canvas() { return harness.current?.canvas ?? null; }, hasSelection: true });
    onTestFinished(commands.dispose);
    const view = render(<CanvasHarness ref={harness} nodes={[trimNode('a', 0, 0)]} />);
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(1));
    act(() => requestNodeSelection(['a']));
    await waitFor(() => expect(document.querySelectorAll('[role="toolbar"]')).toHaveLength(1));
    act(() => startTitleEdit('a'));
    const field = await screen.findByRole('textbox', { name: 'Title' });
    expect(document.querySelectorAll('[role="toolbar"]')).toHaveLength(0);
    fireEvent.keyDown(field, { key: 'Enter' });
    await waitFor(() => expect(document.querySelectorAll('[role="toolbar"]')).toHaveLength(1));
  });
});

describe('restoring a cut subgraph port', () => {
  it('makes a recorded link again only when it ends at the subgraph node itself', () => {
    const inner = { nodes: [], edges: [] };
    const host: WorkflowNode = { id: 'sub1', type: 'subgraph', position: [0, 0], params: { workflow: inner, input_ports: [], output_ports: [] } };
    const source: WorkflowNode = { id: 'inputA', type: 'python_code', position: [0, 0], params: {} };
    const other: WorkflowNode = { id: 'other', type: 'python_code', position: [0, 0], params: {} };
    const entry = { name: 'in__innerX__data', type: 'ANY', innerNodeId: 'innerX', innerSlot: 'data' };
    // A clipboard text made by hand: the link at the port leads into another node.
    const boundary: CutBoundary = { path: ['sub1'], ports: [{
      direction: 'input', entry, index: 0, node: 'innerX', slot: 'data',
      links: [{ id: 'e1', from: { node: 'inputA', output: 'out' }, to: { node: 'other', input: 'in__innerX__data' }, otherType: 'python_code' }],
    }] };
    const restored = restoreBoundary({ nodes: [source, host, other], edges: [] }, ['sub1'], boundary, new Map([['innerX', 'sub1.px']]));
    expect(restored.edges).toEqual([]);
    expect(restored.missing).toBe(1);
  });
});
