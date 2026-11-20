import { act, renderHook } from '@testing-library/react';
import { useRef, useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { NodeMetadata, Workflow } from '../types';
import { NODE_WIDTH } from '../utils/nodeLayout';
import { createAddNodeFromPalette } from '../features/canvasInput/addNodeFromPalette';
import { workflowDocuments } from '../features/workflow/documents';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { setCanvasPlacementReader } from '../state/canvasViewport';

function graph(): Workflow {
  return { id: 'owned', name: 'Synthetic palette audit', app: 'bionodulo', version: '2.0',
    nodes: ['A', 'C', 'note'].map((text, index) => ({ id: `n${index}`, type: 'string_format',
      position: [index * 400, 0], params: { template: text } })),
    edges: [{ id: 'e1', from: { node: 'n0', output: 'text' }, to: { node: 'n1', input: 'template' } }],
    groups: [{ id: 'group', name: 'kept', color: '#fff', position: [-20, -20], width: 800, height: 300, collapsed: false }],
    parameters: [{ name: 'threshold', type: 'number', default: 1 }], outputs: {} };
}

const stringFormat = {
  id: 'string_format', display_name: 'String Format', category: 'utility',
  input_types: { required: { template: { type: 'STRING', default: '' }, variables: { type: 'STRING', default: '{}' } } },
} as unknown as NodeMetadata;

function setup() {
  const applied = vi.fn();
  const initialOwner = {};
  const hook = renderHook(({ owner, documentId }) => {
    const [workflow, setWorkflow] = useState(graph);
    const activeWorkflowRef = useRef(workflow); activeWorkflowRef.current = workflow;
    const history = useOwnedWorkflowHistory({ owner, documentId, workflow,
      getViewport: () => ({ x: 0, y: 0, scale: 1 }),
      apply: patch => { applied(patch); setWorkflow(current => ({ ...current, ...patch })); } });
    const insert = createAddNodeFromPalette({ meta: stringFormat, activeWorkflowRef,
      isCurrentHistory: history.isCurrent, commitHistoryPatch: history.commitPatch });
    const edit = () => {
      const nodes = workflow.nodes.map((node, index) => index === 0 ? { ...node, params: { template: 'B' } } : node);
      history.queuePatch({ nodes }); setWorkflow(current => ({ ...current, nodes }));
    };
    return { workflow, insert, edit, history };
  }, { initialProps: { owner: initialOwner, documentId: 'owned' } });
  return { ...hook, applied, initialOwner };
}

afterEach(() => {
  vi.useRealTimers();
  setCanvasPlacementReader(null);
});

describe('command palette node insertion', () => {
  it.each([0, 350])('commits only the node after the latest pending/flushed edit (%i ms)', delay => {
    vi.useFakeTimers();
    const { result, applied } = setup();
    const earlierPaletteEntry = result.current.insert;
    act(() => result.current.edit());
    if (delay) act(() => vi.advanceTimersByTime(delay));
    act(() => earlierPaletteEntry());
    const inserted = structuredClone(result.current.workflow.nodes[3]);
    expect(result.current.workflow.nodes).toHaveLength(4);
    expect(result.current.workflow.nodes[0].params.template).toBe('B');
    expect(inserted).toMatchObject({ type: 'string_format', params: { template: '', variables: '{}' }, ui: { title: 'String Format' } });
    act(() => result.current.history.undo());
    expect(result.current.workflow.nodes).toHaveLength(3);
    expect(result.current.workflow.nodes.map(node => node.params.template)).toEqual(['B', 'C', 'note']);
    act(() => result.current.history.redo());
    expect(result.current.workflow.nodes[3]).toEqual(inserted);
    expect(result.current.workflow.edges).toEqual(graph().edges);
    expect(result.current.workflow.groups).toEqual(graph().groups);
    expect(result.current.workflow.parameters).toEqual(graph().parameters);
    expect(applied).toHaveBeenCalled();
    act(() => result.current.history.undo()); act(() => result.current.history.undo());
    expect(result.current.workflow.nodes[0].params.template).toBe('A');
  });

  it('drops the node where the canvas is looking', () => {
    // The canvas shows the flow from (1000, -900) to (1400, -380): its centre is (1200, -640).
    setCanvasPlacementReader({
      visibleRect: () => ({ x: 1000, y: -900, width: 400, height: 520 }),
      occupiedRects: () => [],
      snapGrid: () => null,
    });
    const { result } = setup();
    act(() => result.current.insert());
    const [x, y] = result.current.workflow.nodes[3].position;
    // Centred across, its top a little above the centre so a tall node starts in view.
    expect(x + NODE_WIDTH / 2).toBe(1200);
    expect(y).toBeLessThan(-640);
    expect(y).toBeGreaterThanOrEqual(-640 - 80);
    expect([x, y].every(Number.isInteger)).toBe(true);
  });

  it.each(['owner', 'document', 'owner ABA'] as const)('rejects a retained entry after %s replacement', changed => {
    const { result, rerender, applied, initialOwner } = setup();
    const earlierPaletteEntry = result.current.insert;
    rerender({ owner: changed.startsWith('owner') ? {} : initialOwner, documentId: changed.startsWith('document') ? 'other' : 'owned' });
    if (changed.endsWith('ABA')) rerender({ owner: initialOwner, documentId: 'owned' });
    act(() => earlierPaletteEntry());
    expect(result.current.workflow.nodes).toHaveLength(3);
    expect(applied).not.toHaveBeenCalled();
  });

  it('accepts a retained entry once its own document is on screen again', () => {
    const { result, rerender, initialOwner } = setup();
    const earlierPaletteEntry = result.current.insert;
    rerender({ owner: initialOwner, documentId: 'other' });
    rerender({ owner: initialOwner, documentId: 'owned' });
    act(() => earlierPaletteEntry());
    expect(result.current.workflow.nodes).toHaveLength(4);
  });

  it('rejects a retained entry after its tab closed and another workflow took the id', () => {
    const { result, rerender, applied, initialOwner } = setup();
    const earlierPaletteEntry = result.current.insert;
    rerender({ owner: initialOwner, documentId: 'other' });
    workflowDocuments.retain(new Set(['other']));
    rerender({ owner: initialOwner, documentId: 'owned' });
    act(() => earlierPaletteEntry());
    expect(result.current.workflow.nodes).toHaveLength(3);
    expect(applied).not.toHaveBeenCalled();
  });
});
