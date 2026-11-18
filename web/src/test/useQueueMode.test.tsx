import { renderHook, act } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useQueueMode, type UseQueueModeArgs } from '../hooks/workflow/useQueueMode';
import type { RunRecord, WorkflowNode } from '../types';

const node = { id: 'one', type: 'input_file' } as WorkflowNode;
const completed = { run_id: 'run-one', status: 'completed' } as RunRecord;
const running = { run_id: 'run-one', status: 'running' } as RunRecord;

/** run-one was submitted by this editor for workflow A. */
const ownRuns = new Map([['run-one', 'wf-a']]);
const submittedWorkflowOf = (runId: string) => ownRuns.get(runId);

type Props = Partial<UseQueueModeArgs>;

function renderQueueMode(initialProps: Props) {
  const triggerRun = vi.fn();
  const view = renderHook((props: Props) => useQueueMode({
    dirty: false, submitting: false, activeNodes: [node], latestRun: undefined,
    activeWorkflowId: 'wf-a', submittedWorkflowOf, triggerRun, ...props,
  }), { initialProps });
  return { ...view, triggerRun };
}

afterEach(() => { vi.useRealTimers(); localStorage.clear(); });

describe('cloud editor queue mode', () => {
  it('does not automatically submit a change-mode run when disabled', () => {
    vi.useFakeTimers();
    localStorage.setItem('bionodulo.queueMode', 'change');
    const { result, rerender, triggerRun } = renderQueueMode({ enabled: false, dirty: true });
    expect(result.current.queueMode).toBe('manual');
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();
    rerender({ enabled: true, dirty: true });
    expect(result.current.queueMode).toBe('change');
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('does not automatically submit an instant-mode run when disabled', () => {
    vi.useFakeTimers();
    localStorage.setItem('bionodulo.queueMode', 'instant');
    const { result, rerender, triggerRun } = renderQueueMode({ enabled: false, latestRun: running });
    expect(result.current.queueMode).toBe('manual');
    rerender({ enabled: false, latestRun: completed });
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();
    // Enabled later, it repeats the next run of its own that completes.
    rerender({ enabled: true, latestRun: { run_id: 'run-two', status: 'running' } as RunRecord });
    expect(result.current.queueMode).toBe('instant');
    ownRuns.set('run-two', 'wf-a');
    rerender({ enabled: true, latestRun: { run_id: 'run-two', status: 'completed' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
    ownRuns.delete('run-two');
  });
});

describe('instant queue mode', () => {
  function instant(initialProps: Props) {
    vi.useFakeTimers();
    localStorage.setItem('bionodulo.queueMode', 'instant');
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

  it('does not run when another client\'s run completes', () => {
    const foreign = { run_id: 'run-other-client', status: 'running' } as RunRecord;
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
    ownRuns.set('run-quick', 'wf-a');
    rerender({ latestRun: quick, submitting: false });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
    ownRuns.delete('run-quick');
  });
});
