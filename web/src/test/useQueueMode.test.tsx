import { renderHook, act } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ownRunIdsAtom, setOwnRunStorage } from '../features/runs/runOwnership';
import { queueModeAtom, storedQueueMode, useQueueMode, type UseQueueModeArgs } from '../hooks/workflow/useQueueMode';
import type { RunRecord, WorkflowNode } from '../types';

const store = getDefaultStore();
const node = { id: 'one', type: 'input_file' } as WorkflowNode;
/** run-one is a run this person started for workflow A. */
const completed = { run_id: 'run-one', status: 'completed', workflow_id: 'wf-a' } as RunRecord;
const running = { run_id: 'run-one', status: 'running', workflow_id: 'wf-a' } as RunRecord;

const own = (...runIds: string[]) => store.set(ownRunIdsAtom, new Set([...store.get(ownRunIdsAtom), ...runIds]));

type Props = Partial<UseQueueModeArgs>;

function renderQueueMode(initialProps: Props) {
  const triggerRun = vi.fn();
  const view = renderHook((props: Props) => useQueueMode({
    contentKey: 'opened', submitting: false, activeNodes: [node], latestRun: undefined,
    activeWorkflowId: 'wf-a', triggerRun, ...props,
  }), { initialProps });
  return { ...view, triggerRun };
}

beforeEach(() => { own('run-one'); });
afterEach(() => {
  vi.useRealTimers();
  setOwnRunStorage(null);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(queueModeAtom, 'manual');
  localStorage.clear();
});

describe('cloud editor queue mode', () => {
  it('does not automatically submit a change-mode run when disabled', () => {
    vi.useFakeTimers();
    store.set(queueModeAtom, 'change');
    const { result, rerender, triggerRun } = renderQueueMode({ enabled: false });
    rerender({ enabled: false, contentKey: 'edited' });
    expect(result.current.queueMode).toBe('manual');
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();
    rerender({ enabled: true, contentKey: 'edited' });
    expect(result.current.queueMode).toBe('change');
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('runs once per edit in change mode, not when another workflow is opened', () => {
    vi.useFakeTimers();
    store.set(queueModeAtom, 'change');
    const { rerender, triggerRun } = renderQueueMode({});
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();
    rerender({ contentKey: 'edit-1' });
    rerender({ contentKey: 'edit-2' });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
    // The run going out and coming back is no edit.
    rerender({ contentKey: 'edit-2', submitting: true });
    rerender({ contentKey: 'edit-2', submitting: false });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
    // An edit made while a run is being submitted is run once that is done.
    rerender({ contentKey: 'edit-3', submitting: true });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
    rerender({ contentKey: 'edit-3', submitting: false });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(2);
    // Another tab comes on screen with other content: not an edit.
    rerender({ contentKey: 'other tab', activeWorkflowId: 'wf-b' });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(2);
  });

  it('does not automatically submit an instant-mode run when disabled', () => {
    vi.useFakeTimers();
    store.set(queueModeAtom, 'instant');
    const { result, rerender, triggerRun } = renderQueueMode({ enabled: false, latestRun: running });
    expect(result.current.queueMode).toBe('manual');
    rerender({ enabled: false, latestRun: completed });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();
    // Enabled later, it repeats the next run of its own that completes.
    rerender({ enabled: true, latestRun: { run_id: 'run-two', status: 'running', workflow_id: 'wf-a' } as RunRecord });
    expect(result.current.queueMode).toBe('instant');
    own('run-two');
    rerender({ enabled: true, latestRun: { run_id: 'run-two', status: 'completed', workflow_id: 'wf-a' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });
});

describe('instant queue mode', () => {
  function instant(initialProps: Props) {
    vi.useFakeTimers();
    store.set(queueModeAtom, 'instant');
    return renderQueueMode(initialProps);
  }

  it('re-runs once when the completed run is updated again before the delay ends', () => {
    const { rerender, triggerRun } = instant({ latestRun: running });
    rerender({ latestRun: completed });
    act(() => { vi.advanceTimersByTime(10); });
    // The snapshot reconcile replaces the record with an equal, newer copy.
    rerender({ latestRun: { ...completed, end_time: '2026-11-11T00:00:00Z' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('cancels the pending re-run when the mode changes', () => {
    const { result, rerender, triggerRun } = instant({ latestRun: running });
    rerender({ latestRun: completed });
    act(() => { result.current.setQueueMode('manual'); });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('does not run the open workflow when a run of another workflow completes', () => {
    const { rerender, triggerRun } = instant({ latestRun: running, activeWorkflowId: 'wf-b' });
    rerender({ latestRun: completed, activeWorkflowId: 'wf-b' });
    act(() => { vi.advanceTimersByTime(500); });
    // Back on the run's own tab: that completion is not replayed either.
    rerender({ latestRun: completed, activeWorkflowId: 'wf-a' });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('does not run when the user switches tabs during the delay', () => {
    const { rerender, triggerRun } = instant({ latestRun: running });
    rerender({ latestRun: completed });
    rerender({ latestRun: completed, activeWorkflowId: 'wf-b' });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('does not run when another client\'s run of the open workflow completes', () => {
    const foreign = { run_id: 'run-other-client', status: 'running', workflow_id: 'wf-a' } as RunRecord;
    const { rerender, triggerRun } = instant({ latestRun: foreign });
    rerender({ latestRun: { ...foreign, status: 'completed' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('does not run when a cloud run completes', () => {
    const cloud = { ...running, options: { cloud: true } } as RunRecord;
    const { rerender, triggerRun } = instant({ latestRun: cloud });
    rerender({ latestRun: { ...cloud, status: 'completed' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('does not run for a run that had already completed when the editor opened', () => {
    const { triggerRun } = instant({ latestRun: completed });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('waits for the submission to finish before it reads a run that completed meanwhile', () => {
    const quick = { run_id: 'run-quick', status: 'completed' } as RunRecord;
    const { rerender, triggerRun } = instant({ latestRun: undefined, submitting: true });
    // The run completes before its submission returned and registered it.
    rerender({ latestRun: quick, submitting: true });
    act(() => { vi.advanceTimersByTime(500); });
    own('run-quick');
    rerender({ latestRun: { ...quick, workflow_id: 'wf-a' }, submitting: false });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('repeats a run this person started before the page was reloaded', () => {
    store.set(ownRunIdsAtom, new Set<string>());
    // The ids of going runs are kept per account and team across reloads.
    localStorage.setItem('bionodulo.runs.own.v1.test-team', JSON.stringify(['run-before-reload']));
    setOwnRunStorage('.test-team');
    const before = { run_id: 'run-before-reload', status: 'running', workflow_id: 'wf-a' } as RunRecord;
    const { rerender, triggerRun } = instant({ latestRun: before });
    rerender({ latestRun: { ...before, status: 'completed' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('does not run for its own run when the run names no workflow', () => {
    const unnamed = { run_id: 'run-one', status: 'running' } as RunRecord;
    const { rerender, triggerRun } = instant({ latestRun: unnamed });
    rerender({ latestRun: { ...unnamed, status: 'completed' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });
});

describe('the queue mode this browser keeps', () => {
  it('is read from storage, manual when none or an unknown one is kept', () => {
    expect(storedQueueMode()).toBe('manual');
    localStorage.setItem('bionodulo.queueMode', 'instant');
    expect(storedQueueMode()).toBe('instant');
    localStorage.setItem('bionodulo.queueMode', 'sometimes');
    expect(storedQueueMode()).toBe('manual');
  });

  it('is kept when the person chooses one, and every reader sees it', () => {
    const first = renderQueueMode({});
    const second = renderQueueMode({});
    act(() => { first.result.current.setQueueMode('change'); });
    expect(localStorage.getItem('bionodulo.queueMode')).toBe('change');
    expect(second.result.current.queueMode).toBe('change');
    expect(store.get(queueModeAtom)).toBe('change');
  });
});

