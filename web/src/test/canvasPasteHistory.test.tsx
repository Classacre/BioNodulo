import { act, render, waitFor } from '@testing-library/react';
import { createRef, forwardRef, useImperativeHandle, useRef, useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { resetClipboardMirror, serializeSelection } from '../components/canvas/clipboard';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { setLanguage } from '../i18n';
import type { WorkflowNode } from '../types';
import { measureCanvasInTests, trimInfo, trimNode } from './helpers/canvasHarness';

const selection = vi.hoisted(() => ({ requestNodeSelection: vi.fn() }));
vi.mock('../features/canvasInput/createNode', async importOriginal => ({
  ...await importOriginal<typeof import('../features/canvasInput/createNode')>(),
  requestNodeSelection: selection.requestNodeSelection,
}));
vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

/**
 * A canvas whose history the test controls: `taken` says whether the
 * document was still the one on screen at the end of a step, `failing`
 * makes the next hand-up of nodes throw.
 */
interface Harness {
  canvas: WorkflowCanvasRef | null;
  calls: string[];
  setTaken: (taken: boolean) => void;
  failNext: () => void;
}

const Canvas = forwardRef<Harness, { nodes: WorkflowNode[] }>(function Canvas({ nodes: initial }, ref) {
  const [nodes, setNodes] = useState(initial);
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const calls = useRef<string[]>([]);
  const taken = useRef(true);
  const failing = useRef(false);
  useImperativeHandle(ref, () => ({
    get canvas() { return canvasRef.current; },
    calls: calls.current,
    setTaken: value => { taken.current = value; },
    failNext: () => { failing.current = true; },
  }), []);
  return (
    <WorkflowCanvas
      ref={canvasRef} nodes={nodes} edges={[]} objectInfo={trimInfo} workflowId="paste" workflowName="Paste"
      onNodesChange={next => {
        if (failing.current) {
          failing.current = false;
          throw new Error('hand-up failed');
        }
        if (taken.current) setNodes(next);
      }}
      onEdgesChange={() => undefined}
      onPushHistory={() => calls.current.push('push')}
      onBeginHistory={() => calls.current.push('begin')}
      onEndHistory={() => { calls.current.push('end'); return taken.current; }}
      snapToGrid={false} showMinimap={false}
    />
  );
});

async function mount(nodes: WorkflowNode[]) {
  const harness = createRef<Harness>();
  const view = render(<Canvas ref={harness} nodes={nodes} />);
  await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(nodes.length));
  return harness as { current: Harness };
}

const original = trimNode('original', 0, 0);
const payload = () => serializeSelection([original], [], ['original'])!;

beforeEach(async () => {
  await setLanguage('en');
  resetClipboardMirror();
  selection.requestNodeSelection.mockReset();
});

describe('a paste into the canvas', () => {
  it('selects what it placed when the step was taken', async () => {
    const harness = await mount([original]);
    let placed: WorkflowNode[] = [];
    act(() => { placed = harness.current.canvas!.actions.paste(payload(), { at: { x: 600, y: 400 } }); });

    expect(placed).toHaveLength(1);
    expect(harness.current.calls).toEqual(['begin', 'end']);
    expect(selection.requestNodeSelection).toHaveBeenCalledExactlyOnceWith([placed[0].id]);
  });

  it('asks to select nothing when the document on screen changed meanwhile', async () => {
    const harness = await mount([original]);
    harness.current.setTaken(false);
    let placed: WorkflowNode[] = [original];
    act(() => { placed = harness.current.canvas!.actions.paste(payload(), { at: { x: 600, y: 400 } }); });

    expect(placed).toEqual([]);
    expect(selection.requestNodeSelection).not.toHaveBeenCalled();
  });

  it('ends the step it began when handing up the nodes fails, so later undo steps are not held back', async () => {
    const harness = await mount([original]);
    harness.current.failNext();
    expect(() => harness.current.canvas!.actions.paste(payload(), { at: { x: 600, y: 400 } })).toThrow('hand-up failed');

    expect(harness.current.calls).toEqual(['begin', 'end']);
    expect(selection.requestNodeSelection).not.toHaveBeenCalled();
  });
});

describe('a cut of nothing that can go', () => {
  it('copies and deletes nothing', async () => {
    const harness = await mount([original]);
    expect(harness.current.canvas!.actions.cut(['not-on-the-canvas'])).toBeNull();
    expect(harness.current.calls).toEqual([]);
  });
});
