// The open tab's own run, as the Run button, the window title and the stop
// command see it: whether one is pending or running, and how far it got. A run
// of the same workflow that someone else started is left to the Runs panel.
// All of it is derived from the runs store, so a node event re-renders these
// readers only when one of their numbers changes.

import { atom, getDefaultStore } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { getSetting } from '../../settings/store';
import { canvasRunScopeAtom, isActiveRun, runsAtom } from '../../state/runs';
import type { NodeStatus, RunRecord, Workflow } from '../../types';
import { rightDockAtom } from '../layout/dockLayout';
import { setRunsDrawerOpen } from '../layout/layoutActions';
import { runFeedback } from '../runFeedback/runFeedback';
import { isOwnRun, ownRunIdsAtom } from './runOwnership';

/** Node statuses a step of the plan does not leave again. */
const ENDED: ReadonlySet<NodeStatus['status']> = new Set(['completed', 'cached', 'error', 'skipped']);

export interface RunProgress {
  runId: string;
  status: 'pending' | 'running';
  /** Steps of the plan that have ended: finished, taken from the cache, failed or skipped. */
  completed: number;
  /** Steps in the plan; 0 while the plan is not known. */
  total: number;
  /** The first step of the plan that is running, if any. */
  currentNodeId: string | null;
  currentNodeTitle: string | null;
  /** Steps running at the same time as that one: the engine may run independent steps side by side. */
  otherRunningSteps: number;
  /** When the run started, or was submitted while it waits; null when not known. */
  startedAt: number | null;
}

/**
 * The open workflow's active own run: the one that is running, otherwise the
 * pending one that will start first. Runs are listed newest first.
 */
export function pickActiveRun(
  runs: readonly RunRecord[],
  workflowId: string | null | undefined,
  own: ReadonlySet<string>,
): RunRecord | null {
  if (!workflowId) return null;
  let next: RunRecord | null = null;
  for (const run of runs) {
    if (run.workflow_id !== workflowId || !isActiveRun(run) || !isOwnRun(run, own)) continue;
    if (run.status === 'running') return run;
    next = run;
  }
  return next;
}

/** Every pending or running own run of a workflow, newest first: what Stop stops. */
export function activeRunsOfWorkflow(
  runs: readonly RunRecord[],
  workflowId: string | null | undefined,
  own: ReadonlySet<string>,
): RunRecord[] {
  if (!workflowId) return [];
  return runs.filter(run => run.workflow_id === workflowId && isActiveRun(run) && isOwnRun(run, own));
}

function nodeTitle(workflow: Workflow | null, nodeId: string): string {
  const shown = runFeedback.nodeTitle(nodeId);
  if (shown) return shown;
  const node = workflow?.nodes.find(candidate => candidate.id === nodeId);
  return node?.ui?.title || node?.node_info?.display_name || node?.type || nodeId;
}

function parseTime(value: string | undefined): number | null {
  if (!value) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

export function runProgress(run: RunRecord, workflow: Workflow | null): RunProgress {
  const plan = run.execution_plan ?? [];
  const statuses = new Map(run.node_statuses.map(node => [node.node_id, node.status]));
  let completed = 0;
  let running = 0;
  let currentNodeId: string | null = null;
  for (const nodeId of plan) {
    const status = statuses.get(nodeId);
    if (status && ENDED.has(status)) completed += 1;
    else if (status === 'running') {
      running += 1;
      currentNodeId ??= nodeId;
    }
  }
  return {
    runId: run.run_id,
    status: run.status === 'running' ? 'running' : 'pending',
    completed,
    total: plan.length,
    currentNodeId,
    currentNodeTitle: currentNodeId === null ? null : nodeTitle(workflow, currentNodeId),
    otherRunningSteps: Math.max(0, running - 1),
    startedAt: parseTime(run.start_time),
  };
}

/** Whole percent of the plan that has ended; 0 while the plan is not known. */
export function progressPercent(progress: Pick<RunProgress, 'completed' | 'total'>): number {
  if (progress.total <= 0) return 0;
  return Math.min(100, Math.floor((progress.completed / progress.total) * 100));
}

function sameProgress(a: RunProgress | null, b: RunProgress | null): boolean {
  if (a === null || b === null) return a === b;
  return a.runId === b.runId && a.status === b.status && a.completed === b.completed && a.total === b.total
    && a.currentNodeId === b.currentNodeId && a.currentNodeTitle === b.currentNodeTitle
    && a.otherRunningSteps === b.otherRunningSteps && a.startedAt === b.startedAt;
}

/** The pending or running own run of the open workflow tab, or null. Changes with every update of that run. */
export const activeRunAtom = atom<RunRecord | null>(get => pickActiveRun(
  get(runsAtom), get(canvasRunScopeAtom).workflow?.id, get(ownRunIdsAtom),
));

/** How far the open tab's run is; re-published only when a number or the current node changes. */
export const activeRunProgressAtom = selectAtom(
  atom(get => {
    const run = get(activeRunAtom);
    return run ? runProgress(run, get(canvasRunScopeAtom).workflow) : null;
  }),
  progress => progress,
  sameProgress,
);

export const hasActiveRunAtom = selectAtom(activeRunAtom, run => run !== null);

/** The open tab's other own runs that Stop also stops: a batch, or runs queued on change. */
export interface OtherActiveRuns {
  queued: number;
  /** Going at the same time as the active run (the engine may run a batch side by side). */
  running: number;
}

export const otherActiveRunsAtom = selectAtom(
  atom((get): OtherActiveRuns => {
    const active = get(activeRunAtom);
    const others = activeRunsOfWorkflow(get(runsAtom), get(canvasRunScopeAtom).workflow?.id, get(ownRunIdsAtom))
      .filter(run => run !== active);
    const running = others.filter(run => run.status === 'running').length;
    return { queued: others.length - running, running };
  }),
  counts => counts,
  (a, b) => a.queued === b.queued && a.running === b.running,
);

/** A field of the Inspector has the focus: the person is typing a value there. */
function typingInInspector(): boolean {
  if (getDefaultStore().get(rightDockAtom) !== 'inspector') return false;
  const focused = document.activeElement;
  return focused instanceof HTMLElement && focused.closest('.right-dock[data-dock="inspector"]') !== null;
}

/**
 * Every way of starting a run calls this once the run is submitted. The Runs
 * panel opens only when the person asked for that in the settings: open, it
 * covers the side of the canvas where a workflow's outputs usually are. It
 * does not take the side from an Inspector field being typed in, which would
 * drop what was typed: only a run nobody pressed starts while the focus is
 * there (a press moves it to the button, and Run's keys do not work there).
 */
export function revealRunsOnStart(): void {
  if (getSetting('bionodulo.runs.openOnRun') && !typingInInspector()) setRunsDrawerOpen(true);
}
