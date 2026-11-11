import { act, renderHook } from '@testing-library/react';
import { useRef, useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { NodeMetadata, Workflow } from '../types';
import { createAddNodeFromPalette } from '../features/canvasInput/addNodeFromPalette';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { setViewportCenterReader } from '../state/canvasViewport';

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
  setViewportCenterReader(null);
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
    setViewportCenterReader(() => [1200, -640]);
    const { result } = setup();
    act(() => result.current.insert());
    const [x, y] = result.current.workflow.nodes[3].position;
    // The visible centre, within the jitter that keeps repeated additions apart.
    expect(Math.abs(x - 1200)).toBeLessThanOrEqual(20);
    expect(Math.abs(y + 640)).toBeLessThanOrEqual(20);
    expect([x, y].every(Number.isInteger)).toBe(true);
  });

  it.each(['owner', 'document', 'owner ABA', 'document ABA'] as const)('rejects a retained entry after %s replacement', changed => {
    const { result, rerender, applied, initialOwner } = setup();
    const earlierPaletteEntry = result.current.insert;
    rerender({ owner: changed.startsWith('owner') ? {} : initialOwner, documentId: changed.startsWith('document') ? 'other' : 'owned' });
    if (changed.endsWith('ABA')) rerender({ owner: initialOwner, documentId: 'owned' });
    act(() => earlierPaletteEntry());
    expect(result.current.workflow.nodes).toHaveLength(3);
    expect(applied).not.toHaveBeenCalled();
  });
});
