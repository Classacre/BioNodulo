// Queue-mode persistence + auto-run timers.
//
// Three modes:
//   - 'manual'  — user clicks Run. No auto-run.
//   - 'change'  — re-runs 1.5s after the workflow becomes dirty (debounced).
//   - 'instant' — re-runs 250ms after a run this editor submitted for the open
//                 workflow completes successfully.
//
// Extracted from App.tsx so the auto-queue side effects live next to the state
// that drives them.

import { useState, useEffect, useRef, useCallback } from 'react';
import type { QueueMode, WorkflowNode, RunRecord } from '../../types';

const QUEUE_MODE_KEY = 'bionodulo.queueMode';

export interface UseQueueModeArgs {
  enabled?: boolean;
  dirty: boolean;
  /** A run submission request from this editor is in flight. */
  submitting: boolean;
  activeNodes: WorkflowNode[];
  /** The newest run, which may be any client's. */
  latestRun: Pick<RunRecord, 'run_id' | 'status' | 'options'> | undefined;
  /** The workflow of the open tab, which `triggerRun` runs. */
  activeWorkflowId: string | undefined;
  /**
   * The workflow this editor submitted the run for, or undefined when the run
   * is not one this editor submitted (another browser tab, the MCP host).
   */
  submittedWorkflowOf: (runId: string) => string | undefined;
  triggerRun: () => Promise<void> | void;
}

export interface UseQueueModeResult {
  queueMode: QueueMode;
  setQueueMode: (mode: QueueMode) => void;
}

export function useQueueMode({
  enabled = true,
  dirty,
  submitting,
  activeNodes,
  latestRun,
  activeWorkflowId,
  submittedWorkflowOf,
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
    if (!dirty || submitting) return;
    const realNodes = (activeNodes || []).filter(
      n => n.type !== 'note' && n.type !== 'reroute',
    );
    if (realNodes.length === 0) return;
    const timer = setTimeout(() => {
      void triggerRunRef.current();
    }, 1500);
    return () => clearTimeout(timer);
  }, [enabled, queueMode, dirty, submitting, activeNodes]);

  // 'instant' mode: re-run the open workflow as soon as a run this editor
  // submitted for it finishes successfully. The run list also holds other
  // clients' runs, cloud runs and history, and the newest of those completing
  // must not start anything. Each completed run is considered once, and one
  // that had already completed when the mode turned on is not considered.
  const instantActive = enabled && queueMode === 'instant';
  const lastInstantRunRef = useRef<string | null>(null);
  const instantTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const submittingRef = useRef(submitting);
  submittingRef.current = submitting;
  const activeWorkflowIdRef = useRef(activeWorkflowId);
  activeWorkflowIdRef.current = activeWorkflowId;
  const latestRunRef = useRef(latestRun);
  latestRunRef.current = latestRun;
  useEffect(() => {
    if (!instantActive) return;
    const seen = latestRunRef.current;
    lastInstantRunRef.current = seen?.status === 'completed' ? seen.run_id : null;
  }, [instantActive]);
  useEffect(() => {
    if (!instantActive) return;
    // While a submission is in flight its run can complete before it is
    // registered as this editor's; it is looked at again once the submission ends.
    if (submitting) return;
    if (!latestRun) return;
    if (latestRun.status !== 'completed') return;
    if (lastInstantRunRef.current === latestRun.run_id) return;
    lastInstantRunRef.current = latestRun.run_id;
    const workflowId = submittedWorkflowOf(latestRun.run_id);
    if (latestRun.options?.cloud === true || workflowId === undefined || workflowId !== activeWorkflowId) return;
    if (instantTimerRef.current) return;
    // Tiny delay so the UI can settle and the user can still cancel
    // the auto-queue by switching mode before the next run fires. The timer is
    // not tied to this effect: a completed run is usually followed within a few
    // milliseconds by a snapshot update of the same run, and cancelling here
    // would drop the re-run because the run id is already recorded.
    instantTimerRef.current = setTimeout(() => {
      instantTimerRef.current = null;
      if (submittingRef.current || activeWorkflowIdRef.current !== workflowId) return;
      void triggerRunRef.current();
    }, 250);
  }, [instantActive, submitting, latestRun, activeWorkflowId, submittedWorkflowOf]);

  useEffect(() => () => {
    if (instantTimerRef.current) clearTimeout(instantTimerRef.current);
    instantTimerRef.current = null;
  }, [enabled, queueMode]);

  return { queueMode: enabled ? queueMode : 'manual', setQueueMode };
}
