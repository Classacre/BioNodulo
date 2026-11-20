import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY, LocalWorkflowWriter, loadLocalWorkflows, readStoredLocalWorkflows,
} from '../features/workflow/localWorkflowStore';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';

function workflow(id: string, name = id): OpenWorkflow {
  return normalizeWorkflow({ id, version: '2.0', app: 'bionodulo', name, description: '', nodes: [], edges: [], groups: [], outputs: {}, parameters: [] });
}

function storedNames(): string[] {
  const record = JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY) || '{}') as { workflows?: Array<{ name: string }> };
  return (record.workflows ?? []).map(wf => wf.name);
}

describe('workflows stored in this browser', () => {
  it('opens the stored tabs, or one blank workflow when there are none or the record is unreadable', () => {
    expect(readStoredLocalWorkflows()).toEqual({ workflows: [], activeIndex: 0 });
    expect(loadLocalWorkflows().workflows).toHaveLength(1);
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, '{broken');
    expect(readStoredLocalWorkflows().workflows).toEqual([]);
    expect(loadLocalWorkflows().workflows).toHaveLength(1);

    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [workflow('a'), workflow('b')], activeIndex: 7 }));
    const loaded = loadLocalWorkflows();
    expect(loaded.workflows.map(wf => wf.id)).toEqual(['a', 'b']);
    expect(loaded.activeIndex).toBe(1);
  });
});

describe('LocalWorkflowWriter', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('writes once edits pause, serialising a burst of edits a single time', () => {
    const written = vi.fn();
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    try {
      const writer = new LocalWorkflowWriter(written);
      writer.schedule([workflow('a', 'one')], 0);
      vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS - 1);
      writer.schedule([workflow('a', 'two')], 0);
      vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS - 1);
      expect(setItem).not.toHaveBeenCalled();
      expect(writer.hasPending).toBe(true);
      vi.advanceTimersByTime(1);
      expect(setItem).toHaveBeenCalledTimes(1);
      expect(storedNames()).toEqual(['two']);
      expect(written).toHaveBeenCalledExactlyOnceWith(true);
      expect(writer.hasPending).toBe(false);
    } finally { setItem.mockRestore(); }
  });

  it('does not write tabs that are the ones it loaded or last wrote', () => {
    const tabs = [workflow('a')];
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    try {
      const writer = new LocalWorkflowWriter(vi.fn(), { workflows: tabs, activeIndex: 0 });
      writer.schedule(tabs, 0);
      vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
      expect(setItem).not.toHaveBeenCalled();
      // Only the selection changed: that is stored too.
      writer.schedule(tabs, 1);
      vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
      expect(setItem).toHaveBeenCalledTimes(1);
      writer.schedule(tabs, 1);
      vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
      expect(setItem).toHaveBeenCalledTimes(1);
    } finally { setItem.mockRestore(); }
  });

  it('writes at once when the page is hidden or goes away, while it listens', () => {
    const writer = new LocalWorkflowWriter(vi.fn());
    const stop = writer.listen();
    writer.schedule([workflow('a', 'before pagehide')], 0);
    window.dispatchEvent(new Event('pagehide'));
    expect(storedNames()).toEqual(['before pagehide']);

    const visibility = vi.spyOn(document, 'visibilityState', 'get');
    try {
      writer.schedule([workflow('a', 'still visible')], 0);
      visibility.mockReturnValue('visible');
      document.dispatchEvent(new Event('visibilitychange'));
      expect(storedNames()).toEqual(['before pagehide']);
      visibility.mockReturnValue('hidden');
      document.dispatchEvent(new Event('visibilitychange'));
      expect(storedNames()).toEqual(['still visible']);

      stop();
      writer.schedule([workflow('a', 'not listening')], 0);
      window.dispatchEvent(new Event('pagehide'));
      document.dispatchEvent(new Event('visibilitychange'));
      expect(storedNames()).toEqual(['still visible']);
      writer.flush();
      expect(storedNames()).toEqual(['not listening']);
    } finally { visibility.mockRestore(); }
  });

  it('reports a refused write and tries again with the next change', () => {
    const written = vi.fn();
    const writer = new LocalWorkflowWriter(written);
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Quota', 'QuotaExceededError'); });
    try {
      writer.schedule([workflow('a', 'refused')], 0);
      vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
      expect(written).toHaveBeenCalledExactlyOnceWith(false);
    } finally { setItem.mockRestore(); }
    writer.schedule([workflow('a', 'accepted')], 0);
    vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
    expect(written).toHaveBeenLastCalledWith(true);
    expect(storedNames()).toEqual(['accepted']);
  });

  it('drops what is waiting when it is cancelled', () => {
    const written = vi.fn();
    const writer = new LocalWorkflowWriter(written);
    writer.schedule([workflow('a')], 0);
    writer.cancel();
    vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
    writer.flush();
    expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toBeNull();
    expect(written).not.toHaveBeenCalled();
  });
});
