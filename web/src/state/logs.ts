// The console log buffer. Live lines are batched and committed once per frame,
// so a burst of socket frames costs one store write and one console render
// instead of one per line.

import { atom, getDefaultStore } from 'jotai';
import type { SetStateAction } from 'react';
import type { LogEntry } from '../types';

export const MAX_LOGS = 5000;

interface LogState {
  entries: LogEntry[];
  seq: number;
}

const logStateAtom = atom<LogState>({ entries: [], seq: 0 });

/** The newest MAX_LOGS lines, oldest first. */
export const logsAtom = atom(
  get => get(logStateAtom).entries,
  (get, set, update: SetStateAction<LogEntry[]>) => {
    const previous = get(logStateAtom);
    const entries = typeof update === 'function' ? update(previous.entries) : update;
    if (entries !== previous.entries) set(logStateAtom, { entries, seq: previous.seq + 1 });
  },
);

/**
 * Increases on every write to the buffer. Once the buffer is full its length
 * stops changing while lines keep arriving; this does not.
 */
export const logSeqAtom = atom(get => get(logStateAtom).seq);

function capLogs(entries: LogEntry[]): LogEntry[] {
  return entries.length > MAX_LOGS ? entries.slice(-MAX_LOGS) : entries;
}

const store = getDefaultStore();
let pending: LogEntry[] = [];
let frame: number | null = null;
let fallbackTimer: ReturnType<typeof setTimeout> | null = null;
// Animation frames do not run in a hidden tab; the timer still commits there
// (throttled by the browser) so persistence and late readers see the lines.
const FALLBACK_FLUSH_MS = 250;

/** Commit the lines waiting for the next frame. */
export function flushLogs(): void {
  if (frame !== null) {
    cancelAnimationFrame(frame);
    frame = null;
  }
  if (fallbackTimer !== null) {
    clearTimeout(fallbackTimer);
    fallbackTimer = null;
  }
  if (pending.length === 0) return;
  const batch = pending;
  pending = [];
  store.set(logsAtom, previous => capLogs(previous.concat(batch)));
}

export function appendLog(entry: LogEntry): void {
  pending.push(entry);
  if (fallbackTimer !== null) return;
  frame = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(flushLogs) : null;
  fallbackTimer = setTimeout(flushLogs, FALLBACK_FLUSH_MS);
}

/** Replace or edit the buffer. Lines still waiting for a frame land first, so order is kept. */
export function setLogs(update: SetStateAction<LogEntry[]>): void {
  flushLogs();
  store.set(logsAtom, update);
}

/**
 * Finished runs whose stored log can be opened in the console although none of
 * its lines are in the buffer: the newest ones at start. Clearing the console
 * empties it with the buffer.
 */
export const storedLogRunsAtom = atom<readonly string[]>([]);

// --- Index -------------------------------------------------------------------

/** A console line; `detail` includes the [solver] lines folded into it. */
export interface LogLineView {
  key: number;
  entry: LogEntry;
  detail?: string;
}

export interface NodeLogGroup {
  nodeId: string;
  lines: LogLineView[];
  /** A success or error line was logged: the node is done even without a run status. */
  finished: boolean;
  failed: boolean;
}

export interface RunLogGroup {
  runId: string;
  lineCount: number;
  nodes: NodeLogGroup[];
}

export interface LogIndex {
  hostCount: number;
  solverCount: number;
  /** Display lines grouped by run, then node, in order of first appearance. */
  runs: RunLogGroup[];
  /** Raw lines (solver lines included) by node id. */
  byNode: ReadonlyMap<string, LogEntry[]>;
}

// Stable React keys for lines, so a trimmed buffer does not re-key every row.
const lineKeys = new WeakMap<LogEntry, number>();
let nextLineKey = 0;
function lineKey(entry: LogEntry): number {
  let key = lineKeys.get(entry);
  if (key === undefined) {
    key = nextLineKey++;
    lineKeys.set(entry, key);
  }
  return key;
}

export function indexLogs(logs: LogEntry[]): LogIndex {
  const runs = new Map<string, { runId: string; lineCount: number; nodes: Map<string, NodeLogGroup> }>();
  const byNode = new Map<string, LogEntry[]>();
  const display: LogLineView[] = [];
  let hostCount = 0;
  let solverCount = 0;
  let pendingDetails: string[] = [];

  for (const log of Array.isArray(logs) ? logs : []) {
    if (log == null || typeof log !== 'object') continue;
    if (typeof log.node_id === 'string') {
      const nodeLines = byNode.get(log.node_id);
      if (nodeLines) nodeLines.push(log);
      else byNode.set(log.node_id, [log]);
    }
    const message = log.message || '';
    if (message.startsWith('[solver]')) {
      solverCount += 1;
      pendingDetails.push(message.replace('[solver] ', ''));
      continue;
    }
    hostCount += 1;
    if (pendingDetails.length > 0 && display.length > 0) {
      display[display.length - 1].detail = pendingDetails.join('\n');
      pendingDetails = [];
    }
    display.push({ key: lineKey(log), entry: log, detail: log.detail });
  }
  if (pendingDetails.length > 0 && display.length > 0) {
    display[display.length - 1].detail = pendingDetails.join('\n');
  }

  for (const line of display) {
    const runId = line.entry.run_id || 'unknown';
    const nodeId = line.entry.node_id || 'unknown';
    let run = runs.get(runId);
    if (!run) {
      run = { runId, lineCount: 0, nodes: new Map() };
      runs.set(runId, run);
    }
    run.lineCount += 1;
    let node = run.nodes.get(nodeId);
    if (!node) {
      node = { nodeId, lines: [], finished: false, failed: false };
      run.nodes.set(nodeId, node);
    }
    node.lines.push(line);
    if (line.entry.level === 'success' || line.entry.level === 'error') node.finished = true;
    if (line.entry.level === 'error') node.failed = true;
  }

  return {
    hostCount,
    solverCount,
    runs: [...runs.values()].map(run => ({ runId: run.runId, lineCount: run.lineCount, nodes: [...run.nodes.values()] })),
    byNode,
  };
}

/** Computed once per buffer write, shared by the console and the node log popover. */
export const logIndexAtom = atom(get => indexLogs(get(logsAtom)));
