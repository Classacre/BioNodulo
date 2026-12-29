import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow, WorkflowNode } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { workflowDocuments } from '../features/workflow/documents';
import { LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';

function node(id: string): WorkflowNode {
  return { id, type: 'string', position: [0, 0], params: {} };
}

function workflow(id: string, nodes: WorkflowNode[] = []): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name: id, description: '', nodes, edges: [], outputs: {}, parameters: [] };
}

function seed(ids: string[], activeIndex = 0) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex, workflows: ids.map(id => workflow(id, [node(`${id}-1`)])) }));
}

function storedNodeIds(): string[][] {
  const record = JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY) || '{}') as { workflows?: Workflow[] };
  return (record.workflows ?? []).map(wf => wf.nodes.map(item => item.id));
}

/** The local editor: its tabs, and the history the shell edits the open one through. */
function editor() {
  return renderHook(() => {
    const tabs = useWorkflow();
    const history = useOwnedWorkflowHistory({
      owner: 'local', documentId: tabs.activeWorkflow.id, workflow: tabs.activeWorkflow, getViewport: () => undefined,
      apply: value => tabs.updateWorkflow(tabs.activeIndex, {
        nodes: value.nodes, edges: value.edges, parameters: value.parameters,
      }),
    });
    // An edit made on the canvas: queued for history, then written to the tab.
    const edit = (nodes: WorkflowNode[]) => {
      if (history.queuePatch({ nodes })) tabs.updateWorkflow(tabs.activeIndex, { nodes });
    };
    return { ...tabs, history, edit };
  });
}

const dirty = (result: { current: { dirtyIds: ReadonlySet<string> } }) => [...result.current.dirtyIds].sort();

describe('unsaved changes of a local tab', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    dismissAllNotifications();
  });
  afterEach(() => vi.useRealTimers());

  it('belong to the tab that was edited and stay with it when another tab is opened', () => {
    seed(['a', 'b']);
    const { result } = editor();
    expect(dirty(result)).toEqual([]);
    act(() => result.current.edit([...result.current.activeWorkflow.nodes, node('a-2')]));
    expect(dirty(result)).toEqual(['a']);
    act(() => result.current.setActiveIndex(1));
    expect(result.current.activeWorkflow.id).toBe('b');
    expect(dirty(result)).toEqual(['a']);
    act(() => result.current.edit([]));
    expect(dirty(result)).toEqual(['a', 'b']);
  });

  it('are none in a tab an older build stored with its frames as groups: opened, they are frames, and there is nothing to undo', () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [
      { ...workflow('framed', [{ ...node('inside'), position: [20, 60] }]),
        groups: [{ id: 'g', name: 'Older', position: [0, 0], width: 400, height: 300, color: '#fff', collapsed: false }] },
      { ...workflow('listless', [node('x')]), groups: [] },
    ] }));
    const { result } = editor();
    expect(result.current.activeWorkflow.nodes.map(item => [item.id, item.parentId])).toEqual([['g', undefined], ['inside', 'g']]);
    expect(result.current.workflows.every(wf => !('groups' in wf))).toBe(true);
    expect(dirty(result)).toEqual([]);
    expect(result.current.history.canUndo()).toBe(false);
  });

  it('are gone when the workflow is back in its saved state', () => {
    seed(['a']);
    const { result } = editor();
    const saved = result.current.activeWorkflow.nodes;
    act(() => result.current.edit([...saved, node('a-2')]));
    act(() => result.current.history.pushHistory());
    expect(dirty(result)).toEqual(['a']);
    act(() => result.current.history.undo());
    expect(dirty(result)).toEqual([]);
    act(() => result.current.history.redo());
    expect(dirty(result)).toEqual(['a']);
  });

  it('are marked by a node committed from outside the canvas, and by an undo of a saved state', () => {
    seed(['a']);
    const { result } = editor();
    const saved = result.current.activeWorkflow.nodes;
    // A node from the library or a snippet is committed straight to history.
    act(() => { result.current.history.commitPatch({ nodes: [...saved, node('inserted')] }); });
    expect(result.current.activeWorkflow.nodes.map(item => item.id)).toEqual(['a-1', 'inserted']);
    expect(dirty(result)).toEqual(['a']);
    // Exported with the node: that is the saved state now, and undoing it is a change.
    act(() => result.current.markSaved(result.current.activeWorkflow));
    expect(dirty(result)).toEqual([]);
    act(() => result.current.history.undo());
    expect(dirty(result)).toEqual(['a']);
    act(() => result.current.history.redo());
    expect(dirty(result)).toEqual([]);
  });

  it('last for a workflow just imported or added only until this browser has stored it', () => {
    seed(['a']);
    const { result } = editor();
    expect(dirty(result)).toEqual([]);
    act(() => { result.current.addWorkflow(workflow('imported', [node('i-1')])); });
    act(() => result.current.addTab());
    expect(result.current.workflows).toHaveLength(3);
    const added = result.current.workflows.slice(1).map(wf => wf.id);
    expect(dirty(result)).toEqual([...added].sort());
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
    expect(dirty(result)).toEqual([]);
    act(() => result.current.edit([node('new')]));
    expect(dirty(result)).toEqual([result.current.activeWorkflow.id]);
  });

  it('last for a tab that took another id until it is stored under that id', () => {
    seed(['a']);
    const { result } = editor();
    act(() => result.current.updateWorkflow(0, { id: 'joined-room' }));
    expect(result.current.activeWorkflow.id).toBe('joined-room');
    expect(dirty(result)).toEqual(['joined-room']);
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
    expect(dirty(result)).toEqual([]);
    act(() => result.current.edit([]));
    expect(dirty(result)).toEqual(['joined-room']);
  });

  it('are gone as soon as the edit is stored in this browser', () => {
    seed(['a', 'b']);
    const { result } = editor();
    act(() => result.current.edit([...result.current.activeWorkflow.nodes, node('a-2')]));
    expect(dirty(result)).toEqual(['a']);
    expect(result.current.tabSaves.get('a')?.state).toBe('pending');
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
    expect(storedNodeIds()).toEqual([['a-1', 'a-2'], ['b-1']]);
    expect(dirty(result)).toEqual([]);
    expect(result.current.tabSaves.get('a')).toEqual({ state: 'saved', where: 'local', savedAt: expect.any(Number) });
    expect(result.current.saveStateOf('a')).toBe('saved');
  });

  it('are forgotten with the tab', () => {
    seed(['a', 'b']);
    const { result } = editor();
    act(() => result.current.edit([]));
    expect(dirty(result)).toEqual(['a']);
    act(() => result.current.closeTabs(['a']));
    expect(dirty(result)).toEqual([]);
    expect(workflowDocuments.savedKey('a')).toBeUndefined();
  });
});

describe('local workflows are stored once edits pause', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    dismissAllNotifications();
  });
  afterEach(() => vi.useRealTimers());

  it('leaves the stored record alone until something changes, then writes after the pause', () => {
    seed(['a']);
    const before = localStorage.getItem(LOCAL_WORKFLOWS_KEY);
    const { result } = editor();
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS * 2); });
    expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(before);

    act(() => result.current.edit([node('one')]));
    act(() => result.current.edit([node('one'), node('two')]));
    expect(workflowDocuments.saveStatus('a')).toBe('saving');
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS - 1); });
    expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBe(before);
    act(() => { vi.advanceTimersByTime(1); });
    expect(storedNodeIds()).toEqual([['one', 'two']]);
    expect(workflowDocuments.saveStatus('a')).toBe('saved');
  });

  it('writes at once when the page goes away, on a flush and when the editor closes', () => {
    seed(['a']);
    const { result, unmount } = editor();
    act(() => result.current.edit([node('pagehide')]));
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    expect(storedNodeIds()).toEqual([['pagehide']]);

    act(() => result.current.edit([node('flush')]));
    act(() => workflowDocuments.flush());
    expect(storedNodeIds()).toEqual([['flush']]);

    act(() => result.current.edit([node('unmount')]));
    unmount();
    expect(storedNodeIds()).toEqual([['unmount']]);
  });

  it('warns once when the browser refuses to store them', () => {
    seed(['a']);
    const { result } = editor();
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Quota', 'QuotaExceededError'); });
    try {
      act(() => result.current.edit([node('one')]));
      act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
      act(() => result.current.edit([node('two')]));
      act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
      act(() => result.current.edit([node('three')]));
      act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
    } finally { setItem.mockRestore(); }
    const warnings = getNotificationsSnapshot().filter(notification => notification.tone === 'warning');
    expect(warnings).toHaveLength(1);
    expect(warnings[0].title).toBe('Your workflows could not be saved in this browser');
    expect(workflowDocuments.saveStatus('a')).toBe('error');
    // The tab says so, and keeps saying so while the next edit waits for its write.
    expect(result.current.tabSaves.get('a')?.state).toBe('error');
    act(() => result.current.edit([node('waiting')]));
    expect(result.current.saveStateOf('a')).toBe('error');
    // The work is still open, and the next write that goes through stores it.
    act(() => result.current.edit([node('four')]));
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
    expect(storedNodeIds()).toEqual([['four']]);
    expect(workflowDocuments.saveStatus('a')).toBe('saved');
  });
});
