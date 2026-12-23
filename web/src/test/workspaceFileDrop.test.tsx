import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { apiGetText } from '../api/client';
import type { ObjectInfo, Workflow } from '../types';
import { createWorkspaceFileDrop } from '../features/canvasInput/workspaceFileDrop';
import { toast } from '../state/notifications';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';

vi.mock('../api/client', async importOriginal => ({ ...(await importOriginal<typeof import('../api/client')>()), apiGetText: vi.fn() }));

// What a dropped file becomes loads with the first one.
beforeAll(async () => { await import('../features/canvasInput/workspaceFileNodes'); });

function graph(): Workflow {
  return { id: 'owned', name: 'Synthetic drop audit', app: 'bionodulo', version: '2.0',
    nodes: ['A', 'C', 'note'].map((text, index) => ({ id: `n${index}`, type: 'string_format',
      position: [index * 400, 0], params: { template: text }, ui: { title: text } })),
    edges: [{ id: 'e1', from: { node: 'n0', output: 'text' }, to: { node: 'n1', input: 'template' } }],
    parameters: [{ name: 'threshold', type: 'number', default: 1 }], outputs: {} };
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
      canvasRef: { current: { screenToFlow: () => ({ x: 10, y: 20 }) } },
      activeWorkflowRef: { current: workflow },
      commitHistoryPatch: history.commitPatch,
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

describe('a workflow file of the Files panel', () => {
  function dropped(path: string) {
    const handleImport = vi.fn();
    const preventDefault = vi.fn();
    const drop = createWorkspaceFileDrop({ objectInfo, canvasRef: { current: null }, activeWorkflowRef: { current: graph() }, commitHistoryPatch: vi.fn(() => true), handleImport });
    const done = drop({ preventDefault, clientX: 0, clientY: 0, dataTransfer: { getData: type => (type === 'application/bionodulo-workflow-path' ? path : '') } });
    return { handleImport, preventDefault, done };
  }

  it('is taken at once and imported when it has been read', async () => {
    vi.mocked(apiGetText).mockResolvedValue(JSON.stringify(graph()));
    const { handleImport, preventDefault, done } = dropped('flows/my pipeline.json');
    expect(preventDefault).toHaveBeenCalledOnce();
    await done;
    expect(apiGetText).toHaveBeenCalledWith('/api/workspace/file?path=flows%2Fmy%20pipeline.json');
    expect(handleImport).toHaveBeenCalledExactlyOnceWith(graph());
  });

  it('imports nothing from a file that holds no workflow or cannot be read', async () => {
    vi.mocked(apiGetText).mockResolvedValue('{"a":1}');
    const other = dropped('a.json');
    await other.done;
    vi.mocked(apiGetText).mockRejectedValue(new Error('gone'));
    const gone = dropped('b.json');
    await gone.done;
    expect(other.handleImport).not.toHaveBeenCalled();
    expect(gone.handleImport).not.toHaveBeenCalled();
  });
});
