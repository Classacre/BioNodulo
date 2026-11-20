import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const recents = vi.hoisted(() => ({ refreshRecentThumbnail: vi.fn() }));
vi.mock('../state/recentWorkflows', () => recents);
vi.mock('../utils/workflowThumbnail', () => ({ renderRecentThumbnail: (workflow: Workflow) => `thumbnail of ${workflow.name}` }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { SNAPSHOT_DELAY_MS, useWorkflowSnapshot } from '../features/workflow/useWorkflowSnapshot';
import { resolveBrowserStorageScope } from '../utils/browserStorageScope';

function workflow(id: string, name: string, nodeCount = 1): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '',
    nodes: Array.from({ length: nodeCount }, (_, index) => ({ id: `n${index}`, type: 'string', position: [0, 0] as [number, number], params: {} })),
    edges: [], groups: [], outputs: {}, parameters: [] };
}

const scopeA = resolveBrowserStorageScope({ editorMode: true, user: { id: 'a' }, team: { id: 'a' } });
const scopeB = resolveBrowserStorageScope({ editorMode: true, user: { id: 'a' }, team: { id: 'b' } });

describe('useWorkflowSnapshot', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    recents.refreshRecentThumbnail.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  function setup(initial: Workflow, collabActive = true) {
    const publish = vi.fn(async (_workflow: Workflow) => undefined);
    const hook = renderHook(props => useWorkflowSnapshot({ ...props, publishCollabSnapshot: publish }), {
      initialProps: { workflow: initial, collabActive, storageScope: scopeA },
    });
    return { ...hook, publish };
  }

  it('pictures the open workflow once its edits pause, with the latest content', () => {
    const first = workflow('wf', 'first');
    const { rerender, publish } = setup(first);
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS * 2); });
    // Nothing changed since it was opened: nothing to picture.
    expect(publish).not.toHaveBeenCalled();
    expect(recents.refreshRecentThumbnail).not.toHaveBeenCalled();

    const second = workflow('wf', 'second', 2);
    rerender({ workflow: second, collabActive: true, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    const third = workflow('wf', 'third', 3);
    rerender({ workflow: third, collabActive: true, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    expect(publish).not.toHaveBeenCalled();
    act(() => { vi.advanceTimersByTime(1); });
    expect(publish).toHaveBeenCalledExactlyOnceWith(third);
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledExactlyOnceWith('wf', 'thumbnail of third', { name: 'third', nodeCount: 3 }, scopeA);
  });

  it('publishes no collaboration snapshot outside a session, and no thumbnail of an empty workflow', () => {
    const { rerender, publish } = setup(workflow('wf', 'first'), false);
    rerender({ workflow: workflow('wf', 'second', 2), collabActive: false, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS); });
    expect(publish).not.toHaveBeenCalled();
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledOnce();
    rerender({ workflow: workflow('wf', 'emptied', 0), collabActive: false, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledOnce();
  });

  it('does not picture a tab that only came on screen, and drops a picture still waiting when the tab changes', () => {
    const { rerender, publish } = setup(workflow('a', 'A'));
    rerender({ workflow: workflow('a', 'A edited'), collabActive: true, storageScope: scopeA });
    rerender({ workflow: workflow('b', 'B'), collabActive: true, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS * 2); });
    expect(publish).not.toHaveBeenCalled();
  });

  it('drops a picture still waiting when the storage owner changes', () => {
    const edited = workflow('wf', 'edited');
    const { rerender, publish } = setup(workflow('wf', 'first'));
    rerender({ workflow: edited, collabActive: true, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    rerender({ workflow: edited, collabActive: true, storageScope: scopeB });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    expect(publish).not.toHaveBeenCalled();
    expect(recents.refreshRecentThumbnail).not.toHaveBeenCalled();
    // The new owner's own pause pictures it for the new owner.
    act(() => { vi.advanceTimersByTime(1); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledExactlyOnceWith('wf', 'thumbnail of edited', { name: 'edited', nodeCount: 1 }, scopeB);
  });

  it('keeps going when publishing fails', async () => {
    const { rerender, publish } = setup(workflow('wf', 'first'));
    publish.mockRejectedValueOnce(new Error('offline'));
    rerender({ workflow: workflow('wf', 'second'), collabActive: true, storageScope: scopeA });
    await act(async () => { await vi.advanceTimersByTimeAsync(SNAPSHOT_DELAY_MS); });
    rerender({ workflow: workflow('wf', 'third'), collabActive: true, storageScope: scopeA });
    await act(async () => { await vi.advanceTimersByTimeAsync(SNAPSHOT_DELAY_MS); });
    expect(publish).toHaveBeenCalledTimes(2);
  });
});
