import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, Workflow } from '../types';

const recents = vi.hoisted(() => ({ refreshRecentThumbnail: vi.fn() }));
vi.mock('../state/recentWorkflows', () => recents);
vi.mock('../utils/workflowThumbnail', () => ({
  renderRecentThumbnail: (workflow: Workflow, objectInfo?: ObjectInfo) => `thumbnail of ${workflow.name}${objectInfo ? ' in colour' : ''}`,
}));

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

  function setup(initial: Workflow) {
    return renderHook(props => useWorkflowSnapshot(props), { initialProps: { workflow: initial, storageScope: scopeA } });
  }

  it('pictures the open workflow once its edits pause, with the latest content', () => {
    const { rerender } = setup(workflow('wf', 'first'));
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS * 2); });
    // Nothing changed since it was opened: nothing to picture.
    expect(recents.refreshRecentThumbnail).not.toHaveBeenCalled();

    rerender({ workflow: workflow('wf', 'second', 2), storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    rerender({ workflow: workflow('wf', 'third', 3), storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    expect(recents.refreshRecentThumbnail).not.toHaveBeenCalled();
    act(() => { vi.advanceTimersByTime(1); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledExactlyOnceWith('wf', 'thumbnail of third', { name: 'third', nodeCount: 3 }, scopeA);
  });

  it('makes no thumbnail of an empty workflow', () => {
    const { rerender } = setup(workflow('wf', 'first'));
    rerender({ workflow: workflow('wf', 'second', 2), storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledOnce();
    rerender({ workflow: workflow('wf', 'emptied', 0), storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledOnce();
  });

  it('does not picture a tab that only came on screen, and drops a picture still waiting when the tab changes', () => {
    const { rerender } = setup(workflow('a', 'A'));
    rerender({ workflow: workflow('a', 'A edited'), storageScope: scopeA });
    rerender({ workflow: workflow('b', 'B'), storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS * 2); });
    expect(recents.refreshRecentThumbnail).not.toHaveBeenCalled();
  });

  it('colours the picture by the categories of the catalogue', () => {
    const catalogue = { string: { id: 'string', display_name: 'String', category: 'text' } } as unknown as ObjectInfo;
    const { rerender } = renderHook(props => useWorkflowSnapshot(props), {
      initialProps: { workflow: workflow('wf', 'first'), storageScope: scopeA, objectInfo: catalogue },
    });
    rerender({ workflow: workflow('wf', 'second'), storageScope: scopeA, objectInfo: catalogue });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledExactlyOnceWith('wf', 'thumbnail of second in colour', { name: 'second', nodeCount: 1 }, scopeA);
  });

  it('drops a picture still waiting when the storage owner changes', () => {
    const edited = workflow('wf', 'edited');
    const { rerender } = setup(workflow('wf', 'first'));
    rerender({ workflow: edited, storageScope: scopeA });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    rerender({ workflow: edited, storageScope: scopeB });
    act(() => { vi.advanceTimersByTime(SNAPSHOT_DELAY_MS - 1); });
    expect(recents.refreshRecentThumbnail).not.toHaveBeenCalled();
    // The new owner's own pause pictures it for the new owner.
    act(() => { vi.advanceTimersByTime(1); });
    expect(recents.refreshRecentThumbnail).toHaveBeenCalledExactlyOnceWith('wf', 'thumbnail of edited', { name: 'edited', nodeCount: 1 }, scopeB);
  });
});
