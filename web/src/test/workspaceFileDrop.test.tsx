import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, Workflow } from '../types';
import { createWorkspaceFileDrop } from '../features/canvasInput/workspaceFileDrop';
import type { AppFileActionCopy } from '../utils/appFileActionCopy';
import { toast } from '../state/notifications';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';

function graph(): Workflow {
  return { id: 'owned', name: 'Synthetic drop audit', app: 'bionodulo', version: '2.0',
    nodes: ['A', 'C', 'note'].map((text, index) => ({ id: `n${index}`, type: 'string_format',
      position: [index * 400, 0], params: { template: text }, ui: { title: text } })),
    edges: [{ id: 'e1', from: { node: 'n0', output: 'text' }, to: { node: 'n1', input: 'template' } }],
    groups: [], parameters: [{ name: 'threshold', type: 'number', default: 1 }], outputs: {} };
}

const objectInfo = {
  input_file: { id: 'input_file', display_name: 'Input file', category: 'io',
    input_types: { required: { passthrough: { type: 'STRING', default: 'kept' } } } },
} as unknown as ObjectInfo;

function setup() {
  const success = vi.spyOn(toast, 'success');
  const bridge = vi.fn();
  const event = { preventDefault: vi.fn(), clientX: 120, clientY: 140,
    dataTransfer: { getData: (type: string) => type === 'application/bionodulo-workspace-file' ? 'uploads/verified fixture.txt' : '' } };
  const hook = renderHook(({ owner }) => {
    const [workflow, setWorkflow] = useState(graph);
    const history = useOwnedWorkflowHistory({ owner, documentId: workflow.id!, workflow,
      getViewport: () => ({ x: 0, y: 0, scale: 1 }),
      apply: patch => { bridge(patch); setWorkflow(current => ({ ...current, ...patch })); } });
    const drop = createWorkspaceFileDrop({ objectInfo,
      canvasRef: { current: { screenToFlowPosition: () => ({ x: 10, y: 20 }) } },
      activeWorkflowRef: { current: workflow },
      commitHistoryPatch: history.commitPatch,
      appFileActionCopy: { fileTypeFallback: 'file', error: {}, toast: { fileDropped: 'File added' } } as AppFileActionCopy,
      handleImport: vi.fn() });
    const edit = () => {
      const nodes = workflow.nodes.map((node, index) => index === 0 ? { ...node, params: { template: 'B' } } : node);
      history.queuePatch({ nodes }); setWorkflow(current => ({ ...current, nodes }));
    };
    return { workflow, drop, edit, history };
  }, { initialProps: { owner: {} } });
  return { ...hook, success, bridge, event };
}

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe('Workspace file-drop history transaction', () => {
  it.each([0, 350])('undoes only the drop after a pending/flushed edit (%i ms)', async delay => {
    vi.useFakeTimers();
    const { result, event, bridge } = setup();
    act(() => result.current.edit());
    if (delay) act(() => vi.advanceTimersByTime(delay));
    await act(async () => { await result.current.drop(event); });
    expect(result.current.workflow.nodes).toHaveLength(4);
    expect(result.current.workflow.nodes[3]).toMatchObject({ type: 'input_file', position: [10, 20],
      params: { file: 'uploads/verified fixture.txt', passthrough: 'kept' } });
    act(() => result.current.history.undo());
    expect(result.current.workflow.nodes).toHaveLength(3);
    expect(result.current.workflow.nodes.map(node => node.params.template)).toEqual(['B', 'C', 'note']);
    act(() => result.current.history.redo());
    expect(result.current.workflow.nodes).toHaveLength(4);
    expect(result.current.workflow.edges).toEqual(graph().edges);
    expect(result.current.workflow.parameters).toEqual(graph().parameters);
    expect(bridge).toHaveBeenCalled();
    act(() => result.current.history.undo());
    act(() => result.current.history.undo());
    expect(result.current.workflow.nodes.map(node => node.params.template)).toEqual(['A', 'C', 'note']);
  });

  it('rejects an old drop callback after owner replacement without a success notification', async () => {
    const { result, rerender, event, success } = setup();
    const oldDrop = result.current.drop;
    rerender({ owner: {} });
    await act(async () => { await oldDrop(event); });
    expect(result.current.workflow.nodes).toHaveLength(3);
    expect(success).not.toHaveBeenCalled();
  });
});
