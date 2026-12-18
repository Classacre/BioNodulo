// Queue-mode persistence + auto-run timers.
//
// Three modes:
//   - 'manual'  — user clicks Run. No auto-run.
//   - 'change'  — runs 1.5s after the open workflow is edited (debounced).
//   - 'instant' — re-runs 250ms after a run this person started for the open
//                 workflow completes successfully.
//
// Neither mode runs a tab that is paused (features/runs/foreignContent): one
// bound to a room, or one holding content that was not made in this editor,
// until the person has pressed Run for it. What the tab took on while paused
// is not run when the pause ends either.
//
// The mode is one choice of this browser's (queueModeAtom), read by the top bar
// and by the one component that runs the open tab by it (QueueModeRunner).

import { useEffect, useRef } from 'react';
import { atom, useAtom } from 'jotai';
import { isOwnRunId } from '../../features/runs/runOwnership';
import { isDrawingOnly } from '../../utils/drawingOnly';
import type { QueueMode, WorkflowNode, RunRecord } from '../../types';

const QUEUE_MODE_KEY = 'bionodulo.queueMode';

/** The queue mode this browser keeps; manual when none is kept or storage is blocked. */
export function storedQueueMode(): QueueMode {
  try {
    const stored = localStorage.getItem(QUEUE_MODE_KEY);
    if (stored === 'change' || stored === 'instant' || stored === 'manual') return stored;
  } catch {
    /* storage blocked */
  }
  return 'manual';
}

const chosenQueueModeAtom = atom<QueueMode>(storedQueueMode());

/** The queue mode the person chose; setting it keeps it in this browser. */
export const queueModeAtom = atom(
  get => get(chosenQueueModeAtom),
  (_get, set, mode: QueueMode) => {
    set(chosenQueueModeAtom, mode);
    try {
      localStorage.setItem(QUEUE_MODE_KEY, mode);
    } catch {
      /* quota */
    }
  },
);

/** Tabs whose next change of content is an opening (a template put into the tab), not an edit. */
const openedTabs = new Set<string>();

/**
 * The content `workflowId` holds next was opened into it, not made by an
 * edit: like a workflow opened in a tab of its own, it starts no run.
 */
export function queueContentOpened(workflowId: string): void {
  openedTabs.add(workflowId);
}

export interface UseQueueModeArgs {
  enabled?: boolean;
  /**
   * What a run of the open workflow is made of: its steps, their values and
   * links. A change of it while the same workflow stays open is an edit.
   */
  contentKey: string;
  /** A run submission request from this editor is in flight. */
  submitting: boolean;
  /**
   * The open tab may not be run by a queue mode now: it is bound to a room, or
   * holds content this person has not run yet.
   */
  paused?: boolean;
  activeNodes: WorkflowNode[];
  /** The newest run, which may be any client's. */
  latestRun: Pick<RunRecord, 'run_id' | 'status' | 'options' | 'workflow_id'> | undefined;
  /** The workflow of the open tab, which `triggerRun` runs. */
  activeWorkflowId: string | undefined;
  triggerRun: () => Promise<unknown> | void;
}

export interface UseQueueModeResult {
  queueMode: QueueMode;
  setQueueMode: (mode: QueueMode) => void;
}

export function useQueueMode({
  enabled = true,
  contentKey,
  submitting,
  paused = false,
  activeNodes,
  latestRun,
  activeWorkflowId,
  triggerRun,
}: UseQueueModeArgs): UseQueueModeResult {
  const [queueMode, setQueueMode] = useAtom(queueModeAtom);

  // Keep a ref to the latest triggerRun so the effects don't re-bind on every
  // render of the parent (handleRun's identity changes whenever the workflow
  // is edited).
  const triggerRunRef = useRef(triggerRun);
  useEffect(() => {
    triggerRunRef.current = triggerRun;
  }, [triggerRun]);
  // Read again when a timer fires: content can arrive during the delay.
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  // 'change' mode: debounce a run once the open workflow holds content that
  // no run of this mode has started from, after an edit. Opening another
  // workflow is no edit, and an edit made while a submission is in flight is
  // run once it is done. While the tab is paused what it holds counts as
  // started from, so the end of the pause runs nothing. Skip if the workflow
  // has no executable nodes — notes, frames and reroutes alone shouldn't
  // trigger a backend run.
  const ranFrom = useRef<{ workflowId: string | undefined; key: string }>({ workflowId: activeWorkflowId, key: contentKey });
  useEffect(() => {
    const opened = activeWorkflowId !== undefined && openedTabs.delete(activeWorkflowId);
    if (ranFrom.current.workflowId !== activeWorkflowId || paused || opened) {
      ranFrom.current = { workflowId: activeWorkflowId, key: contentKey };
      return;
    }
    if (!enabled || queueMode !== 'change') return;
    if (ranFrom.current.key === contentKey || submitting) return;
    if (!(activeNodes || []).some(node => !isDrawingOnly(node))) return;
    const timer = setTimeout(() => {
      if (pausedRef.current) return;
      ranFrom.current = { workflowId: activeWorkflowId, key: contentKey };
      void triggerRunRef.current();
    }, 1500);
    return () => clearTimeout(timer);
  }, [enabled, queueMode, contentKey, submitting, paused, activeNodes, activeWorkflowId]);

  // 'instant' mode: re-run the open workflow as soon as a run this person
  // started for it finishes successfully, also one started before a reload.
  // The run list also holds other clients' runs, cloud runs and history, and
  // the newest of those completing must not start anything. Each completed run
  // is considered once, and one that had already completed when the mode
  // turned on is not considered. A run that completes while the tab is paused
  // is not repeated: the tab may hold more than that run ran.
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
    // registered as this person's; it is looked at again once the submission ends.
    if (submitting) return;
    if (!latestRun) return;
    if (latestRun.status !== 'completed') return;
    if (lastInstantRunRef.current === latestRun.run_id) return;
    lastInstantRunRef.current = latestRun.run_id;
    const workflowId = latestRun.workflow_id;
    if (latestRun.options?.cloud === true || !isOwnRunId(latestRun.run_id) || !workflowId || workflowId !== activeWorkflowId) return;
    if (paused || instantTimerRef.current) return;
    // Tiny delay so the UI can settle and the user can still cancel
    // the auto-queue by switching mode before the next run fires. The timer is
    // not tied to this effect: a completed run is usually followed within a few
    // milliseconds by a snapshot update of the same run, and cancelling here
    // would drop the re-run because the run id is already recorded.
    instantTimerRef.current = setTimeout(() => {
      instantTimerRef.current = null;
      if (submittingRef.current || pausedRef.current || activeWorkflowIdRef.current !== workflowId) return;
      void triggerRunRef.current();
    }, 250);
  }, [instantActive, submitting, paused, latestRun, activeWorkflowId]);

  useEffect(() => () => {
    if (instantTimerRef.current) clearTimeout(instantTimerRef.current);
    instantTimerRef.current = null;
  }, [enabled, queueMode]);

  return { queueMode: enabled ? queueMode : 'manual', setQueueMode };
}
