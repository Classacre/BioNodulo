import { apiDelete, apiGet, apiPost, ApiError } from '../../api/client';
import { safeValidateRunsList } from '../../api/validators';
import { cancelCloudRun } from '../../api/website';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import i18n from '../../i18n';
import { confirmDialog, type DialogOptions } from '../../state/dialogs';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { getRuns, noteHistoryCleared, normalizeNodeStatuses, removeRun } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import { createWorkflowId, withWorkflowId } from '../../utils/workflowId';
import { runFeedback } from '../runFeedback/runFeedback';
import { foreignContent } from './foreignContent';
import type { CloudRunPollContext } from './pollCloudRun';
import { pendingRunRecord, registerRun } from './runSubmission';

type SetRuns = (update: (previous: RunRecord[]) => RunRecord[]) => void;
type PollCloudRun = (runId: string, context?: CloudRunPollContext) => void;

/**
 * Merge the local engine's /queue and /history payloads into run records,
 * active runs first. A payload that fails validation contributes nothing.
 */
export function runRecordsFromQueueAndHistory(queueData: unknown, historyData: unknown, untitledWorkflowName: string): RunRecord[] {
  const allRuns: RunRecord[] = [];
  const seen = new Set<string>();
  const validatedQueue = queueData ? safeValidateRunsList(queueData) : null;
  const validatedHistory = historyData ? safeValidateRunsList(historyData) : null;
  const queueRuns = validatedQueue?.ok ? validatedQueue.value : [];
  const historyRuns = validatedHistory?.ok ? validatedHistory.value : [];
  const toRunRecord = (h: typeof queueRuns[number]): RunRecord => ({
    run_id: h.run_id,
    ...(h.workflow_id ? { workflow_id: h.workflow_id } : {}),
    status: h.status as RunRecord['status'],
    workflow_name: h.workflow_name || untitledWorkflowName,
    node_statuses: normalizeNodeStatuses(h.node_statuses),
    node_outputs: {},
    execution_plan: h.execution_plan,
    previews: h.previews as Record<string, string>,
    artifacts: h.artifacts as Record<string, string>,
    start_time: h.start_time,
    end_time: h.end_time,
    error: h.error,
  });

  // Queue items first (active runs)
  for (const h of queueRuns) {
    const run = toRunRecord(h);
    allRuns.push(run);
    seen.add(run.run_id);
  }

  // History items (completed runs)
  for (const h of historyRuns) {
    if (seen.has(h.run_id)) continue;
    const run = toRunRecord(h);
    allRuns.push(run);
    seen.add(run.run_id);
  }
  return allRuns;
}

type CancelDeps = {
  updateRun: (runId: string, patch: Partial<RunRecord>) => void;
};

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** The question before one run is cancelled. */
export function cancelRunQuestion(run: RunRecord): DialogOptions {
  return {
    title: i18n.t('console.actions.cancelRunTitle'),
    message: i18n.t('console.actions.cancelRunMessage', { name: run.workflow_name || run.run_id }),
    confirmLabel: i18n.t('console.cancelRun'),
    tone: 'danger',
  };
}

/**
 * Cancels the run where it runs; true when it was cancelled, false when that
 * failed (with a message) or when the run had ended by itself before the
 * answer came: the website answers such a cancel like any other, and the run
 * keeps the end the list has by then.
 */
export async function requestCancel(run: RunRecord, { updateRun }: CancelDeps): Promise<boolean> {
  try {
    if (run.options?.cloud === true) {
      await cancelCloudRun(run.run_id);
    } else {
      await apiPost(`/api/queue/${encodeURIComponent(run.run_id)}/cancel`);
    }
    const status = getRuns().find(candidate => candidate.run_id === run.run_id)?.status;
    if (status === 'completed' || status === 'error') return false;
    updateRun(run.run_id, { status: 'cancelled', end_time: new Date().toISOString() });
    return true;
  } catch (err) {
    logError('app.queue.cancel', err);
    toast.error(i18n.t('console.actions.couldNotCancelRun'), { message: errorText(err) });
    return false;
  }
}

export function createCancelRunHandler(deps: CancelDeps) {
  // `confirm: false` skips the question, for a stop that loses little work.
  return async (run: RunRecord, { confirm = true }: { confirm?: boolean } = {}) => {
    if (confirm && !await confirmDialog(cancelRunQuestion(run))) return;
    if (await requestCancel(run, deps)) runFeedback.onCancelled(run.run_id, run.workflow_name || run.run_id);
  };
}

/**
 * Cancels several runs one after the other, without asking, in the order
 * given, then the runs `later` resolves to (runs admitted after the list was
 * read). Several runs get one message that says how many were cancelled and
 * names `workflowName`, the workflow they are runs of. It is there as soon as
 * the first list is through, since an answer can take minutes, and is counted
 * up when a later run was cancelled too.
 */
export function createCancelRunsHandler(deps: CancelDeps & { workflowName?: string }) {
  const cancelOne = createCancelRunHandler(deps);
  return async (runs: RunRecord[], later?: Promise<RunRecord[]>) => {
    if (runs.length <= 1 && !later) {
      if (runs[0]) await cancelOne(runs[0], { confirm: false });
      return;
    }
    const cancelled: Array<{ runId: string; name: string }> = [];
    const cancelAll = async (list: RunRecord[]) => {
      const before = cancelled.length;
      const done = runFeedback.stopMany(list.map(run => run.run_id), deps.workflowName);
      try {
        for (const run of list) {
          if (await requestCancel(run, deps)) cancelled.push({ runId: run.run_id, name: run.workflow_name || run.run_id });
        }
      } finally {
        // Nothing new to count: the message stays as it is, closed if the person closed it.
        done(cancelled.length > before ? cancelled : []);
      }
    };
    await cancelAll(runs);
    await cancelAll(await later ?? []);
  };
}

/**
 * Shows the workflow of a cloud run: its tab, or in the desktop app, which
 * opens no cloud workflow itself, the hosted editor in the browser when that
 * tab is closed. Resolves to whether it is a tab here.
 */
async function showCloudRunWorkflow(run: RunRecord, openCloudWorkflow: (id: string) => Promise<boolean>): Promise<boolean> {
  if (!run.workflow_id) throw new Error(i18n.t('console.actions.noRunWorkflowSnapshot'));
  if (await openCloudWorkflow(run.workflow_id)) return true;
  const cloudId = run.options?.cloudWorkflowId;
  if (typeof cloudId !== 'string') throw new Error(i18n.t('console.actions.couldNotLoadWorkflow'));
  const { openOnWebsite } = await import('./cloudRunTrouble');
  openOnWebsite(cloudId);
  return false;
}

export function createLoadRunWorkflowHandler({ openCloudWorkflow, pollCloudRun, addWorkflow, editorMode, canvasRef }: {
  openCloudWorkflow: (id: string) => Promise<boolean>;
  pollCloudRun: PollCloudRun;
  addWorkflow: (workflow: Workflow) => string;
  editorMode: boolean;
  canvasRef: { current: Pick<WorkflowCanvasRef, 'frameWorkflow'> | null };
}) {
  return async (run: RunRecord) => {
    try {
      if (run.options?.cloud === true) {
        if (!await showCloudRunWorkflow(run, openCloudWorkflow)) return;
        pollCloudRun(run.run_id, { workflow_id: run.workflow_id, workflow_name: run.workflow_name });
        toast.success(i18n.t('console.actions.workflowLoadedFromRun'), { message: run.workflow_name });
        return;
      }
      const data = await apiGet<{ workflow?: Workflow; workflow_name?: string }>(
        `/api/runs/${encodeURIComponent(run.run_id)}`,
      );
      const workflow = data.workflow;
      if (!workflow || !Array.isArray(workflow.nodes)) {
        throw new Error(i18n.t('console.actions.noRunWorkflowSnapshot'));
      }
      const named: Workflow = {
        ...workflow,
        name: workflow.name || run.workflow_name || i18n.t('console.actions.loadedRunFallbackName', { runId: run.run_id.slice(0, 8) }),
      };
      const openedId = addWorkflow(withWorkflowId(named, editorMode ? createWorkflowId() : named.id || createWorkflowId()));
      // A guest's, the assistant's or a trigger's run counts as own as well, so
      // nothing says that the person has read these steps: a queue mode waits
      // for a press of Run.
      if (named.nodes.length > 0) foreignContent.mark(openedId);
      toast.success(i18n.t('console.actions.workflowLoadedFromRun'), { message: named.name });
      canvasRef.current?.frameWorkflow(openedId);
    } catch (err) {
      logError('app.run.loadWorkflow', err);
      toast.error(i18n.t('console.actions.couldNotLoadWorkflow'), { message: errorText(err) });
    }
  };
}

// Retry is a button of the Runs panel, so the panel is already open. The
// handler resolves to the id of the run it started, if it started one (a
// cloud run's retry opens its workflow instead).
export function createRetryRunHandler({ openCloudWorkflow, pollCloudRun, beforeRepeat }: {
  openCloudWorkflow: (id: string) => Promise<boolean>;
  pollCloudRun: PollCloudRun;
  /** Asked before a local run is repeated: false when it is not to be, with the run that was started in its place, if any. */
  beforeRepeat?: (run: RunRecord) => Promise<{ repeat: boolean; startedInstead?: string }>;
}) {
  return async (run: RunRecord): Promise<string | undefined> => {
    try {
      if (run.options?.cloud === true) {
        if (!await showCloudRunWorkflow(run, openCloudWorkflow)) return undefined;
        pollCloudRun(run.run_id, {
          workflow_id: run.workflow_id, workflow_name: run.workflow_name, start_time: run.start_time,
        });
        toast.info(i18n.t('console.actions.currentWorkflowOpened'), {
          message: i18n.t('console.actions.reviewCurrentWorkflow'),
        });
        return undefined;
      }
      const asked = await beforeRepeat?.(run);
      if (asked && !asked.repeat) return asked.startedInstead;
      const data = await apiPost<{ run_id: string; status?: string }>(
        `/api/runs/${encodeURIComponent(run.run_id)}/retry`,
      );
      // A retry asked for here is this person's run, whoever started the first
      // one. It runs the same stored workflow.
      registerRun(pendingRunRecord({
        run_id: data.run_id,
        workflow_id: run.workflow_id,
        workflow_name: i18n.t('console.actions.retryWorkflowName', { name: run.workflow_name || i18n.t('console.untitledWorkflow') }),
        execution_plan: run.execution_plan ?? [],
      }));
      toast.success(i18n.t('console.actions.retryQueued'), { message: data.run_id });
      return data.run_id;
    } catch (err) {
      logError('app.run.retry', err);
      // The reader of refusals is a file of the same engine: without an answer it would not load either.
      const message = err instanceof ApiError ? (await import('./runRefusal')).refusalText(err) : errorText(err);
      toast.error(i18n.t('console.actions.couldNotRetryRun'), { message });
      return undefined;
    }
  };
}

export function createMoveRunHandler({ getRuns, setRuns }: {
  getRuns: () => RunRecord[];
  setRuns: SetRuns;
}) {
  return async (run: RunRecord, direction: 'up' | 'down') => {
    // The list is newest first; the engine starts the waiting runs from the other end.
    const waiting = getRuns().filter(candidate => candidate.status === 'pending' && candidate.options?.cloud !== true).reverse();
    const currentIndex = waiting.findIndex(candidate => candidate.run_id === run.run_id);
    const nextIndex = currentIndex + (direction === 'up' ? -1 : 1);
    if (currentIndex < 0 || nextIndex < 0 || nextIndex >= waiting.length) return;
    try {
      await apiPost('/api/queue/reorder', { run_id: run.run_id, index: nextIndex });
      setRuns(prev => {
        const next = [...prev];
        const from = next.findIndex(candidate => candidate.run_id === run.run_id);
        const to = next.findIndex(candidate => candidate.run_id === waiting[nextIndex].run_id);
        if (from < 0 || to < 0) return prev;
        const [removed] = next.splice(from, 1);
        next.splice(to, 0, removed);
        return next;
      });
    } catch (err) {
      logError('app.queue.reorder', err);
      toast.error(i18n.t('console.actions.couldNotReorderQueue'), { message: errorText(err) });
    }
  };
}

export function createClearQueueHandler({ getRuns, setRuns }: {
  getRuns: () => RunRecord[];
  setRuns: SetRuns;
}) {
  return async () => {
    const ok = await confirmDialog({
      title: i18n.t('console.actions.clearQueueTitle'),
      message: i18n.t('console.actions.clearQueueMessage'),
      confirmLabel: i18n.t('console.clearQueue'),
      tone: 'warning',
    });
    if (!ok) return;
    try {
      await apiPost('/api/queue/clear');
      // The server's queue_clear event names no runs, so end their messages here.
      runFeedback.onCleared(getRuns()
        .filter(run => run.status === 'pending' && run.options?.cloud !== true)
        .map(run => run.run_id));
      // A cloud run waits for its machine, not in this queue: taken off the list it would come back as a local run nothing can stop.
      setRuns(prev => prev.filter(run => run.status !== 'pending' || run.options?.cloud === true));
      toast.success(i18n.t('console.actions.queueCleared'));
    } catch (err) {
      logError('app.queue.clear', err);
      toast.error(i18n.t('console.actions.couldNotClearQueue'), { message: errorText(err) });
    }
  };
}

export function createClearHistoryHandler({ setRuns }: {
  setRuns: SetRuns;
}) {
  return async () => {
    const ok = await confirmDialog({
      title: i18n.t('console.actions.clearHistoryTitle'),
      message: i18n.t('console.actions.clearHistoryMessage'),
      confirmLabel: i18n.t('console.clearHistory'),
      tone: 'warning',
    });
    if (!ok) return;
    try {
      await apiPost('/api/history/clear');
      noteHistoryCleared();
      // The engine's history holds no cloud run: it is not in what was cleared.
      setRuns(prev => prev.filter(run => run.status === 'pending' || run.status === 'running' || run.options?.cloud === true));
      toast.success(i18n.t('console.actions.historyCleared'));
    } catch (err) {
      logError('app.history.clear', err);
      toast.error(i18n.t('console.actions.couldNotClearHistory'), { message: errorText(err) });
    }
  };
}

export function createDeleteHistoryEntryHandler({ setRuns }: {
  setRuns: SetRuns;
}) {
  return async (run: RunRecord) => {
    try {
      await apiDelete(`/api/history/${encodeURIComponent(run.run_id)}`);
      setRuns(prev => prev.filter(r => r.run_id !== run.run_id));
      removeRun(run.run_id);
    } catch (err) {
      // Deleted in another window, or taken by "Finished runs to keep": the
      // row goes instead of staying in a list where nothing can be done with it.
      if (err instanceof ApiError && err.status === 404) {
        removeRun(run.run_id);
        toast.info(i18n.t('console.actions.runAlreadyGone'));
        return;
      }
      logError('app.history.delete', err);
      const detail = err instanceof ApiError ? `${err.status} ${err.statusText}` : err instanceof Error ? err.message : String(err);
      toast.error(i18n.t('console.actions.couldNotDeleteRun'), { message: detail });
    }
  };
}
