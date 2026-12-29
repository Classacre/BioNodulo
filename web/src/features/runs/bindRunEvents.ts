// Backend events -> runs and logs stores.
//
// install logs, run lifecycle, node lifecycle, previews and queue events each
// write the run records (state/runs) and the console buffer (state/logs)
// directly. Runs are read from the store when an event needs them, so nothing
// re-subscribes when a run changes.

import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import { onEvent } from '../../api/events';
import { logError } from '../../state/logging';
import { appendLog } from '../../state/logs';
import {
  capNodeOutputs,
  forgetPreviews,
  getRuns,
  isCloudRun,
  setNodeRunStatus,
  skipReasonFromEvent,
  updateRun,
  type NodeRunDetails,
} from '../../state/runs';
import { nodeDownloadKey, nodeDownloadProgressAtom } from '../../state/runAtoms';
import { runFeedback } from '../runFeedback/runFeedback';
import { failureReason, subgraphPathOf } from '../runFeedback/runResults';
import type { LogEntry, NodeStatus } from '../../types';
import { previewKindForPath } from '../../utils/nodePreview';
import { applySnapshot, isInSnapshot } from './runSnapshot';
import { loadHistory } from './useRunQueueBootstrap';

type Payload = Record<string, unknown>;

const store = getDefaultStore();
type TerminalStatus = 'completed' | 'error' | 'cancelled';
/**
 * How a run ended, for its nodes: `interrupted` when the engine restarted
 * under it, `gone` when the engine no longer knows the run at all.
 */
export type RunOutcome = TerminalStatus | 'interrupted' | 'gone';

export interface RunEventDeps {
  t: TFunction;
  /** The run had ended before the editor followed it: its events fill the run list and the console, and raise no message. */
  quiet?: boolean;
}

function workflowStatusLabel(t: TFunction, status: unknown): string {
  switch (status) {
    case 'completed':
      return t('console.actions.workflowStatusCompleted');
    case 'failed':
      return t('console.actions.workflowStatusFailed');
    case 'cancelled':
      return t('console.actions.workflowStatusCancelled');
    case 'error':
      return t('console.actions.workflowStatusError');
    default:
      return String(status || '');
  }
}

/**
 * The ended run's status in the editor's words, and how its nodes ended. A run
 * stopped by a restart stays among the cancelled runs in the list (it can be
 * retried like them), but its nodes say why they stopped.
 */
export function runOutcome(serverStatus: unknown): { status: TerminalStatus; outcome: RunOutcome } | null {
  switch (serverStatus) {
    case 'completed':
      return { status: 'completed', outcome: 'completed' };
    case 'failed':
      return { status: 'error', outcome: 'error' };
    case 'cancelled':
      return { status: 'cancelled', outcome: 'cancelled' };
    case 'interrupted':
      return { status: 'cancelled', outcome: 'interrupted' };
    default:
      return null;
  }
}

/**
 * What needs the engine's record of a run is loaded on first use. Without it
 * (the engine is gone, the chunk cannot be fetched) a run keeps the state its
 * events gave it.
 */
function withStoredRuns(use: (stored: typeof import('./storedRun')) => void): void {
  import('./storedRun').then(use).catch((err: unknown) => logError('runs.stored', err));
}

/**
 * What an event about a step is filed under. A step inside a subgraph or a
 * Sub-Workflow is not on the canvas and may share its id with one that is: it
 * stands behind the steps that hold it ("sub/plot"). A step of a loop or
 * try/catch body is on the canvas and shows its latest pass.
 */
function stepKey(payload: Payload): string {
  return [...subgraphPathOf(payload), payload.node_id].join('/');
}

interface NodeEvent {
  status: NodeStatus['status'];
  level: LogEntry['level'];
  key: string;
  params?: (payload: Payload) => Record<string, unknown>;
}

const NODE_EVENTS = new Map<unknown, NodeEvent>(Object.entries({
  node_start: {
    status: 'running', level: 'info', key: 'console.actions.nodeStartedLog',
    params: payload => ({ progress: payload.progress, type: payload.node_type }),
  },
  node_complete: { status: 'completed', level: 'success', key: 'console.actions.nodeCompletedLog' },
  node_error: { status: 'error', level: 'error', key: 'console.actions.nodeErrorLog' },
  node_skip: {
    status: 'skipped', level: 'warn', key: 'console.actions.nodeSkippedLog',
    params: payload => ({ reason: payload.reason }),
  },
  node_bypass: { status: 'skipped', level: 'warn', key: 'console.actions.nodeBypassedLog' },
  node_cache_hit: { status: 'cached', level: 'info', key: 'console.actions.nodeCacheHitLog' },
} satisfies Record<string, NodeEvent>));

/**
 * What a node_bypass event says the node did: each output it filled and the
 * input that filled it, the outputs it left empty, and why it passed nothing.
 * Nothing else shows a bypass, so the run keeps it for the run detail.
 */
function bypassDetails(payload: Payload): Pick<NodeRunDetails, 'passed' | 'inactive_outputs' | 'why_nothing_passed'> {
  const details: Pick<NodeRunDetails, 'passed' | 'inactive_outputs' | 'why_nothing_passed'> = {};
  if (payload.passed && typeof payload.passed === 'object' && !Array.isArray(payload.passed)) {
    details.passed = Object.fromEntries(Object.entries(payload.passed as Payload)
      .filter((entry): entry is [string, string] => typeof entry[1] === 'string'));
  }
  if (Array.isArray(payload.inactive_outputs)) {
    details.inactive_outputs = payload.inactive_outputs.filter((port): port is string => typeof port === 'string');
  }
  if (typeof payload.why_nothing_passed === 'string' && payload.why_nothing_passed) {
    details.why_nothing_passed = payload.why_nothing_passed;
  }
  return details;
}

/** Times, outputs and skip reasons a node event carries besides its status. */
function nodeRunDetails(type: unknown, payload: Payload, timestamp: string): Omit<NodeRunDetails, 'error'> {
  switch (type) {
    case 'node_start':
      return { started_at: timestamp };
    case 'node_complete':
    case 'node_cache_hit':
      return { ended_at: timestamp, outputs: capNodeOutputs(payload.outputs) ?? undefined };
    case 'node_error':
      return { ended_at: timestamp };
    case 'node_skip':
      return { ended_at: timestamp, skip_reason: skipReasonFromEvent(payload.reason) };
    case 'node_bypass':
      return { ended_at: timestamp, skip_reason: 'bypassed', ...bypassDetails(payload) };
    default:
      return {};
  }
}

/** A step whose attempt failed and that is tried again: the console says why and how long it waits, the step which attempt it is. */
function noteRetry(payload: Payload, runId: string, old: boolean, t: TFunction, log: (entry: Omit<LogEntry, 'timestamp'>) => void): void {
  forgetPreviews(runId, String(payload.scoped_id || payload.node_id));
  const number = Number(payload.attempt);
  const of = Number(payload.max_attempts);
  if (!(number > 1) || !(of >= number)) return;
  const reason = failureReason(String(payload.error ?? ''));
  const wait = Number(payload.delay_seconds) || 0;
  if (subgraphPathOf(payload).length === 0 && payload.scope !== 'subgraph') {
    setNodeRunStatus(runId, String(payload.node_id), old ? null : 'running', undefined, { attempt: { number, of, error: reason } });
  }
  log({
    run_id: runId,
    node_id: stepKey(payload),
    level: 'warn',
    message: t(wait > 0 ? 'console.actions.attemptFailedWaitLog' : 'console.actions.attemptFailedLog', {
      number: number - 1, of, seconds: wait, message: reason || t('console.actions.nodeErrorFallback'),
    }),
  });
}

function setDownloadProgress(payload: Payload): void {
  // Rendered as a bar on the node itself. Cleared on completion so a
  // finished node does not keep a stale bar.
  const key = nodeDownloadKey(String(payload.run_id), stepKey(payload));
  store.set(nodeDownloadProgressAtom, previous => {
    if (payload.done) {
      if (!(key in previous)) return previous;
      const next = { ...previous };
      delete next[key];
      return next;
    }
    return {
      ...previous,
      [key]: {
        downloaded: Number(payload.downloaded_bytes) || 0,
        total: Number(payload.total_bytes) || 0,
        url: payload.url ? String(payload.url) : undefined,
      },
    };
  });
}

export function handleRunEvent(message: unknown, { t, quiet = false }: RunEventDeps): void {
  if (!message || typeof message !== 'object') return;
  const data = message as Payload;
  const payload = typeof data.data === 'object' && data.data !== null ? data.data as Payload : {};
  const timestamp = String(payload.timestamp || new Date().toISOString());
  const type = data.type;
  const log = (entry: Omit<LogEntry, 'timestamp'>) => appendLog({ ...entry, timestamp });

  switch (type) {
    // Install events (pixi installer and dependency installer)
    case 'install.log':
      log({
        run_id: String(payload.job_id || 'install-pixi'),
        node_id: 'host',
        level: (payload.level as LogEntry['level']) || 'info',
        message: String(payload.message || ''),
      });
      return;
    case 'install.progress':
      log({
        run_id: String(payload.job_id || 'dependency-install'),
        node_id: 'host',
        level: (payload.level as LogEntry['level']) || 'info',
        message: String(payload.message || ''),
      });
      return;
    case 'log':
      if (!payload.message) return;
      log({
        run_id: String(payload.run_id || data.source || 'workflow'),
        node_id: payload.node_id ? stepKey(payload) : 'engine',
        level: (payload.level as LogEntry['level']) || 'info',
        message: String(payload.message),
      });
      return;
    case 'node_download_progress':
      setDownloadProgress(payload);
      return;
    case 'preview': {
      const runId = String(payload.run_id || data.source || '');
      const nodeId = String(payload.node_id || '');
      const path = String(payload.path || '');
      if (runId && nodeId && path) {
        const key = stepKey(payload);
        const place = String(payload.scoped_id || nodeId);
        // The next pass of a loop shows its own pictures, not one more.
        const run = getRuns().find(item => item.run_id === runId);
        const pictures = run?.preview_places?.[key] === place ? run.pictures?.[key] ?? [] : [];
        updateRun(runId, {
          previews: { [key]: path }, preview_places: { [key]: place },
          pictures: { [key]: previewKindForPath(path) === 'image' ? [...new Set([...pictures, path])] : pictures },
        });
      }
      return;
    }
  }

  const nodeEvent = NODE_EVENTS.get(type);
  const runId = String(payload.run_id || data.source || 'workflow');
  const old = (nodeEvent !== undefined || type === 'node_retry') && isInSnapshot(runId, payload.timestamp);
  if (typeof type === 'string' && !old && !quiet) runFeedback.onRunEvent(type, payload);
  if (nodeEvent) {
    const nodeId = String(payload.node_id);
    const error = type === 'node_error' ? String(payload.error || t('console.actions.nodeErrorFallback')) : undefined;
    // Inside a subgraph node ids are numbered anew: such a step is not on the
    // canvas (its subgraph node is, and reports for it) and may share the id of
    // a node that is. A step of a loop or try/catch body is on the canvas and
    // shows its latest pass.
    const path = subgraphPathOf(payload);
    if (path.length === 0 && payload.scope !== 'subgraph') {
      setNodeRunStatus(runId, nodeId, old ? null : nodeEvent.status, error, nodeRunDetails(type, payload, timestamp));
    } else if (error !== undefined && path.length > 0) {
      setNodeRunStatus(runId, path[0], null, undefined, { failed_inside: { node_id: nodeId, path } });
    }
    log({
      run_id: runId,
      node_id: stepKey(payload),
      level: nodeEvent.level,
      // The node is named by the line itself, so the engine's "Execution
      // failed for <node id>: " prefix is left out, as in the stored run log.
      message: t(nodeEvent.key, error === undefined ? nodeEvent.params?.(payload) : { message: failureReason(error) }),
    });
    return;
  }

  switch (type) {
    case 'node_retry':
      noteRetry(payload, runId, old, t, log);
      return;
    case 'start': {
      const count = Number(payload.total_nodes || 0);
      log({
        run_id: runId, node_id: 'engine', level: 'info',
        message: t('console.actions.workflowStartedLog', { count, nodeWord: t('console.nodesCount', { count }) }),
      });
      return;
    }
    case 'complete':
      log({
        run_id: runId, node_id: 'engine', level: payload.status === 'completed' ? 'success' : 'error',
        message: t('console.actions.workflowCompletedLog', { status: workflowStatusLabel(t, payload.status) }),
      });
      return;
    case 'error':
      log({
        run_id: runId, node_id: 'engine', level: 'error',
        message: t('console.actions.workflowErrorLog', { message: payload.message }),
      });
      return;
    case 'cancelled':
      log({
        run_id: runId, node_id: payload.node_id ? stepKey(payload) : 'engine', level: 'warn',
        message: t('console.actions.workflowCancelledLog'),
      });
      return;
  }

  const queuedRunId = String(payload.run_id);
  switch (type) {
    case 'queue_submit':
      log({ run_id: queuedRunId, node_id: 'queue', level: 'info', message: t('console.actions.queueRunSubmittedLog') });
      return;
    case 'queue_start':
      log({ run_id: queuedRunId, node_id: 'queue', level: 'info', message: t('console.actions.queueRunStartedLog') });
      updateRun(queuedRunId, { status: 'running', start_time: timestamp });
      return;
    case 'queue_finish': {
      const cloud = isCloudRun(queuedRunId);
      log({
        // The engine's queue_error line gives the reason of a failure; a cloud run that failed without one has only this line.
        run_id: queuedRunId, node_id: 'queue', level: cloud && payload.status === 'failed' ? 'error' : 'success',
        message: t('console.actions.queueRunFinishedLog', { status: workflowStatusLabel(t, payload.status) }),
      });
      const ended = runOutcome(payload.status) ?? { status: 'cancelled', outcome: 'cancelled' };
      updateRun(queuedRunId, { status: ended.status, end_time: timestamp });
      // The stored run has the state and outputs of every step, those included
      // whose events never came. The engine stores nothing of a cloud run.
      if (!cloud) withStoredRuns(stored => { void stored.readRun(queuedRunId); });
      return;
    }
    case 'queue_error': {
      log({
        run_id: queuedRunId, node_id: 'queue', level: 'error',
        message: t('console.actions.runErrorLog', { message: payload.error }),
      });
      // Its queue_finish follows, and with it the stored run.
      updateRun(queuedRunId, { status: 'error', end_time: timestamp });
      return;
    }
    case 'queue_cancel':
      // Whoever cancelled it; a step still running then is shown as stopping.
      if (getRuns().some(run => run.run_id === queuedRunId)) updateRun(queuedRunId, { status: 'cancelled', end_time: timestamp });
      return;
    case 'queue_clear':
      withStoredRuns(stored => stored.readClearedQueue());
      return;
  }
}

/** Feed backend events into the stores until the returned function is called. */
export function bindRunEvents(
  t: TFunction,
  subscribe: (handler: (message: unknown) => void) => () => void = onEvent,
): () => void {
  let connectedBefore = false;
  return subscribe(message => {
    const { type, data } = (message ?? {}) as { type?: unknown; data?: Payload | null };
    if (type !== 'snapshot') {
      handleRunEvent(message, { t });
      return;
    }
    const listed = applySnapshot(data ?? {}, t('console.untitledWorkflow'));
    if (!listed) return;
    withStoredRuns(stored => {
      stored.followSnapshot(listed);
      stored.completeShownRuns();
    });
    // Runs of other clients may have come and gone since the last one.
    if (connectedBefore) void loadHistory(t);
    connectedBefore = true;
  });
}
