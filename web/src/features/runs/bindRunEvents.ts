// Backend events -> runs and logs stores.
//
// install logs, run lifecycle, node lifecycle, previews and queue events each
// write the run records (state/runs) and the console buffer (state/logs)
// directly. Runs are read from the store when an event needs them, so nothing
// re-subscribes when a run changes.

import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import { ApiError, apiGet } from '../../api/client';
import { onEvent, onStatus } from '../../api/events';
import { appendLog } from '../../state/logs';
import {
  capNodeOutputs,
  getRuns,
  isActiveRun,
  normalizeNodeStatus,
  normalizeNodeStatuses,
  setNodeRunStatus,
  setRuns,
  skipReasonFromEvent,
  updateRun,
  type NodeRunDetails,
} from '../../state/runs';
import { nodeDownloadProgressAtom } from '../../state/runAtoms';
import { runFeedback } from '../runFeedback/runFeedback';
import { failureReason } from '../runFeedback/runResults';
import type { LogEntry, NodeOutputValue, NodeStatus, RunRecord } from '../../types';

type Payload = Record<string, unknown>;

const store = getDefaultStore();
type TerminalStatus = 'completed' | 'error' | 'cancelled';
/**
 * How a run ended, for its nodes: `interrupted` when the engine restarted
 * under it, `gone` when the engine no longer knows the run at all.
 */
type RunOutcome = TerminalStatus | 'interrupted' | 'gone';

export interface RunEventDeps {
  t: TFunction;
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

function applyRunSnapshot(runId: string, runData: Record<string, unknown>, status: RunRecord['status'], endTime?: string): void {
  const result = runData.result as Record<string, unknown> | undefined;
  const progress: Partial<RunRecord> = { status, ...(endTime ? { end_time: endTime } : {}) };
  if (typeof runData.workflow_id === 'string' && runData.workflow_id) progress.workflow_id = runData.workflow_id;
  const nodeStatuses = new Map<string, NodeStatus>();
  for (const node of normalizeNodeStatuses(runData.node_statuses)) nodeStatuses.set(node.node_id, node);
  const nodeOutputs: Record<string, Record<string, NodeOutputValue>> = {};
  // Older servers omitted failures and cache hits from the top-level
  // summary. Detailed results override it when both sources name a node.
  if (result?.node_results && typeof result.node_results === 'object') {
    for (const [nodeId, raw] of Object.entries(result.node_results)) {
      if (!raw || typeof raw !== 'object') continue;
      const node = raw as Record<string, unknown>;
      const normalized = normalizeNodeStatus(node.status);
      if (!normalized) continue;
      const { skip_reason: _previousReason, ...previous } = nodeStatuses.get(nodeId) ?? { node_id: nodeId };
      nodeStatuses.set(nodeId, {
        ...previous, node_id: nodeId, ...normalized,
        ...(typeof node.error === 'string' ? { error: node.error } : {}),
      });
      const outputs = capNodeOutputs(node.outputs);
      if (outputs && Object.keys(outputs).length > 0) nodeOutputs[nodeId] = outputs;
    }
  }
  if (Array.isArray(runData.node_statuses) || nodeStatuses.size > 0) progress.node_statuses = [...nodeStatuses.values()];
  if (Object.keys(nodeOutputs).length > 0) progress.node_outputs = nodeOutputs;
  if (Array.isArray(runData.execution_plan)) {
    progress.execution_plan = [...new Set([...runData.execution_plan as string[], ...nodeStatuses.keys()])];
  } else if (nodeStatuses.size > 0) {
    progress.execution_plan = [...nodeStatuses.keys()];
  }
  updateRun(runId, progress);
  if (!result) return;
  const previews: Record<string, string> = {};
  for (const preview of (result.previews as Array<{ node_id?: string; path?: string }> | undefined) ?? []) {
    if (preview.node_id && preview.path) previews[preview.node_id] = preview.path;
  }
  const artifacts: Record<string, string> = {};
  for (const artifact of (result.artifacts as Array<{ node_id?: string; path?: string }> | undefined) ?? []) {
    if (artifact.node_id && artifact.path) artifacts[artifact.node_id] = artifact.path;
  }
  updateRun(runId, { previews, artifacts });
}

/**
 * Terminal queue events can overtake individual node events. The persisted
 * run is authoritative, including detailed node_results on servers whose
 * top-level progress snapshot is incomplete.
 */
export function reconcileRunSnapshot(runId: string, finalStatus: RunRecord['status'], timestamp: string): void {
  apiGet<Record<string, unknown>>(`/api/runs/${runId}`)
    .then(runData => {
      if (!runData) return;
      applyRunSnapshot(runId, runData, finalStatus, timestamp);
      runFeedback.onSnapshot(runId);
    })
    .catch(() => {
      /* Run details are best-effort; immediate terminal state remains valid. */
    });
}

const SWEPT: Record<RunOutcome, Pick<NodeStatus, 'status' | 'skip_reason'>> = {
  completed: { status: 'completed' },
  error: { status: 'error' },
  cancelled: { status: 'skipped', skip_reason: 'cancelled' },
  interrupted: { status: 'skipped', skip_reason: 'interrupted' },
  gone: { status: 'skipped' },
};

/**
 * No node stays `running` once its run has ended: it completed, failed, or was
 * stopped when the run was cancelled or the engine restarted.
 */
function sweepRunning(runId: string, outcome: RunOutcome, endedAt: string): void {
  const swept = SWEPT[outcome];
  setRuns(previous => previous.map(run => {
    if (run.run_id !== runId) return run;
    return {
      ...run,
      node_statuses: run.node_statuses.map(node => node.status === 'running'
        ? { ...node, ...swept, ended_at: node.ended_at ?? endedAt }
        : node),
    };
  }));
}

/**
 * The ended run's status in the editor's words, and how its nodes ended. A run
 * stopped by a restart stays among the cancelled runs in the list (it can be
 * retried like them), but its nodes say why they stopped.
 */
function runOutcome(serverStatus: unknown): { status: TerminalStatus; outcome: RunOutcome } | null {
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

function serverTime(seconds: unknown): string | undefined {
  return typeof seconds === 'number' && Number.isFinite(seconds) ? new Date(seconds * 1000).toISOString() : undefined;
}

/** Why the editor asks the server about a run it still shows as unfinished. */
type ReconcileReason = 'reconnect' | 'queue-cleared';

function isStored(runId: string): boolean {
  return getRuns().some(run => run.run_id === runId);
}

/**
 * Bring one run the editor still shows as unfinished up to what the server
 * says, and end its message the way the missed events would have. A run seen
 * only through its events has a message but no stored record; only its
 * message is ended.
 */
function reconcileRun(runId: string, reason: ReconcileReason): void {
  apiGet<Record<string, unknown>>(`/api/runs/${runId}`)
    .then(runData => {
      if (!runData) return;
      const ended = runOutcome(runData.status);
      if (!ended) {
        if (isStored(runId) && (runData.status === 'running' || runData.status === 'pending')) {
          applyRunSnapshot(runId, runData, runData.status);
        }
        return;
      }
      // Clearing the queue cancels the runs in it without an event of their
      // own. They leave the list and their messages end quietly, as in the
      // editor that cleared it.
      if (reason === 'queue-cleared' && runData.status === 'cancelled') {
        setRuns(previous => previous.filter(run => run.run_id !== runId));
        runFeedback.onCleared([runId]);
        return;
      }
      const endedAt = serverTime(runData.finished_at) ?? new Date().toISOString();
      if (isStored(runId)) {
        sweepRunning(runId, ended.outcome, endedAt);
        applyRunSnapshot(runId, runData, ended.status, endedAt);
      }
      // The run's own end event was missed: end its message as the socket
      // would have, then let the stored run name the failed node.
      const result = runData.result as Record<string, unknown> | undefined;
      if (ended.status === 'error' && typeof result?.error === 'string' && result.error) {
        runFeedback.onRunEvent('queue_error', { run_id: runId, error: result.error });
      } else {
        runFeedback.onRunEvent('queue_finish', { run_id: runId, status: runData.status });
      }
      runFeedback.onSnapshot(runId);
    })
    .catch(err => {
      // The server no longer knows the run (its history was cleared, or it is
      // another server now): close it without a message.
      if (!(err instanceof ApiError) || err.status !== 404) return;
      if (isStored(runId)) {
        const endedAt = new Date().toISOString();
        sweepRunning(runId, 'gone', endedAt);
        updateRun(runId, { status: 'cancelled', end_time: endedAt });
      }
      runFeedback.onCleared([runId]);
    });
}

/**
 * After the socket comes back, ask the server about every run the editor
 * still shows as pending or running, and every run whose message has not
 * ended: their end events may have been sent while the socket was down.
 */
export function reconcileActiveRuns(): void {
  const runIds = new Set(getRuns()
    .filter(run => isActiveRun(run) && run.options?.cloud !== true)
    .map(run => run.run_id));
  for (const runId of runFeedback.unfinishedRunIds()) runIds.add(runId);
  for (const runId of runIds) reconcileRun(runId, 'reconnect');
}

/**
 * The queue was cleared, by this editor or any other client. The server names
 * no runs, so ask about each run the editor still shows as waiting.
 */
function reconcileClearedQueue(): void {
  const runIds = new Set(getRuns()
    .filter(run => run.status === 'pending' && run.options?.cloud !== true)
    .map(run => run.run_id));
  for (const runId of runFeedback.unfinishedRunIds()) {
    if (runFeedback.phaseOf(runId) === 'queued') runIds.add(runId);
  }
  for (const runId of runIds) reconcileRun(runId, 'queue-cleared');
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

function setDownloadProgress(payload: Payload): void {
  // Rendered as a bar on the node itself. Cleared on completion so a
  // finished node does not keep a stale bar.
  const nodeId = String(payload.node_id);
  store.set(nodeDownloadProgressAtom, previous => {
    if (payload.done) {
      if (!(nodeId in previous)) return previous;
      const next = { ...previous };
      delete next[nodeId];
      return next;
    }
    return {
      ...previous,
      [nodeId]: {
        downloaded: Number(payload.downloaded_bytes) || 0,
        total: Number(payload.total_bytes) || 0,
        url: payload.url ? String(payload.url) : undefined,
      },
    };
  });
}

export function handleRunEvent(message: unknown, { t }: RunEventDeps): void {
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
        node_id: String(payload.node_id || 'engine'),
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
      if (runId && nodeId && path) updateRun(runId, { previews: { [nodeId]: path } });
      return;
    }
  }

  if (typeof type === 'string') runFeedback.onRunEvent(type, payload);

  const nodeEvent = NODE_EVENTS.get(type);
  const runId = String(payload.run_id || data.source || 'workflow');
  if (nodeEvent) {
    const nodeId = String(payload.node_id);
    const error = type === 'node_error' ? String(payload.error || t('console.actions.nodeErrorFallback')) : undefined;
    setNodeRunStatus(runId, nodeId, nodeEvent.status, error, nodeRunDetails(type, payload, timestamp));
    log({
      run_id: runId,
      node_id: nodeId,
      level: nodeEvent.level,
      // The node is named by the line itself, so the engine's "Execution
      // failed for <node id>: " prefix is left out, as in the stored run log.
      message: t(nodeEvent.key, error === undefined ? nodeEvent.params?.(payload) : { message: failureReason(error) }),
    });
    return;
  }

  switch (type) {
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
        run_id: runId, node_id: String(payload.node_id || 'engine'), level: 'warn',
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
      log({
        run_id: queuedRunId, node_id: 'queue', level: 'success',
        message: t('console.actions.queueRunFinishedLog', { status: workflowStatusLabel(t, payload.status) }),
      });
      const ended = runOutcome(payload.status) ?? { status: 'cancelled', outcome: 'cancelled' };
      updateRun(queuedRunId, { status: ended.status, end_time: timestamp });
      // A dropped or late node_complete must not leave the "active" highlight
      // on a node of a finished run.
      sweepRunning(queuedRunId, ended.outcome, timestamp);
      reconcileRunSnapshot(queuedRunId, ended.status, timestamp);
      return;
    }
    case 'queue_error': {
      log({
        run_id: queuedRunId, node_id: 'queue', level: 'error',
        message: t('console.actions.runErrorLog', { message: payload.error }),
      });
      updateRun(queuedRunId, { status: 'error', end_time: timestamp });
      sweepRunning(queuedRunId, 'error', timestamp);
      // The sweep is a fallback until the persisted run restores completed
      // upstream nodes and the exact failed node.
      reconcileRunSnapshot(queuedRunId, 'error', timestamp);
      return;
    }
    case 'queue_interrupt':
      log({ run_id: queuedRunId, node_id: 'queue', level: 'warn', message: t('console.actions.runInterruptedLog') });
      updateRun(queuedRunId, { status: 'cancelled', end_time: timestamp });
      return;
    case 'queue_clear':
      reconcileClearedQueue();
      return;
  }
}

/** Feed backend events into the stores until the returned function is called. */
export function bindRunEvents(
  t: TFunction,
  subscribe: (handler: (message: unknown) => void) => () => void = onEvent,
): () => void {
  const offEvents = subscribe(message => handleRunEvent(message, { t }));
  const offStatus = onStatus(({ status, reconnected }) => {
    if (status === 'open' && reconnected) reconcileActiveRuns();
  });
  return () => {
    offEvents();
    offStatus();
  };
}
