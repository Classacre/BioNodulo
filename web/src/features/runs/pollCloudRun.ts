import type { TFunction } from 'i18next';
import type { RunOutputs, RunSnapshot } from '@bionodulo/contract';
import {
  call as callWebsite,
  CloudRunPollingError,
  type CloudRunSnapshot,
  getCloudOutputPreview,
  getCloudRunForPolling,
} from '../../api/website';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { getRuns } from '../../state/runs';
import type { LogEntry, RunRecord, RunStartup } from '../../types';
import { cloudExecutedGraphOutput, parseCloudPreviewGraph } from '../../utils/cloudPreview';
import { isTerminalCloudStatus, mapCloudRunStatus } from '../../utils/cloudRunStatus';
import { CLOUD_RUN_POLL_HIDDEN_MS, CLOUD_RUN_POLL_VISIBLE_MS, startVisibilityAwarePolling } from '../../utils/pollingPolicy';
import { createRunLedger, settleOpenSteps } from '../cloudRuns/cloudRunEvents';
import { runFeedback } from '../runFeedback/runFeedback';
import { handleRunEvent } from './bindRunEvents';
import { buildCloudNodeStatuses, deriveCloudNodeStatuses, nodeIdFromTag, stripNodeTag } from './cloudLogSteps';
import { takeExecutedWorkflow } from './previewRecords';
import { isOwnRunId } from './runOwnership';
import { presentStep, readStartup, showStepInMessage, STARTUP_LINE_PREFIX, withStartupLines } from './runStartup';
import '../../i18n/locales/en-surfaces/console';

export type CloudRunPollContext = Partial<Pick<RunRecord, 'workflow_id' | 'workflow_name' | 'execution_plan' | 'start_time'>>;

/** How often in a row a 503 that names a wait is waited out before it counts as a failed check. */
export const UNAVAILABLE_WAITS = 3;
/** How long a 429 without a usable Retry-After pauses the polling of a run: the website counts requests per minute. */
export const RATE_LIMITED_WAIT_MS = 60_000;
/**
 * How many runs are followed at the full pace at once; with more runs each is
 * polled less often. A poll asks the website twice, and all windows behind one
 * address share the 300 reads of runs and their events it allows a minute,
 * which are counted apart from the editor's saves.
 */
export const RUNS_AT_FULL_PACE = 5;

/** The workflow as the run executed it, from its results. A chat that shows the editor carries no bytes, so there it comes as text. */
async function executedWorkflow(runId: string, key: string, teamId: string): Promise<unknown> {
  const { signal } = new AbortController();
  if (!getMcpRuntime()) return JSON.parse(await (await getCloudOutputPreview(runId, key, signal, teamId)).text());
  const { CLOUD_START_MAX_BYTES, readCloudStart } = await import('../cloudRuns/readCloudStart');
  const start = await readCloudStart(runId, key, CLOUD_START_MAX_BYTES, signal);
  return start?.kind === 'text' && !start.cut ? JSON.parse(start.text) : null;
}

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

/** How often a poll may fail to read the rest of an ended run's events before the run is closed without them. */
const LAST_EVENTS_ATTEMPTS = 3;
/** Polls a step's line may be in the log text before its event is in the event log: a worker sends its lines first. */
const POLLS_WITHOUT_STEP_EVENTS = 2;

const LOG_LINE = /^\[.*?\]\s+(\w+):\s+([\s\S]*)$/;
/** The worker's first line about the workflow itself; what precedes it is about the machine and the tools it installs. */
const STEPS_BEGIN = /^run started \(\d+ nodes?\)$/;

/**
 * Cloud runs execute on the website's workers and report back to the website
 * DB. A run is followed by polling its state and its event log, whose step
 * transitions and log lines go through the reducer of a local run's events.
 *
 * Until the event log holds a step, new text of the run's stored log is shown
 * as well: it alone tells what the worker does before the first step (the
 * tools it installs). What it said of the steps is taken back once the
 * events do. How far the machine is before that, each answer names step by step
 * (`startup`, read in runStartup.tsx). Where no step event comes, because the worker is older than
 * they are or the website does not answer its event log, the steps are
 * read from the log text to the end (deriveCloudNodeStatuses).
 *
 * After the first step event the text is not followed any more, and what the
 * worker writes only there is not shown: its heartbeat ("still running", with
 * the memory in use), the final checkpoint, the upload and check of the
 * outputs and the cleanup, and the installation of an attempt relaunched after
 * a preemption. It has to post such a line as a `log` event to have it shown.
 */
export function createCloudRunPoller({
  cloudRunPollers, cloudRunPollGeneration, setLogs, updateRun, addLog, t, teamId,
}: CloudRunPollerDeps) {
  return (runId: string, context: CloudRunPollContext = {}) => {
    if (!runId || cloudRunPollers.current.has(runId)) return;
    // The worker's lines are read again from the start. The editor's own lines
    // about the run (its submission and dashboard link) stay.
    setLogs(previous => previous.filter(entry => entry.run_id !== runId || entry.node_id === 'engine'));
    const generation = cloudRunPollGeneration.current;
    let workflowId = context.workflow_id;
    const ledger = createRunLedger(runId);
    // Where the steps are read from: the event log, the log text, or not known yet.
    let source: 'undecided' | 'events' | 'text' = 'undecided';
    let sawStepText = false;
    let pollsWithStepText = 0;
    let lastEventsFailures = 0;
    let planRecorded = false;
    let observedStatuses = deriveCloudNodeStatuses('');
    const log = createCloudLogFollower();
    // The log text was asked for before, so what follows its offset is new since then.
    let logRead = false;
    // Lines shown from the log text that the event log repeats.
    let stepLines = new Set<LogEntry>();
    let stepsBegun = false;
    let sawProgress = false;
    // The steps of the run's start, and those the console has.
    let startup: RunStartup | undefined;
    const shownSteps = new Set<string>();
    let hideStepMessage: (() => void) | undefined;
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
    // While the website asks to wait, ticks ask nothing.
    let askNothingUntil = 0;
    let unavailableWaits = 0;
    let lastPolledAt = 0;
    // The run was seen queued or running, so its end happens while the editor watches.
    let sawActive = false;
    const retired = () => stopped || generation !== cloudRunPollGeneration.current;
    const formatElapsed = () => {
      const seconds = Math.max(0, Math.round((Date.now() - submittedAt) / 1000));
      return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    };
    // The editor's own lines stand between steps and events that have the
    // website's time, so they get that too, however this computer's clock is set.
    const websiteTime = () => new Date(Date.now() - (startup?.clockAhead ?? 0)).toISOString();
    const lifecycleLog = (message: string, level: 'info' | 'warn' = 'info') => {
      addLog({
        run_id: runId,
        node_id: 'cloud',
        level,
        message,
        timestamp: websiteTime(),
      });
    };
    /**
     * Too many requests from this address say nothing about the run: ask again
     * when the website allows it. Nor does a 503 that names a wait, as when a
     * sign-in could not be checked in time; one that goes on is a failed check.
     */
    const waitsOut = (error: unknown): boolean => {
      if (!(error instanceof CloudRunPollingError)) return false;
      if (error.status === 503 && error.retryAfterMs !== undefined) {
        askNothingUntil = Date.now() + Math.min(error.retryAfterMs, RATE_LIMITED_WAIT_MS);
        unavailableWaits += 1;
        return unavailableWaits <= UNAVAILABLE_WAITS;
      }
      if (error.status !== 429) return false;
      askNothingUntil = Date.now() + (error.retryAfterMs ?? RATE_LIMITED_WAIT_MS);
      return true;
    };
    const recordFailedCheck = () => {
      consecutiveFailures += 1;
      if (consecutiveFailures < 3) return;
      const message = t('console.actions.cloudStatusUnavailable');
      updateRun(runId, { cloud_monitoring_warning: {
        kind: 'updates-unavailable', message, last_successful_check_at: lastSuccessfulCheckAt,
      } });
      if (!unavailableAnnounced) lifecycleLog(message, 'warn');
      unavailableAnnounced = true;
    };
    const followEvents = () => {
      source = 'events';
      const repeated = stepLines;
      stepLines = new Set();
      if (repeated.size > 0) setLogs(previous => previous.filter(entry => !repeated.has(entry)));
    };
    const showLogText = (text: string) => {
      for (const raw of text.split('\n')) {
        const line = raw.trim();
        if (!line) continue;
        const m = LOG_LINE.exec(line);
        const lvl = (m?.[1] || 'INFO').toUpperCase();
        const body = m ? m[2] : line;
        // The step says it, with its own time and in the person's language.
        if (startup && body.startsWith(STARTUP_LINE_PREFIX)) continue;
        const taggedNode = nodeIdFromTag(body);
        const entry: LogEntry = {
          run_id: runId,
          node_id: taggedNode || 'cloud',
          level: lvl === 'ERROR' ? 'error' : lvl === 'WARN' || lvl === 'WARNING' ? 'warn' : 'info',
          message: stripNodeTag(body),
          timestamp: websiteTime(),
        };
        sawStepText ||= taggedNode !== null;
        stepsBegun ||= sawStepText || STEPS_BEGIN.test(body);
        if (stepsBegun && source === 'events') return;
        if (stepsBegun && source === 'undecided') stepLines.add(entry);
        addLog(entry);
      }
    };
    /**
     * Tell the run list, the console and the run messages how the run ended,
     * as the event socket does for a local run: one message that only moves
     * forward. The end of a run someone else started (a teammate's run
     * restored with the team's run list) reaches the run messages too, which
     * keep it to the Runs panel.
     */
    const reportEnd = (snap: RunSnapshot, endedAt: string, quiet: boolean) => {
      const failed = snap.status === 'failed' || snap.status === 'interrupted';
      handleRunEvent(failed && snap.errorMessage
        ? { type: 'queue_error', data: { run_id: runId, error: snap.errorMessage, timestamp: endedAt } }
        : { type: 'queue_finish', data: { run_id: runId, status: failed ? 'failed' : snap.status, timestamp: endedAt } },
      { t, quiet });
    };
    const tick = async () => {
      if (stopped || Date.now() < askNothingUntil) return;
      const pace = cloudRunPollers.current.size / RUNS_AT_FULL_PACE;
      if (pace > 1 && Date.now() - lastPolledAt < CLOUD_RUN_POLL_VISIBLE_MS * pace) return;
      lastPolledAt = Date.now();
      let snap: CloudRunSnapshot;
      let eventsRead = true;
      let logs: number | 'none' = log.offset;
      try {
        if (source === 'undecided') {
          try {
            await ledger.read(pollingController.signal);
          } catch (error) {
            // Without its events the run is followed by its log text.
            if (retired() || waitsOut(error)) return;
          }
          if (retired()) return;
          if (ledger.followsSteps) followEvents();
          else if (sawStepText && ++pollsWithStepText >= POLLS_WITHOUT_STEP_EVENTS) {
            source = 'text';
            stepLines.clear();
          }
        }
        // Once more after the first step event, for the end of what preceded the
        // steps; never for a run that was past them when it was first followed.
        if (source === 'events' && (stepsBegun || !logRead)) logs = 'none';
        snap = await getCloudRunForPolling(runId, pollingController.signal, logs);
      } catch (error) {
        if (retired() || waitsOut(error)) return;
        recordFailedCheck();
        return;
      }
      if (retired()) return;
      const ended = isTerminalCloudStatus(snap.status);
      // The state first, then the events: once the run has ended nothing is
      // added to its event log, so this reads the last of them.
      if (source === 'events' || (source === 'undecided' && ended)) {
        try {
          eventsRead = await ledger.read(pollingController.signal);
          lastEventsFailures = 0;
        } catch (error) {
          if (retired()) return;
          waitsOut(error);
          lastEventsFailures += 1;
          // A run followed by its log text needs none of them.
          eventsRead = !ledger.followsSteps || lastEventsFailures >= LAST_EVENTS_ATTEMPTS;
        }
        if (retired()) return;
        if (source === 'undecided' && ledger.followsSteps) followEvents();
      }
      const recovered = unavailableAnnounced;
      consecutiveFailures = 0;
      unavailableWaits = 0;
      unavailableAnnounced = false;
      lastSuccessfulCheckAt = new Date().toISOString();
      const serverCreatedAt = snap.createdAt ? Date.parse(snap.createdAt) : NaN;
      if (Number.isFinite(serverCreatedAt)) submittedAt = serverCreatedAt;
      // The workflow the run was started from names it: a desktop's Run on
      // Cloud runs a cloud copy of the open tab, whose row id is not the tab's.
      workflowId = workflowId || snap.workflowId || undefined;
      const fresh = logs === 'none' ? '' : log.take(snap);
      logRead ||= logs !== 'none';
      startup = readStartup(snap.startup) ?? startup;
      const mappedStatus = mapCloudRunStatus(snap.status);
      const waitsForMachine = presentStep({ status: mappedStatus, startup }) !== undefined;
      if (waitsForMachine) hideStepMessage ??= showStepInMessage(runId);
      else {
        hideStepMessage?.();
        hideStepMessage = undefined;
      }
      // Only new text and events arrive, so whether any worker progress was
      // received is remembered rather than read off this answer.
      sawProgress ||= source === 'events' || fresh.trim().length > 0;
      const delayedStartup = snap.status === 'queued' && Date.now() - submittedAt >= 10 * 60_000;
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
      if (!sawProgress && !startup && !ended && !delayedStartup) {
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
      // Text can come while the run waits: the website's own lines, or those of its
      // machine. Nor is a run up that goes on and has no machine for it yet.
      if (sawProgress && !announcedStreaming && snap.status === 'running' && !waitsForMachine) {
        announcedStreaming = true;
        lifecycleLog(t('console.actions.cloudRunStreaming'));
      }
      if (fresh) showLogText(fresh);
      if (source === 'events') stepsBegun = true;

      const immutableContext = snap.workflowContext ?? null;
      const submittedPlan = immutableContext?.executionNodeIds ?? null;
      const endedAt = snap.completedAt || new Date().toISOString();
      // A run that was over when it was first polled (a finished run whose
      // results are fetched, a workflow loaded from an old run) is not news
      // unless this editor submitted it.
      const quiet = ended && !sawActive && runFeedback.phaseOf(runId) === undefined;
      // The rest of the events of an ended run come with the next poll; until
      // then it is not said to have ended.
      const waitsForEvents = ended && !eventsRead;
      if (!waitsForEvents) {
        updateRun(runId, {
          status: mappedStatus,
          error: snap.errorMessage || undefined,
          ...(startup ? { startup } : {}),
          ...(workflowId ? { workflow_id: workflowId } : {}),
          ...(immutableContext?.workflowName || context.workflow_name
            ? { workflow_name: immutableContext?.workflowName || context.workflow_name } : {}),
          ...(ended ? { end_time: endedAt } : {}),
          ...(snap.creditsUsed !== null ? { credits_used: snap.creditsUsed } : {}),
          ...(snap.durationMs !== null ? { duration_ms: snap.durationMs } : {}),
        });
      }
      if (!ended) {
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

      let executionPlan: string[];
      if (source === 'events') {
        // The plan was fixed when the run was submitted; recording it again
        // would drop the steps the events added to it.
        if (!planRecorded) {
          planRecorded = true;
          updateRun(runId, { cloud_workflow_context: immutableContext, ...(submittedPlan ? { execution_plan: submittedPlan } : {}) });
        }
        ledger.feed(t, quiet);
        if (waitsForEvents) return;
        if (ended) settleOpenSteps(runId, mappedStatus, submittedPlan ?? [], endedAt, snap.errorMessage);
        const steps = getRuns().find(run => run.run_id === runId)?.node_statuses.map(node => node.node_id) ?? [];
        if (!submittedPlan) updateRun(runId, { execution_plan: steps });
        executionPlan = submittedPlan ?? steps;
      } else {
        observedStatuses = deriveCloudNodeStatuses(fresh, observedStatuses);
        executionPlan = submittedPlan ?? [...observedStatuses.keys()];
        updateRun(runId, {
          execution_plan: executionPlan,
          cloud_workflow_context: immutableContext,
          node_statuses: buildCloudNodeStatuses(executionPlan, observedStatuses, mappedStatus, snap.errorMessage, submittedPlan !== null),
        });
      }
      const newSteps = startup?.steps.filter(step => !shownSteps.has(JSON.stringify(step))) ?? [];
      if (newSteps.length > 0) {
        for (const step of newSteps) shownSteps.add(JSON.stringify(step));
        setLogs(previous => withStartupLines(previous, runId, newSteps, i18n.t, i18n.language));
      }
      if (!ended) return;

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
          // The desktop app names no team: it is the one the results are stored for.
          const team = teamId ?? result.outputs[0]?.key.split('/')[0];
          const graphOutput = team
            ? cloudExecutedGraphOutput(result.outputs, team, runId, executionPlan) : undefined;
          if (graphOutput && team) {
            try {
              const executed = await executedWorkflow(runId, graphOutput.key, team);
              const graph = parseCloudPreviewGraph(executed);
              if (generation === cloudRunPollGeneration.current && graph) {
                updateRun(runId, { cloud_preview_graph: graph });
                void takeExecutedWorkflow(runId, executed);
              }
            } catch { /* producer outputs remain available without a sink map */ }
          }
        } catch (error) {
          addLog({ run_id: runId, node_id: 'cloud', level: 'warn', message: t('console.actions.cloudOutputsUnverified'),
            detail: error instanceof Error ? error.message : String(error), timestamp: new Date().toISOString() });
        }
      }
      reportEnd(snap, endedAt, quiet);
    };
    cloudRunPollers.current.set(runId, () => { stopped = true; pollingController.abort(); hideStepMessage?.(); stopPolling?.(); });
    stopPolling = startVisibilityAwarePolling(
      tick,
      CLOUD_RUN_POLL_VISIBLE_MS,
      CLOUD_RUN_POLL_HIDDEN_MS,
    );
  };
}
