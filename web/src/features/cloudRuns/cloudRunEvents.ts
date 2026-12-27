// The event log of a cloud run (GET /api/runs/{id}/events). The worker forwards
// the engine's own events there, so a cloud run reaches the run list, the
// console and the run messages through the reducer the event socket of a local
// run feeds (features/runs/bindRunEvents.ts).

import type { TFunction } from 'i18next';
import type { LogBatchPayload, NodeEventPayload, RunEvent } from '@bionodulo/contract';
import { getRunEventPage } from '../../api/website';
import { getRuns, setRuns, updateRun } from '../../state/runs';
import type { LogEntry, NodeStatus, RunRecord } from '../../types';
import { handleRunEvent } from '../runs/bindRunEvents';

/** Events asked for per request, the most the website answers. */
export const EVENT_PAGE_LIMIT = 500;
/**
 * Pages read in one poll; the next poll goes on from there. The website allows
 * an address 300 reads of runs and their events a minute.
 */
export const MAX_PAGES_PER_POLL = 10;

/**
 * The transitions only a worker that reports every step posts. Older workers
 * already logged node_error, so an error alone does not say that the log
 * follows the steps.
 */
const STEP_TRANSITIONS: ReadonlySet<string> = new Set([
  'node_start', 'node_complete', 'node_cache_hit', 'node_skip', 'node_bypass',
]);

/** The next events of a run after `afterSeq`, in order and each once. `more`: others follow them already. */
export async function pollRunEvents(
  runId: string, afterSeq: number, signal: AbortSignal,
): Promise<{ events: RunEvent[]; lastSeq: number; more: boolean }> {
  const page = await getRunEventPage(runId, afterSeq, EVENT_PAGE_LIMIT, signal);
  const events: RunEvent[] = [];
  let lastSeq = afterSeq;
  for (const event of [...page.events].sort((a, b) => a.seq - b.seq)) {
    if (event.seq <= lastSeq) continue;
    events.push(event);
    lastSeq = event.seq;
  }
  // A page that brought nothing new ends the reading, whatever it says about more.
  return { events, lastSeq, more: events.length > 0 && (page.truncated ?? page.events.length >= EVENT_PAGE_LIMIT) };
}

/** A message in the shape of an event of the engine's socket. */
export interface RunFrame {
  type: string;
  data: Record<string, unknown>;
}

function logLevel(level: unknown): LogEntry['level'] {
  if (level === 'ERROR') return 'error';
  return level === 'WARN' ? 'warn' : 'info';
}

/**
 * The frames the engine's socket would have sent for an event of the log: one
 * for a step's transition, one per line for a batch of log lines, none for
 * anything else. How the run itself ends is not taken from the log: its outputs
 * are still being stored when the engine is done, and the website decides.
 */
export function toLocalEvents(runId: string, event: RunEvent): RunFrame[] {
  const payload = event.payload && typeof event.payload === 'object' ? event.payload as Record<string, unknown> : {};
  if (event.type === 'log') {
    const lines = (payload as Partial<LogBatchPayload>).lines;
    return (Array.isArray(lines) ? lines : [])
      .filter(line => typeof line?.message === 'string' && line.message)
      .map(line => ({
        type: 'log',
        data: {
          run_id: runId, node_id: line.node_id || 'cloud', level: logLevel(line.level), message: line.message,
          timestamp: line.ts || event.createdAt,
        },
      }));
  }
  if (!STEP_TRANSITIONS.has(event.type) && event.type !== 'node_error' && event.type !== 'node_retry') return [];
  if (typeof (payload as Partial<NodeEventPayload>).node_id !== 'string') return [];
  return [{ type: event.type, data: { ...payload, run_id: runId, timestamp: typeof payload.timestamp === 'string' ? payload.timestamp : event.createdAt } }];
}

export interface RunLedger {
  /** The log holds the steps' transitions, so nothing has to be read from the run's log text. */
  readonly followsSteps: boolean;
  /** Reads on from the last event received. False when more events are waiting; what arrived before an error is kept. */
  read(signal: AbortSignal): Promise<boolean>;
  /** Hands the events received since the last call to the reducer; `quiet` for a run whose end is no news. */
  feed(t: TFunction, quiet: boolean): void;
}

/** Follows the event log of one run across polls. */
export function createRunLedger(runId: string): RunLedger {
  let lastSeq = 0;
  let followsSteps = false;
  let received: RunEvent[] = [];
  return {
    get followsSteps() { return followsSteps; },
    async read(signal) {
      for (let page = 0; page < MAX_PAGES_PER_POLL; page += 1) {
        const answer = await pollRunEvents(runId, lastSeq, signal);
        lastSeq = answer.lastSeq;
        received = received.concat(answer.events);
        followsSteps ||= answer.events.some(event => STEP_TRANSITIONS.has(event.type));
        if (!answer.more) return true;
      }
      return false;
    },
    feed(t, quiet) {
      const events = received;
      received = [];
      for (const event of events) {
        for (const frame of toLocalEvents(runId, event)) handleRunEvent(frame, { t, quiet });
      }
      if (events.length > 0) forgetUnmeasuredTimes(runId);
    },
  };
}

/** Changes the steps of a run; a step that becomes null leaves it. */
function changeSteps(runId: string, change: (node: NodeStatus) => NodeStatus | null): void {
  setRuns(previous => previous.map(run => run.run_id === runId
    ? { ...run, node_statuses: run.node_statuses.map(change).filter(node => node !== null) } : run));
}

/**
 * An event without a time of its own has the time the website stored it, and
 * the worker sends its events in batches: a step that started and ended in
 * one batch has the same time twice. How long it took is not known then.
 */
function forgetUnmeasuredTimes(runId: string): void {
  changeSteps(runId, node => {
    if (node.status === 'running' || !node.started_at || node.started_at !== node.ended_at) return node;
    const { started_at: _unmeasured, ...rest } = node;
    return rest;
  });
}

/**
 * Settles the steps the event log left open when the run ended. A step of a
 * completed run's plan without an event of its end did complete. A step at work
 * when the run failed is where it failed, unless another step has the error;
 * then, and in a cancelled run, it ended with the run. A step still waiting
 * then never ran.
 */
export function settleOpenSteps(
  runId: string, status: RunRecord['status'], plan: readonly string[], endedAt: string, errorMessage: string | null,
): void {
  const run = getRuns().find(candidate => candidate.run_id === runId);
  if (!run) return;
  if (status === 'completed') {
    const known = new Set(run.node_statuses.map(node => node.node_id));
    updateRun(runId, { node_statuses: plan.filter(id => !known.has(id)).map(id => ({ node_id: id, status: 'completed' as const })) });
  }
  const errorKnown = run.node_statuses.some(node => node.status === 'error');
  changeSteps(runId, node => {
    if (node.status !== 'running' && node.status !== 'pending') return node;
    if (node.status === 'pending' && status !== 'completed') return null;
    const ended = { ...node, ended_at: node.ended_at ?? endedAt };
    if (status === 'completed') return { ...ended, status: 'completed' };
    if (status === 'cancelled') return { ...ended, status: 'skipped', skip_reason: 'cancelled' };
    return errorKnown ? { ...ended, status: 'skipped' }
      : { ...ended, status: 'error', ...(errorMessage ? { error: errorMessage } : {}) };
  });
}
