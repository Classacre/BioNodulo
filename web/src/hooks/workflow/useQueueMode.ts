// Queue-mode persistence + auto-run timers.
//
// Three modes:
//   - 'manual'  — user clicks Run. No auto-run.
//   - 'change'  — re-runs 1.5s after the workflow becomes dirty (debounced).
//   - 'instant' — re-runs 250ms after the most recent run completes successfully.
//
// Extracted from App.tsx so the auto-queue side effects live next to the state
// that drives them.

import { useState, useEffect, useRef, useCallback } from 'react';
import type { WorkflowNode, RunRecord } from '../../types';

export type QueueMode = 'manual' | 'change' | 'instant';

const QUEUE_MODE_KEY = 'bionodulo.queueMode';

export interface UseQueueModeArgs {
  enabled?: boolean;
  dirty: boolean;
  isRunning: boolean;
  activeNodes: WorkflowNode[];
  /** The newest run; only its id and status are read. */
  latestRun: Pick<RunRecord, 'run_id' | 'status'> | undefined;
  triggerRun: () => Promise<void> | void;
}

export interface UseQueueModeResult {
  queueMode: QueueMode;
  setQueueMode: (mode: QueueMode) => void;
}

export function useQueueMode({
  enabled = true,
  dirty,
  isRunning,
  activeNodes,
  latestRun,
  triggerRun,
}: UseQueueModeArgs): UseQueueModeResult {
  const [queueMode, setQueueModeState] = useState<QueueMode>(() => {
    try {
      const stored = localStorage.getItem(QUEUE_MODE_KEY);
      if (stored === 'change' || stored === 'instant' || stored === 'manual') return stored;
    } catch {
      /* ignore */
    }
    return 'manual';
  });

  const setQueueMode = useCallback((mode: QueueMode) => {
    setQueueModeState(mode);
    try {
      localStorage.setItem(QUEUE_MODE_KEY, mode);
    } catch {
      /* quota */
    }
  }, []);

  // Keep a ref to the latest triggerRun so the effects don't re-bind on every
  // render of the parent (handleRun's identity changes whenever the workflow
  // is edited).
  const triggerRunRef = useRef(triggerRun);
  useEffect(() => {
    triggerRunRef.current = triggerRun;
  }, [triggerRun]);

  // 'change' mode: debounce a run when the workflow becomes dirty. Skip if
  // the workflow has no executable nodes — notes/reroutes alone shouldn't
  // trigger a backend run.
  useEffect(() => {
    if (!enabled || queueMode !== 'change') return;
    if (!dirty || isRunning) return;
    const realNodes = (activeNodes || []).filter(
      n => n.type !== 'note' && n.type !== 'reroute',
    );
    if (realNodes.length === 0) return;
    const timer = setTimeout(() => {
      void triggerRunRef.current();
    }, 1500);
    return () => clearTimeout(timer);
  }, [enabled, queueMode, dirty, isRunning, activeNodes]);

  // 'instant' mode: re-fire as soon as the most recent run finishes
  // successfully. Tracking the last run id ensures we don't double-fire.
  const lastInstantRunRef = useRef<string | null>(null);
  const instantTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isRunningRef = useRef(isRunning);
  isRunningRef.current = isRunning;
  useEffect(() => {
    if (!enabled || queueMode !== 'instant') return;
    if (isRunning) return;
    if (!latestRun) return;
    if (latestRun.status !== 'completed') return;
    if (lastInstantRunRef.current === latestRun.run_id) return;
    lastInstantRunRef.current = latestRun.run_id;
    if (instantTimerRef.current) return;
    // Tiny delay so the UI can settle and the user can still cancel
    // the auto-queue by switching mode before the next run fires. The timer is
    // not tied to this effect: a completed run is usually followed within a few
    // milliseconds by a snapshot update of the same run, and cancelling here
    // would drop the re-run because the run id is already recorded.
    instantTimerRef.current = setTimeout(() => {
      instantTimerRef.current = null;
      if (isRunningRef.current) return;
      void triggerRunRef.current();
    }, 250);
  }, [enabled, queueMode, isRunning, latestRun]);

  useEffect(() => () => {
    if (instantTimerRef.current) clearTimeout(instantTimerRef.current);
    instantTimerRef.current = null;
  }, [enabled, queueMode]);

  return { queueMode: enabled ? queueMode : 'manual', setQueueMode };
}
