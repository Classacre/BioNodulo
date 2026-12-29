// "Fit frame to its nodes": a frame takes the box a new group around its nodes
// would have, larger or smaller than it was, as one undo step, and is left
// alone where there is nothing to fit.
import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createRef, type RefObject } from 'react';
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import { fitFrames } from '../components/canvas/model/fitFrame';
import { newNodeSize } from '../features/canvasInput/placement';
import { requestNodeSelection } from '../features/canvasInput/createNode';
import { setLanguage } from '../i18n';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { WorkflowNode } from '../types';
import { CanvasHarness, measureCanvasInTests, trimInfo, trimNode, type HarnessHandle } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const frame = (id: string, x: number, y: number, width: number, height: number, ui: WorkflowNode['ui'] = {}): WorkflowNode => (
  { id, type: 'group', position: [x, y], params: {}, ui: { title: id, width, height, ...ui } });
const inside = (id: string, x: number, y: number, parentId = 'g') => trimNode(id, x, y, { parentId });
/** A frame much larger than the two nodes in it. */
const loose = () => [frame('g', -200, -200, 1000, 600), inside('a', 0, 0), inside('b', 400, 0)];
const boxOf = (nodes: WorkflowNode[], id: string) => {
  const { position, ui } = nodes.find(node => node.id === id)!;
  return [...position, ui?.width, ui?.height];
};

describe('the box of a fitted frame', () => {
  const sizeOf = () => ({ width: 220, height: 90 });

  it('is that of its nodes with the padding of a new group', () => {
    const nodes = loose();
    const fitted = fitFrames(nodes, new Set(['g']), sizeOf);
    expect(boxOf(fitted, 'g')).toEqual([-30, -56, 680, 176]);
    expect(fitted.slice(1)).toEqual(nodes.slice(1));
    expect(fitted[0].ui?.title).toBe('g');
    // Fitted once, it is the same list again.
    expect(fitFrames(fitted, new Set(['g']), sizeOf)).toBe(fitted);
  });

  it('grows as well, for a node that stands out of it', () => {
    expect(boxOf(fitFrames([frame('g', 0, 0, 150, 100), inside('a', 0, 0)], new Set(['g']), sizeOf), 'g')).toEqual([-30, -56, 280, 176]);
  });

  it('is never smaller than the resize handles allow', () => {
    const dot = () => ({ width: 20, height: 20 });
    const reroute: WorkflowNode = { id: 'r', type: 'reroute', position: [0, 0], params: {}, parentId: 'g' };
    expect(boxOf(fitFrames([frame('g', -200, -200, 900, 900), reroute], new Set(['g']), dot), 'g')).toEqual([-30, -56, 140, 106]);
  });

  it('leaves alone an empty frame, a pinned one and those not asked for', () => {
    const nodes = [frame('empty', 0, 0, 500, 500), frame('held', 0, 0, 900, 900, { pinned: true }), inside('a', 0, 100, 'held'), ...loose().slice(0, 2)];
    expect(fitFrames(nodes, new Set(['empty', 'held']), sizeOf)).toBe(nodes);
  });
});

describe('the command', () => {
  beforeEach(async () => {
    await setLanguage('en');
    getDefaultStore().set(resetSubgraphNavAtom);
  });

  async function mount(nodes: WorkflowNode[], select: string[], extra: { readOnlyViewer?: boolean } = {}) {
    const harness = createRef<HarnessHandle>() as RefObject<HarnessHandle>;
    const commands = installTestCommands({
      get canvas() { return harness.current?.canvas ?? null; }, hasSelection: true, ...extra,
    });
    onTestFinished(commands.dispose);
    const view = render(<CanvasHarness ref={harness} nodes={nodes} />);
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
    act(() => requestNodeSelection(select));
    await waitFor(() => expect(harness.current.canvas!.getSelectedNodeIds().sort()).toEqual([...select].sort()));
    return harness;
  }
  /** Runs the command and waits as long as its code may take to load. */
  async function fit(args?: { nodeId: string }): Promise<boolean> {
    let ran = false;
    await act(async () => {
      ran = await executeCommand('canvas.fitFrame', args);
      await import('../components/canvas/model/fitFrame');
      await new Promise(resolve => setTimeout(resolve, 20));
    });
    return ran;
  }

  it('fits the frame its menu was opened on in one undo step; a second run adds none', async () => {
    const harness = await mount(loose(), ['g']);
    expect(await fit({ nodeId: 'g' })).toBe(true);
    expect(boxOf(harness.current.nodes(), 'g')).toEqual([-30, -56, 680, 176]);
    expect(harness.current.nodes().slice(1).map(node => node.position)).toEqual([[0, 0], [400, 0]]);
    expect(harness.current.historySteps()).toBe(1);

    await fit({ nodeId: 'g' });
    expect(harness.current.historySteps()).toBe(1);
  });

  it('fits every selected frame in one step without a target, and no other', async () => {
    const other = (id: string, y: number) => [frame(id, -200, y - 200, 1000, 600), inside(`${id}1`, 0, y, id)];
    const harness = await mount([...loose(), ...other('h', 1000), ...other('i', 2000)], ['g', 'h']);
    await fit();
    expect(boxOf(harness.current.nodes(), 'g')).toEqual([-30, -56, 680, 176]);
    expect(boxOf(harness.current.nodes(), 'h')).toEqual([-30, 944, 280, 176]);
    expect(boxOf(harness.current.nodes(), 'i')).toEqual([-200, 1800, 1000, 600]);
    expect(harness.current.historySteps()).toBe(1);
  });

  it('changes nothing for somebody who may only view, nor without a selected frame', async () => {
    const guest = await mount(loose(), ['g'], { readOnlyViewer: true });
    expect(await fit({ nodeId: 'g' })).toBe(false);
    expect(boxOf(guest.current.nodes(), 'g')).toEqual([-200, -200, 1000, 600]);
    expect(guest.current.historySteps()).toBe(0);
  });

  it('is off while no frame is selected', async () => {
    await mount(loose(), ['a']);
    expect(await fit()).toBe(false);
  });

  it('adds no step for an empty frame, nor for one just made around its nodes', async () => {
    const harness = await mount([frame('empty', 900, 900, 400, 300), trimNode('a', 0, 0), trimNode('b', 400, 0)], ['empty']);
    await fit();
    expect(harness.current.historySteps()).toBe(0);

    act(() => requestNodeSelection(['a', 'b']));
    await waitFor(() => expect(harness.current.canvas!.getSelectedNodeIds()).toHaveLength(2));
    await act(async () => { await executeCommand('canvas.group'); });
    const made = harness.current.nodes()[0];
    expect(made.type).toBe('group');
    act(() => requestNodeSelection([made.id]));
    await waitFor(() => expect(harness.current.canvas!.getSelectedFrameIds()).toEqual([made.id]));
    await fit();
    expect(harness.current.historySteps()).toBe(1);
    expect(harness.current.nodes()[0]).toEqual(made);
  });

  it('takes a node the canvas has not drawn yet at the size its body will have', async () => {
    const harness = await mount(loose(), ['g']);
    const measured = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(0);
    onTestFinished(() => measured.mockRestore());
    // Added after the last measurement: React Flow gives it no size.
    act(() => harness.current.canvas!.actions.paste({
      nodes: [trimNode('p', 0, 0)], edges: [], bbox: { x: 0, y: 0, width: 220, height: 90 },
    } as never, { at: { x: 0, y: 200 } }));
    await waitFor(() => expect(harness.current.nodes()).toHaveLength(4));
    const added = harness.current.nodes()[3];
    expect(added.parentId).toBe('g');
    act(() => requestNodeSelection(['g']));
    await waitFor(() => expect(harness.current.canvas!.getSelectedFrameIds()).toEqual(['g']));
    await fit({ nodeId: 'g' });
    const bottom = added.position[1] + newNodeSize(added, trimInfo.trim).height + 30;
    const [, y, , height] = boxOf(harness.current.nodes(), 'g') as number[];
    expect(y + height).toBe(bottom);
  });
});
