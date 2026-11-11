import { renderHook, act } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useQueueMode } from '../hooks/workflow/useQueueMode';
import type { RunRecord, WorkflowNode } from '../types';

const node = { id: 'one', type: 'input_file' } as WorkflowNode;
const completed = { run_id: 'run-one', status: 'completed' } as RunRecord;

afterEach(() => { vi.useRealTimers(); localStorage.clear(); });

describe('cloud editor queue mode', () => {
  it.each(['change', 'instant'] as const)('does not automatically submit a %s-mode run when disabled', mode => {
    vi.useFakeTimers();
    localStorage.setItem('bionodulo.queueMode', mode);
    const triggerRun = vi.fn();
    const { result, rerender } = renderHook(({ enabled }) => useQueueMode({
      enabled, dirty: true, isRunning: false, activeNodes: [node], latestRun: completed, triggerRun,
    }), { initialProps: { enabled: false } });
    expect(result.current.queueMode).toBe('manual');
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).not.toHaveBeenCalled();
    rerender({ enabled: true });
    expect(result.current.queueMode).toBe(mode);
    act(() => { vi.advanceTimersByTime(2000); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });
});

describe('instant queue mode', () => {
  it('re-runs once when the completed run is updated again before the delay ends', () => {
    vi.useFakeTimers();
    localStorage.setItem('bionodulo.queueMode', 'instant');
    const triggerRun = vi.fn();
    const running = { run_id: 'run-one', status: 'running' } as RunRecord;
    const { rerender } = renderHook(({ latestRun }) => useQueueMode({
      dirty: false, isRunning: false, activeNodes: [node], latestRun, triggerRun,
    }), { initialProps: { latestRun: running } });
    rerender({ latestRun: completed });
    act(() => { vi.advanceTimersByTime(10); });
    // The snapshot reconcile replaces the record with an equal, newer copy.
    rerender({ latestRun: { ...completed, end_time: '2026-11-11T00:00:00Z' } as RunRecord });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('cancels the pending re-run when the mode changes', () => {
    vi.useFakeTimers();
    localStorage.setItem('bionodulo.queueMode', 'instant');
    const triggerRun = vi.fn();
    const { result } = renderHook(() => useQueueMode({
      dirty: false, isRunning: false, activeNodes: [node], latestRun: completed, triggerRun,
    }));
    act(() => { result.current.setQueueMode('manual'); });
    act(() => { vi.advanceTimersByTime(500); });
    expect(triggerRun).not.toHaveBeenCalled();
  });
});
