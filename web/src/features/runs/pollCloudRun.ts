import type { TFunction } from 'i18next';
import type { RunOutputs, RunSnapshot } from '@bionodulo/contract';
import {
  call as callWebsite,
  CloudRunPollingError,
  getCloudOutputPreview,
  getCloudRunForPolling,
} from '../../api/website';
import type { LogEntry, RunRecord } from '../../types';
import { cloudExecutedGraphOutput, parseCloudPreviewGraph } from '../../utils/cloudPreview';
import {
  buildCloudNodeStatuses,
  deriveCloudNodeStatuses,
  isTerminalCloudStatus,
  mapCloudRunStatus,
  nodeIdFromTag,
  stripNodeTag,
} from '../../utils/cloudRunStatus';
import { CLOUD_RUN_POLL_HIDDEN_MS, CLOUD_RUN_POLL_VISIBLE_MS, startVisibilityAwarePolling } from '../../utils/pollingPolicy';
import { runFeedback } from '../runFeedback/runFeedback';
import { isOwnRunId } from './runOwnership';

export type CloudRunPollContext = Partial<Pick<RunRecord, 'workflow_id' | 'workflow_name' | 'execution_plan' | 'start_time'>>;

/** How long a 429 without a usable Retry-After pauses the polling of a run: the website counts requests per minute. */
export const RATE_LIMITED_WAIT_MS = 60_000;

export interface CloudRunPollerDeps {
  /** Stop functions of the active pollers, keyed by run id. */
  cloudRunPollers: { current: Map<string, () => void> };
  /** Bumped when the cloud scope changes; responses from an older generation are dropped. */
  cloudRunPollGeneration: { current: number };
  setLogs: (update: (previous: LogEntry[]) => LogEntry[]) => void;
  updateRun: (runId: string, patch: Partial<RunRecord>) => void;
  addLog: (entry: LogEntry) => void;
  t: TFunction;
  teamId: string | undefined;
}

/** First line of a stored cloud run log whose head the website dropped to keep it within its cap. */
export const LOG_TRUNCATION_LINE = '[earlier log lines truncated]';

/** How much of the end of the received log is kept to find where a re-sent whole log continues. */
export const LOG_OVERLAP_CHARS = 2_000;

export interface CloudLogFollower {
  /** The `logsFrom` of the next request: the stored length received so far. */
  readonly offset: number;
  /** The text an answer adds to what was received before; '' when it adds nothing. */
  take(snapshot: Pick<RunSnapshot, 'logs' | 'logsLength' | 'logsReset'>): string;
}

/**
 * The text after the part of the received end that a capped, re-sent whole log
 * still holds, or null when none of it survived.
 *
 * When just under a whole stored window went by, the head the website dropped
 * cuts into the received end: the window then starts, right after its
 * truncation line, with the lines of that end that survived. The website cuts
 * at a line boundary and joins a batch with a newline, so the surviving part is
 * a suffix of `tail` that starts after one of its newlines and is followed by a
 * newline or by nothing. The longest such suffix is the one taken.
 */
function survivingEnd(tail: string, logs: string): string | null {
  const head = `${LOG_TRUNCATION_LINE}\n`;
  if (!tail || !logs.startsWith(head)) return null;
  const body = logs.slice(head.length);
  for (let newline = tail.indexOf('\n'); newline >= 0; newline = tail.indexOf('\n', newline + 1)) {
    const suffix = tail.slice(newline + 1);
    if (!suffix || !body.startsWith(suffix)) continue;
    const rest = body.slice(suffix.length);
    if (rest === '' || rest.startsWith('\n')) return rest;
  }
  return null;
}

/**
 * Follows the stored log of one cloud run across polls.
 *
 * An answer with `logsLength` carries the text after `logsFrom`, or with
 * `logsReset` the whole stored text. A capped log is re-sent whole on every
 * poll while its head moves on, so the new part is found by the last
 * occurrence of the end received before. An answer without `logsLength`
 * comes from a website that sends the whole log every time: what lies past
 * the length received so far is new.
 */
export function createCloudLogFollower(): CloudLogFollower {
  let offset = 0;
  // The end of the stored text as the website holds it, not as the console shows it.
  let tail = '';
  return {
    get offset() { return offset; },
    take({ logs, logsLength, logsReset }) {
      if (typeof logs !== 'string') return '';
      let fresh: string;
      if (typeof logsLength !== 'number') {
        if (logs.length <= offset) return '';
        fresh = logs.slice(offset);
        offset = logs.length;
        tail = logs.slice(-LOG_OVERLAP_CHARS);
      } else if (!logsReset) {
        fresh = logs;
        offset = logsLength;
        tail = (tail + logs).slice(-LOG_OVERLAP_CHARS);
      } else {
        const at = tail ? logs.lastIndexOf(tail) : -1;
        const survived = at < 0 ? survivingEnd(tail, logs) : null;
        if (at >= 0) fresh = logs.slice(at + tail.length);
        else if (survived !== null) fresh = survived;
        // More than a whole stored window went by, or nothing was received yet.
        else if (!tail || logs.startsWith(`${LOG_TRUNCATION_LINE}\n`)) fresh = logs;
        else fresh = `${LOG_TRUNCATION_LINE}\n${logs}`;
        offset = logsLength;
        tail = logs.slice(-LOG_OVERLAP_CHARS);
      }
      return fresh;
    },
  };
}

/**
 * Tell the run messages how a cloud run ended, as the event socket does for a
 * local run: one toast that only moves forward. A run already over when it was
 * first polled (a finished run whose results are fetched, a workflow loaded
 * from an old run) is not news unless this editor submitted it. The end of a
 * run someone else started (a teammate's run restored with the team's run
 * list) reaches the run messages too, which keep it to the Runs panel.
 */
function reportCloudRunEnd(runId: string, status: string, errorMessage: string | null, sawActive: boolean): void {
  if (!sawActive && runFeedback.phaseOf(runId) === undefined) return;
  if (status === 'completed' || status === 'cancelled') {
    runFeedback.onRunEvent('queue_finish', { run_id: runId, status });
  } else {
    runFeedback.onRunEvent('queue_error', { run_id: runId, error: errorMessage ?? '' });
  }
}

/**
 * Cloud runs execute on the website's workers and report back to the website
 * DB. Poll the run snapshot and stream newly-appended log lines into the editor
 * console so the user sees dependency install and node progress without leaving
 * the editor.
 */
export function createCloudRunPoller({
  cloudRunPollers, cloudRunPollGeneration, setLogs, updateRun, addLog, t, teamId,
}: CloudRunPollerDeps) {
  return (runId: string, context: CloudRunPollContext = {}) => {
    if (!runId || cloudRunPollers.current.has(runId)) return;
    // The worker's lines are read again from the start of the snapshot. The
    // editor's own lines about the run (its submission and dashboard link) stay.
    setLogs(previous => previous.filter(entry => entry.run_id !== runId || entry.node_id === 'engine'));
    const generation = cloudRunPollGeneration.current;
    let workflowId = context.workflow_id;
    let observedStatuses = deriveCloudNodeStatuses('');
    const lineRe = /^\[.*?\]\s+(\w+):\s+([\s\S]*)$/;
    const log = createCloudLogFollower();
    let sawLogText = false;
    let announcedStreaming = false;
    let stopped = false;
    let stopPolling: (() => void) | null = null;
    const pollingController = new AbortController();
    // Empty logs only establish that no worker progress was received. They
    // cannot prove a VM is provisioning or that a stalled run has failed.
    let submittedAt = context.start_time ? Date.parse(context.start_time) || Date.now() : Date.now();
    let announcedProvisioning = false;
    let lastHeartbeatAt = 0;
    let consecutiveFailures = 0;
    let unavailableAnnounced = false;
    let startupDelayAnnounced = false;
    let lastSuccessfulCheckAt: string | undefined;
    // While the website's rate limit asks to wait, ticks ask nothing.
    let rateLimitedUntil = 0;
    // The run was seen queued or running, so its end happens while the editor watches.
    let sawActive = false;
    const formatElapsed = () => {
      const seconds = Math.max(0, Math.round((Date.now() - submittedAt) / 1000));
      return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    };
    const lifecycleLog = (message: string, level: 'info' | 'warn' = 'info') => {
      addLog({
        run_id: runId,
        node_id: 'cloud',
        level,
        message,
        timestamp: new Date().toISOString(),
      });
    };
    const tick = async () => {
      if (stopped || Date.now() < rateLimitedUntil) return;
      let snap: Awaited<ReturnType<typeof getCloudRunForPolling>>;
      try {
        snap = await getCloudRunForPolling(runId, pollingController.signal, log.offset);
      } catch (error) {
        if (stopped || generation !== cloudRunPollGeneration.current) return;
        // Too many requests from this address says nothing about the run.
        if (error instanceof CloudRunPollingError && error.status === 429) {
          rateLimitedUntil = Date.now() + (error.retryAfterMs ?? RATE_LIMITED_WAIT_MS);
          return;
        }
        consecutiveFailures += 1;
        if (consecutiveFailures >= 3) {
          const message = t('console.actions.cloudStatusUnavailable');
          updateRun(runId, { cloud_monitoring_warning: {
            kind: 'updates-unavailable', message, last_successful_check_at: lastSuccessfulCheckAt,
          } });
          if (!unavailableAnnounced) lifecycleLog(message, 'warn');
          unavailableAnnounced = true;
        }
        return;
      }
      if (stopped || generation !== cloudRunPollGeneration.current) return;
      if (snap) {
        const recovered = unavailableAnnounced;
        consecutiveFailures = 0;
        unavailableAnnounced = false;
        lastSuccessfulCheckAt = new Date().toISOString();
        const serverCreatedAt = snap.createdAt ? Date.parse(snap.createdAt) : NaN;
        if (Number.isFinite(serverCreatedAt)) submittedAt = serverCreatedAt;
        // The workflow the run was started from names it: a desktop's Run on
        // Cloud runs a cloud copy of the open tab, whose row id is not the tab's.
        workflowId = workflowId || snap.workflowId || undefined;
        const fresh = log.take(snap);
        // Once the log is followed only new text arrives, so whether any worker
        // progress was received is remembered rather than read off this answer.
        sawLogText ||= fresh.trim().length > 0;
        const hasLogs = sawLogText;
        const delayedStartup = snap.status === 'queued' && !hasLogs && Date.now() - submittedAt >= 10 * 60_000;
        if (recovered) lifecycleLog(t('console.actions.cloudStatusRecovered', {
          status: snap.status,
        }));
        if (delayedStartup) {
          const message = t('console.actions.cloudStartupDelayed');
          updateRun(runId, { cloud_monitoring_warning: {
            kind: 'startup-delayed', message, last_successful_check_at: lastSuccessfulCheckAt,
          } });
          if (!startupDelayAnnounced) lifecycleLog(message, 'warn');
          startupDelayAnnounced = true;
        } else {
          updateRun(runId, { cloud_monitoring_warning: undefined });
        }
        if (!hasLogs && !isTerminalCloudStatus(snap.status) && !delayedStartup) {
          if (!announcedProvisioning) {
            announcedProvisioning = true;
            lastHeartbeatAt = Date.now();
            lifecycleLog(t('console.actions.cloudRunAwaitingProgress'));
          } else if (Date.now() - lastHeartbeatAt >= 30_000) {
            lastHeartbeatAt = Date.now();
            lifecycleLog(t('console.actions.cloudRunAwaitingProgressWait', {
              elapsed: formatElapsed(),
            }));
          }
        }
        if (fresh) {
          if (!announcedStreaming) {
            announcedStreaming = true;
            lifecycleLog(t('console.actions.cloudRunStreaming'));
          }
          for (const raw of fresh.split('\n')) {
            const line = raw.trim();
            if (!line) continue;
            const m = lineRe.exec(line);
            const lvl = (m?.[1] || 'INFO').toUpperCase();
            const body = m ? m[2] : line;
            const taggedNode = nodeIdFromTag(body);
            addLog({
              run_id: runId,
              node_id: taggedNode || 'cloud',
              level: lvl === 'ERROR' ? 'error' : lvl === 'WARN' || lvl === 'WARNING' ? 'warn' : 'info',
              message: stripNodeTag(body),
              timestamp: new Date().toISOString(),
            });
          }
        }
        // Drive the runs drawer + canvas node coloring from the log lines (the
        // only durable per-node record the snapshot carries), folded in as they arrive.
        const mappedStatus = mapCloudRunStatus(snap.status);
        const derived = deriveCloudNodeStatuses(fresh, observedStatuses);
        observedStatuses = derived;
        const immutableContext = snap.workflowContext ?? null;
        const executionPlan = immutableContext?.executionNodeIds ?? [...derived.keys()];
        updateRun(runId, {
          status: mappedStatus,
          execution_plan: executionPlan,
          cloud_workflow_context: immutableContext,
          node_statuses: buildCloudNodeStatuses(
            executionPlan,
            derived,
            mappedStatus,
            snap.errorMessage,
            immutableContext?.executionNodeIds !== null && immutableContext?.executionNodeIds !== undefined,
          ),
          error: snap.errorMessage || undefined,
          ...(workflowId ? { workflow_id: workflowId } : {}),
          ...(immutableContext?.workflowName || context.workflow_name
            ? { workflow_name: immutableContext?.workflowName || context.workflow_name } : {}),
          ...(isTerminalCloudStatus(snap.status) ? { end_time: snap.completedAt || new Date().toISOString() } : {}),
          ...(snap.creditsUsed !== null ? { credits_used: snap.creditsUsed } : {}),
          ...(snap.durationMs !== null ? { duration_ms: snap.durationMs } : {}),
        });
        if (!isTerminalCloudStatus(snap.status)) {
          sawActive = true;
          // An own run the run messages do not know yet (restored after a
          // reload) is announced as a local run's queue_submit event would.
          if (runFeedback.phaseOf(runId) === undefined && isOwnRunId(runId)) {
            runFeedback.onRunEvent('queue_submit', { run_id: runId });
          }
          // Only an own run has a progress message to move on.
          if (snap.status === 'running' && runFeedback.phaseOf(runId) !== undefined) {
            runFeedback.onRunEvent('queue_start', { run_id: runId, started_at: context.start_time });
          }
        }
        if (isTerminalCloudStatus(snap.status)) {
          stopped = true;
          stopPolling?.();
          cloudRunPollers.current.delete(runId);
          if (snap.status === 'completed') {
            try {
              const result = await callWebsite<RunOutputs>(`/runs/${encodeURIComponent(runId)}/outputs`);
              if (generation !== cloudRunPollGeneration.current) return;
              updateRun(runId, { cloud_outputs: result.outputs });
              // The executed ROCrate workflow is immutable committed evidence;
              // today's saved workflow cannot establish historical sink edges.
              const graphOutput = teamId
                ? cloudExecutedGraphOutput(result.outputs, teamId, runId, executionPlan) : undefined;
              if (graphOutput && teamId) {
                try {
                  const graphBytes = await getCloudOutputPreview(runId, graphOutput.key, new AbortController().signal, teamId);
                  const graph = parseCloudPreviewGraph(JSON.parse(await graphBytes.text()));
                  if (generation === cloudRunPollGeneration.current && graph) updateRun(runId, { cloud_preview_graph: graph });
                } catch { /* producer outputs remain available without a sink map */ }
              }
            } catch (error) {
              addLog({ run_id: runId, node_id: 'cloud', level: 'warn', message: t('console.actions.cloudOutputsUnverified'),
                detail: error instanceof Error ? error.message : String(error), timestamp: new Date().toISOString() });
            }
          }
          // Put the failure reason IN the message line. A bare "Cloud run
          // failed." with the cause tucked into the collapsible detail read
          // as informationless ("Cloud run Failed, theres not much info"),
          // and a run can die before its first log line (e.g. the worker's
          // release-attestation refusal), leaving nothing else to show.
          const failureMessage = snap.errorMessage
            ? t('console.actions.cloudRunEndedWithError', { status: snap.status, error: snap.errorMessage })
            : t('console.actions.cloudRunEnded', { status: snap.status });
          addLog({
            run_id: runId,
            node_id: 'cloud',
            level: snap.status === 'completed' ? 'info' : 'error',
            message: snap.status === 'completed'
              ? t('console.actions.cloudRunCompleted')
              : failureMessage,
            detail: snap.errorMessage || undefined,
            timestamp: new Date().toISOString(),
          });
          reportCloudRunEnd(runId, snap.status, snap.errorMessage, sawActive);
          return;
        }
      }
    };
    cloudRunPollers.current.set(runId, () => { stopped = true; pollingController.abort(); stopPolling?.(); });
    stopPolling = startVisibilityAwarePolling(
      tick,
      CLOUD_RUN_POLL_VISIBLE_MS,
      CLOUD_RUN_POLL_HIDDEN_MS,
    );
  };
}
