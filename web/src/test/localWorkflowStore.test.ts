import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY, LocalWorkflowWriter, loadLocalWorkflows, readStoredLocalWorkflows,
} from '../features/workflow/localWorkflowStore';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';

function workflow(id: string, name = id): OpenWorkflow {
  return normalizeWorkflow({ id, version: '2.0', app: 'bionodulo', name, description: '', nodes: [], edges: [], outputs: {}, parameters: [] });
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

  it('hands over what a write replaces, with the time it was stored, and what is new, and nothing else', () => {
    const told: Array<{ replaced: Array<Array<string | undefined>>; savedAt?: string }> = [];
    const open = () => new LocalWorkflowWriter(vi.fn(), readStoredLocalWorkflows(), undefined, (replaced, savedAt) => {
      told.push({ replaced: replaced.map(([before, now]) => [now.id, before?.name, now.name]), savedAt });
    });
    vi.setSystemTime(new Date('2026-12-26T09:00:00Z'));
    const first = open();
    // The first time a workflow is stored nothing is replaced. Nor for a tab that was closed and is open again, which is not new.
    first.broughtBackTabs(['b']);
    first.schedule([workflow('a', 'one'), workflow('b', 'one')], 0);
    first.flush();
    expect(told).toEqual([{ replaced: [['a', undefined, 'one']], savedAt: undefined }]);
    told.length = 0;

    vi.setSystemTime(new Date('2026-12-26T10:00:00Z'));
    // Another window, which loaded the record; a tab that did not change is not told of.
    const second = open();
    second.schedule([workflow('a', 'two'), workflow('b', 'one'), workflow('c', 'one')], 0);
    second.flush();
    expect(told).toEqual([{ replaced: [['a', 'one', 'two'], ['c', undefined, 'one']], savedAt: '2026-12-26T09:00:00.000Z' }]);

    // The first window's older copy replaces nothing: the other window's version stays.
    first.schedule([workflow('a', 'mine'), workflow('b', 'mine')], 0);
    first.flush();
    expect(told.slice(1)).toEqual([{ replaced: [['b', 'one', 'mine']], savedAt: '2026-12-26T10:00:00.000Z' }]);

    // Nor does a write the browser refuses.
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full'); });
    second.schedule([workflow('a', 'three')], 0);
    second.flush();
    setItem.mockRestore();
    expect(told).toHaveLength(2);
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
