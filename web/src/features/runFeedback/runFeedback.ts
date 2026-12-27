// One message per run. The submit response and the event socket both report
// on a run and can arrive in either order; this keeps one record per run that
// only moves forward (queued, running, then finished, failed, cancelled or
// stopped by a restart of the engine) and
// one toast per run, updated in place. A late "queued" can therefore never
// replace a failure.
//
// Nothing is shown at submit. A run still going after 1.5 s gets a progress
// toast; the end of the run replaces it with the outcome. A failure stays until
// it is dismissed.
//
// Only this person's own runs get messages. Someone else's run (a teammate's
// cloud run, a run the MCP host or another client started on the engine) is
// followed all the same, so a submit response that names it own after it has
// ended still shows its outcome.

import type { TFunction } from 'i18next';
import i18n from '../../i18n';
import {
  dismissNotification,
  getNotificationsSnapshot,
  notify,
  updateNotification,
  type NotificationOptions,
} from '../../state/notifications';
import { getRuns, isActiveRun } from '../../state/runs';
import type { RunRecord } from '../../types';
import { formatDuration } from '../../utils/runTime';
import { isOwnRunId } from '../runs/runOwnership';
import { failureReason, firstLine, subgraphPathOf } from './runResults';

/** `interrupted`: the engine stopped the run because it restarted. */
export type RunPhase = 'queued' | 'running' | 'finished' | 'failed' | 'cancelled' | 'interrupted';

const PHASE_RANK: Record<RunPhase, number> = {
  queued: 0, running: 1, finished: 2, failed: 2, cancelled: 2, interrupted: 2,
};

export function isTerminalPhase(phase: RunPhase): boolean {
  return PHASE_RANK[phase] === 2;
}

/** How long a run may take before it gets a progress toast. */
export const PROGRESS_DELAY_MS = 1500;
/** How long a finished run's toast stays. Failures stay until dismissed. */
export const FINISHED_TOAST_MS = 4000;
/** Runs remembered after they end, so their late events are recognised. */
const REMEMBERED_RUNS = 200;
const REASON_MAX_CHARS = 300;

export function runToastId(runId: string): string {
  return `run:${runId}`;
}

/** What the editor shell lends the run messages: node names and the two toast actions. */
export interface RunFeedbackHost {
  /** Display title of a node of the open workflow, if it is there. */
  nodeTitle: (nodeId: string, nodeType?: string) => string | undefined;
  /** Bring the node of that run into view. */
  showNode: (nodeId: string, runId: string) => void;
  /** Bring the run's results into view. */
  showResults: (runId: string) => void;
  /** Open the console: on that run's lines (on one node's when a node is named) when a run is named, else as it is (a dry run's plan). */
  showConsole: (runId?: string, nodeId?: string) => void;
}

/** What a dry run planned: nodes that would execute and nodes whose result is already cached. */
export interface DryRunSummary {
  wouldRun: number;
  fromCache: number;
  /** What the person should know before running: the steps the run would stop at. */
  message?: string;
}

/**
 * What a dry run's plan says, from the engine's list of planned nodes: a node
 * that would execute, or one whose result is already in the cache. A node the
 * plan lists with a status of its own (muted, bypassed, skipped, resumed from
 * a checkpoint) is neither. Without a node list, every step of the execution
 * order counts as one that would run.
 */
export function dryRunSummary(nodes: unknown, executionOrderLength: number): DryRunSummary {
  if (!Array.isArray(nodes)) return { wouldRun: executionOrderLength, fromCache: 0 };
  let wouldRun = 0;
  let fromCache = 0;
  for (const node of nodes as Array<{ status?: unknown; cache?: { hit?: unknown } } | null>) {
    if (!node || typeof node !== 'object' || node.status !== undefined) continue;
    if (node.cache?.hit === true) fromCache += 1;
    else wouldRun += 1;
  }
  return { wouldRun, fromCache };
}

export interface RunFeedbackDeps {
  t: () => TFunction;
  now: () => number;
  setTimer: (callback: () => void, ms: number) => unknown;
  clearTimer: (handle: unknown) => void;
  toasts: {
    notify: (options: NotificationOptions) => string;
    update: (id: string, patch: Partial<Omit<NotificationOptions, 'id'>>) => void;
    dismiss: (id: string) => void;
    isShown: (id: string) => boolean;
  };
  /** Run records, newest first. */
  runs: () => RunRecord[];
  /** Whether this person started the run; see features/runs/runOwnership. */
  isOwn: (runId: string) => boolean;
  copy: (text: string) => void;
}

/** What a run's progress message says and offers besides, for as long as the run goes. */
export type RunNote = Pick<NotificationOptions, 'message' | 'actions'>;

interface RunState {
  runId: string;
  name?: string;
  note?: RunNote;
  phase: RunPhase;
  /** When the editor first heard of the run. */
  seenAt: number;
  startedAt?: number;
  endedAt?: number;
  index?: number;
  total?: number;
  currentNodeId?: string;
  /** The attempt the current node is at, when it is tried again. */
  attempt?: { number: number; of: number };
  nodeTypes: Map<string, string>;
  failedNodeId?: string;
  error?: string;
  /** The last failure inside a subgraph node, which may yet be handled there. */
  inside?: { host: string; error: string };
  /** The run was seen before it ended, so its outcome is news. */
  tracked: boolean;
  /** This editor submitted or cancelled the run itself, so it is own whatever else is known. */
  claimed: boolean;
  /** It ended while it was not known as own; its outcome is shown if it turns out to be. */
  withheld: boolean;
  /** A Stop of several runs is cancelling it: that it was cancelled is told once for all of them. */
  held: boolean;
  timer?: unknown;
  /** A progress toast has been put up for this run. */
  shown: boolean;
}

type Payload = Record<string, unknown>;

export interface RunFeedback {
  /** The submit response for a run of this editor: the run is this person's, and its progress toast is armed. */
  onSubmitted: (runId: string, name: string, note?: RunNote) => void;
  /** One event from the socket, already unwrapped. */
  onRunEvent: (type: string, payload: Payload) => void;
  /** The person cancelled the run from the editor, their own or someone else's; either gets the message. */
  onCancelled: (runId: string, name?: string) => void;
  /**
   * A Stop of several runs begins. Until the returned function is called with
   * the runs it did cancel, none of these runs gets a message for being
   * cancelled; then one message says how many were, and names `workflowName`
   * (the runs of a batch are named after their place in it).
   */
  stopMany: (runIds: string[], workflowName?: string) => (cancelled: Array<{ runId: string; name?: string }>) => void;
  /** The stored run was reloaded; a failure may now name its node. */
  onSnapshot: (runId: string) => void;
  /**
   * These runs ended without events of their own: the person cleared the
   * queue, or the editor stopped following them. Their toasts go quietly.
   */
  onCleared: (runIds: string[]) => void;
  /** A dry run answered with its plan; nothing was queued. */
  onDryRun: (summary: DryRunSummary) => void;
  /** Display title of a node of the open workflow, if the shell knows it. */
  nodeTitle: (nodeId: string) => string | undefined;
  setHost: (host: RunFeedbackHost | null) => void;
  /** Current phase of a run, for tests and diagnostics. */
  phaseOf: (runId: string) => RunPhase | undefined;
  /** Runs whose message has not ended yet, including runs seen only through their events. */
  unfinishedRunIds: () => string[];
  /** Forget every run and stop every timer. */
  reset: () => void;
}

const NO_HOST: RunFeedbackHost = {
  nodeTitle: () => undefined,
  showNode: () => {},
  showResults: () => {},
  showConsole: () => {},
};

/** The one toast a dry run gets: a later dry run replaces it. */
export const DRY_RUN_TOAST_ID = 'run:dry-run';

/** The one toast of a Stop of several runs. */
export const CANCELLED_RUNS_TOAST_ID = 'runs:cancelled';

function parseProgress(progress: unknown): { index: number; total: number } | null {
  if (typeof progress !== 'string') return null;
  const match = /^(\d+)\s*\/\s*(\d+)$/.exec(progress.trim());
  return match ? { index: Number(match[1]), total: Number(match[2]) } : null;
}

/** The run's start time an event carries (ISO text); another computer's clock may be ahead of `now`. */
function startedAtOf(payload: Payload, now: number): number | undefined {
  const at = typeof payload.started_at === 'string' ? Date.parse(payload.started_at) : NaN;
  return Number.isFinite(at) ? Math.min(at, now) : undefined;
}

function shorten(text: string): string {
  return text.length > REASON_MAX_CHARS ? `${text.slice(0, REASON_MAX_CHARS - 1)}…` : text;
}

/**
 * Whether the event is about a step of the run's own graph. A step inside a
 * subgraph, a loop or a try/catch belongs to the step that holds it: its
 * failure may be handled there, and is the holder's own if it is not.
 */
function isOwnStep(payload: Payload): boolean {
  return (payload.scope ?? 'outer') === 'outer' && !payload.subgraph_path;
}

/**
 * The `inner` failure when it is why its subgraph node failed with `error`:
 * the engine repeats the start of it there, or gives no reason at all. A node
 * may also fail for a reason of its own, such as its time limit, after a step
 * inside it was allowed to fail.
 */
function reasonInside(error: string, inner: string): string {
  return error.includes(inner.slice(0, 200)) || /failed$/.test(error) ? inner : '';
}

export function createRunFeedback(deps: RunFeedbackDeps): RunFeedback {
  const runs = new Map<string, RunState>();
  let host: RunFeedbackHost = NO_HOST;

  const stateOf = (runId: string, tracked: boolean): RunState => {
    let state = runs.get(runId);
    if (!state) {
      state = {
        runId, phase: 'queued', seenAt: deps.now(), nodeTypes: new Map(), tracked, claimed: false, withheld: false,
        held: false, shown: false,
      };
      runs.set(runId, state);
      if (runs.size > REMEMBERED_RUNS) {
        for (const [id, old] of runs) {
          if (runs.size <= REMEMBERED_RUNS) break;
          if (isTerminalPhase(old.phase)) runs.delete(id);
        }
      }
    }
    return state;
  };

  const isMine = (state: RunState): boolean => state.claimed || deps.isOwn(state.runId);

  const runName = (state: RunState): string => state.name
    || deps.runs().find(run => run.run_id === state.runId)?.workflow_name
    || deps.t()('console.actions.workflowFallback');

  const nodeTitle = (state: RunState, nodeId: string): string => host.nodeTitle(nodeId, state.nodeTypes.get(nodeId))
    ?? state.nodeTypes.get(nodeId) ?? nodeId;

  const runsAhead = (runId: string): number => {
    const list = deps.runs();
    const index = list.findIndex(run => run.run_id === runId);
    // A cloud run gets a worker of its own; it waits for no other run.
    if (list[index]?.options?.cloud === true) return 0;
    // Newest first: everything after this run was submitted before it. A run
    // whose end was just heard of may not be marked ended in the list yet.
    return list.slice(index + 1).filter(run => run.options?.cloud !== true && isActiveRun(run)
      && !isTerminalPhase(runs.get(run.run_id)?.phase ?? 'queued')).length;
  };

  const progressToast = (state: RunState): NotificationOptions => {
    const t = deps.t();
    if (state.phase === 'queued') {
      const ahead = runsAhead(state.runId);
      return ahead > 0
        ? { id: runToastId(state.runId), tone: 'info', title: t('runFeedback.queued', { ahead }), message: runName(state), duration: 0 }
        : { id: runToastId(state.runId), tone: 'loading', title: t('runFeedback.starting', { name: runName(state) }), duration: 0, progress: null, ...state.note };
    }
    const parts = [t('runFeedback.running', { name: runName(state) })];
    if (state.index !== undefined && state.total) parts.push(t('runFeedback.progress', { index: state.index, total: state.total }));
    if (state.currentNodeId) parts.push(nodeTitle(state, state.currentNodeId));
    if (state.attempt) parts.push(t('runFeedback.attempt', state.attempt));
    return {
      id: runToastId(state.runId),
      tone: 'loading',
      title: parts.join(' · '),
      duration: 0,
      progress: state.index !== undefined && state.total ? Math.round(((state.index - 1) / state.total) * 100) : null,
      ...state.note,
    };
  };

  const clearTimer = (state: RunState) => {
    if (state.timer !== undefined) deps.clearTimer(state.timer);
    state.timer = undefined;
  };

  const dismissShown = (state: RunState) => {
    const id = runToastId(state.runId);
    if (deps.toasts.isShown(id)) deps.toasts.dismiss(id);
  };

  /** The run ended as cancelled, and something else says so. */
  const endQuietly = (state: RunState) => {
    state.phase = 'cancelled';
    state.endedAt = deps.now();
    clearTimer(state);
    dismissShown(state);
  };

  const armTimer = (state: RunState) => {
    if (state.timer !== undefined || state.shown || isTerminalPhase(state.phase) || !isMine(state)) return;
    state.timer = deps.setTimer(() => {
      state.timer = undefined;
      if (isTerminalPhase(state.phase)) return;
      state.shown = true;
      deps.toasts.notify(progressToast(state));
    }, PROGRESS_DELAY_MS);
  };

  // A progress toast the person dismissed stays dismissed until the run ends.
  const refreshProgress = (state: RunState) => {
    if (!state.shown || isTerminalPhase(state.phase)) return;
    const id = runToastId(state.runId);
    if (!deps.toasts.isShown(id)) return;
    const { id: _id, ...patch } = progressToast(state);
    deps.toasts.update(id, patch);
  };

  // "Queued (N ahead)" counts the runs in front, so it changes whenever any
  // run starts or ends, not only on the waiting run's own events.
  const refreshQueued = () => {
    for (const state of runs.values()) {
      if (state.phase === 'queued') refreshProgress(state);
    }
  };

  const failureToast = (state: RunState): NotificationOptions => {
    const t = deps.t();
    const reason = state.error ? firstLine(failureReason(state.error)) : '';
    const subject = state.failedNodeId ? nodeTitle(state, state.failedNodeId) : runName(state);
    const actions: NotificationOptions['actions'] = [];
    const nodeId = state.failedNodeId;
    // Show node frames the node clear of the message, which stays.
    if (nodeId) actions.push({ label: t('runFeedback.showNode'), onClick: () => host.showNode(nodeId, state.runId) });
    // The log is where the rest of the story is, and for a run that failed
    // while setting up (no node to point at) the only place. The console it
    // opens makes the canvas shorter, and the message would then lie on the
    // nodes: it closes.
    actions.push({ label: t('runFeedback.showLog'), onClick: () => host.showConsole(state.runId, nodeId), dismiss: true });
    if (state.error) {
      const full = failureReason(state.error);
      actions.push({ label: t('runFeedback.copyError'), onClick: () => deps.copy(full) });
    }
    return {
      id: runToastId(state.runId),
      tone: 'error',
      title: reason
        ? t('runFeedback.failedWithReason', { node: subject, reason: shorten(reason) })
        : t('runFeedback.failed', { node: subject }),
      message: state.failedNodeId ? runName(state) : undefined,
      duration: 0,
      progress: null,
      actions,
    };
  };

  const finish = (state: RunState, phase: Exclude<RunPhase, 'queued' | 'running'>) => {
    if (isTerminalPhase(state.phase)) return;
    if (phase === 'cancelled' && state.held) {
      endQuietly(state);
      refreshQueued();
      return;
    }
    state.phase = phase;
    const endedAt = deps.now();
    state.endedAt = endedAt;
    clearTimer(state);
    if (isMine(state)) showOutcome(state, phase, endedAt);
    else state.withheld = true;
    refreshQueued();
  };

  const showOutcome = (state: RunState, phase: Exclude<RunPhase, 'queued' | 'running'>, endedAt: number) => {
    const t = deps.t();
    const id = runToastId(state.runId);
    if (phase === 'failed') {
      deps.toasts.notify(failureToast(state));
      return;
    }
    // A run that ended before the editor ever saw it running is not news; a
    // failure always is.
    if (!state.tracked) {
      if (state.shown) deps.toasts.dismiss(id);
      return;
    }
    if (phase === 'cancelled' || phase === 'interrupted') {
      const title = phase === 'cancelled' ? t('console.actions.runCancelled') : t('runFeedback.interrupted');
      deps.toasts.notify({ id, tone: phase === 'cancelled' ? 'info' : 'warning', title, message: runName(state), progress: null });
      return;
    }
    const runId = state.runId;
    deps.toasts.notify({
      id,
      tone: 'success',
      title: t('runFeedback.finishedIn', { duration: formatDuration(endedAt - (state.startedAt ?? state.seenAt), i18n.language) }),
      message: runName(state),
      duration: FINISHED_TOAST_MS,
      progress: null,
      actions: [{ label: t('runFeedback.showResults'), onClick: () => host.showResults(runId), dismiss: true }],
    });
  };

  // `startedAt`: when the run started, for one already going when the editor
  // first heard of it (a cloud run followed again after a reload).
  const start = (state: RunState, startedAt?: number) => {
    if (PHASE_RANK[state.phase] >= PHASE_RANK.running) return;
    const wasQueued = state.phase === 'queued';
    state.phase = 'running';
    state.startedAt ??= startedAt ?? deps.now();
    // A queued toast already on screen turns into the progress toast.
    if (wasQueued && state.shown && deps.toasts.isShown(runToastId(state.runId))) {
      deps.toasts.notify(progressToast(state));
    }
  };

  // The stored run names the failed node when its node_error event was missed.
  const adoptFailedNode = (state: RunState) => {
    if (state.failedNodeId) return;
    const failed = deps.runs().find(run => run.run_id === state.runId)?.node_statuses.find(node => node.status === 'error');
    if (!failed) return;
    state.failedNodeId = failed.node_id;
    if (failed.error) state.error = failed.error;
  };

  return {
    onSubmitted(runId, name, note) {
      const state = stateOf(runId, true);
      state.note = note ?? state.note;
      const renamed = Boolean(name) && name !== state.name;
      state.name = name || state.name;
      state.claimed = true;
      if (state.withheld && isTerminalPhase(state.phase)) {
        // The run ended before its submit response said it was this editor's.
        state.withheld = false;
        showOutcome(state, state.phase as Exclude<RunPhase, 'queued' | 'running'>, state.endedAt ?? deps.now());
        return;
      }
      if (isTerminalPhase(state.phase)) {
        // The run ended before its submit response named it: correct the
        // name on the toast in place, without moving the run back.
        const id = runToastId(runId);
        if (!renamed || !deps.toasts.isShown(id)) return;
        if (state.phase === 'failed') {
          const { title, message } = failureToast(state);
          deps.toasts.update(id, { title, message });
        } else {
          deps.toasts.update(id, { message: runName(state) });
        }
        return;
      }
      state.tracked = true;
      armTimer(state);
    },

    onRunEvent(type, payload) {
      const runId = typeof payload.run_id === 'string' && payload.run_id ? payload.run_id : null;
      if (!runId) return;
      const existing = runs.get(runId);
      if (existing && isTerminalPhase(existing.phase)) return;
      switch (type) {
        case 'queue_submit': {
          const state = stateOf(runId, true);
          armTimer(state);
          return;
        }
        case 'queue_start':
        case 'start': {
          const state = stateOf(runId, true);
          start(state, startedAtOf(payload, deps.now()));
          armTimer(state);
          refreshProgress(state);
          return;
        }
        case 'node_start': {
          const state = stateOf(runId, true);
          start(state);
          // The progress counts the run's own steps; an inner step's "1/2" is
          // of the graph it is in.
          if (!isOwnStep(payload)) {
            armTimer(state);
            return;
          }
          const nodeId = typeof payload.node_id === 'string' ? payload.node_id : undefined;
          if (nodeId && typeof payload.node_type === 'string') state.nodeTypes.set(nodeId, payload.node_type);
          const progress = parseProgress(payload.progress);
          if (progress) {
            state.index = progress.index;
            state.total = progress.total;
          }
          if (nodeId) state.currentNodeId = nodeId;
          state.attempt = undefined;
          armTimer(state);
          refreshProgress(state);
          return;
        }
        case 'node_retry': {
          const state = stateOf(runId, true);
          const number = Number(payload.attempt);
          const of = Number(payload.max_attempts);
          if (!isOwnStep(payload) || typeof payload.node_id !== 'string' || !(number > 1) || !(of >= number)) return;
          start(state);
          state.currentNodeId = payload.node_id;
          state.attempt = { number, of };
          armTimer(state);
          refreshProgress(state);
          return;
        }
        case 'node_error': {
          const state = stateOf(runId, true);
          // The first failure is the cause; later ones follow from it.
          if (state.failedNodeId || typeof payload.node_id !== 'string') return;
          const error = typeof payload.error === 'string' ? payload.error : '';
          if (!isOwnStep(payload)) {
            // Kept for the subgraph node: if it fails too, this may be why.
            state.inside = { host: subgraphPathOf(payload)[0] ?? '', error };
            return;
          }
          state.failedNodeId = payload.node_id;
          state.error = (state.inside?.host === payload.node_id && reasonInside(error, state.inside.error)) || error || state.error;
          return;
        }
        case 'queue_error': {
          const state = stateOf(runId, false);
          if (!state.error && typeof payload.error === 'string' && payload.error) state.error = payload.error;
          adoptFailedNode(state);
          finish(state, 'failed');
          return;
        }
        case 'queue_finish': {
          const state = stateOf(runId, false);
          if (payload.status === 'completed') finish(state, 'finished');
          else if (payload.status === 'failed') {
            adoptFailedNode(state);
            finish(state, 'failed');
          } else if (payload.status === 'interrupted') finish(state, 'interrupted');
          else finish(state, 'cancelled');
          return;
        }
        case 'queue_cancel':
          finish(stateOf(runId, false), 'cancelled');
          return;
      }
    },

    onCancelled(runId, name) {
      const state = stateOf(runId, true);
      if (name) state.name = state.name || name;
      state.tracked = true;
      // The person cancelled it here, whoever started it: the message confirms that.
      state.claimed = true;
      finish(state, 'cancelled');
    },

    stopMany(runIds, workflowName) {
      const held = runIds.map(runId => {
        const state = stateOf(runId, true);
        state.held = true;
        return state;
      });
      return cancelled => {
        for (const state of held) state.held = false;
        let first: RunState | undefined;
        for (const { runId, name } of cancelled) {
          const state = stateOf(runId, true);
          if (name) state.name = state.name || name;
          state.claimed = true;
          first ??= state;
          if (!isTerminalPhase(state.phase)) endQuietly(state);
        }
        refreshQueued();
        if (!first) return;
        deps.toasts.notify({
          id: CANCELLED_RUNS_TOAST_ID,
          tone: 'info',
          title: deps.t()('runFeedback.cancelledMany', { count: cancelled.length }),
          // Stop cancels the runs of the open workflow: the message names it.
          message: workflowName || runName(first),
          progress: null,
        });
      };
    },

    onSnapshot(runId) {
      const state = runs.get(runId);
      if (!state || state.phase !== 'failed' || state.failedNodeId) return;
      adoptFailedNode(state);
      if (state.failedNodeId && deps.toasts.isShown(runToastId(runId))) deps.toasts.notify(failureToast(state));
    },

    onCleared(runIds) {
      for (const runId of runIds) {
        const state = stateOf(runId, false);
        if (!isTerminalPhase(state.phase)) endQuietly(state);
      }
      refreshQueued();
    },

    onDryRun({ wouldRun, fromCache, message }) {
      const t = deps.t();
      deps.toasts.notify({
        id: DRY_RUN_TOAST_ID,
        tone: message ? 'warning' : 'info',
        title: t('runFeedback.dryRun', { count: wouldRun, cached: fromCache }),
        message,
        progress: null,
        actions: [{ label: t('runFeedback.showPlan'), onClick: () => host.showConsole(), dismiss: true }],
      });
    },

    nodeTitle(nodeId) {
      return host.nodeTitle(nodeId);
    },

    setHost(next) {
      host = next ?? NO_HOST;
    },

    phaseOf(runId) {
      return runs.get(runId)?.phase;
    },

    unfinishedRunIds() {
      return [...runs.values()].filter(state => !isTerminalPhase(state.phase)).map(state => state.runId);
    },

    reset() {
      for (const state of runs.values()) clearTimer(state);
      runs.clear();
    },
  };
}

/** The editor's run messages. */
export const runFeedback = createRunFeedback({
  t: () => i18n.t.bind(i18n) as TFunction,
  now: () => Date.now(),
  setTimer: (callback, ms) => window.setTimeout(callback, ms),
  clearTimer: handle => window.clearTimeout(handle as number),
  toasts: {
    notify,
    update: updateNotification,
    dismiss: dismissNotification,
    isShown: id => getNotificationsSnapshot().some(item => item.id === id),
  },
  runs: getRuns,
  isOwn: isOwnRunId,
  copy: text => {
    void navigator.clipboard?.writeText(text).catch(() => {});
  },
});
