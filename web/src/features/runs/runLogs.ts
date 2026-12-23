// The log a finished run left on disk, read into the console buffer when it is
// needed: the end of the newest run's log at start, of a run whose live lines
// were missed, and the whole log of a run once it is opened or scrolled back
// in. Loaded on first use, with the console or after the start.

import { atom, getDefaultStore } from 'jotai';
import { apiGet } from '../../api/client';
import { flushLogs, logsAtom, MAX_LOGS, setLogs } from '../../state/logs';
import { getRuns, isActiveRun } from '../../state/runs';
import type { LogEntry } from '../../types';

/** Lines asked of each output file when only the end of a log is wanted. */
export const LOG_TAIL_LINES = 200;
/** Most lines of one stored log the buffer takes, so an opened run leaves room for the others. */
export const STORED_LOG_LINES = MAX_LOGS / 2;

/**
 * How much of a run's stored log is in the buffer: `part` when earlier lines
 * can still be read, `none` when the run left no log.
 */
export type StoredLogState = 'loading' | 'part' | 'whole' | 'none' | 'failed';

export const storedLogStatesAtom = atom<ReadonlyMap<string, StoredLogState>>(new Map());

interface LogPage {
  logs?: Array<Record<string, unknown>>;
  total?: number;
  limit?: number;
  has_more?: boolean;
  finished_at?: string | null;
}

const store = getDefaultStore();
// The newest request per run: an older answer is dropped.
const requests = new Map<string, number>();
let requestSeq = 0;

function setLogState(runId: string, state: StoredLogState): void {
  store.set(storedLogStatesAtom, previous => new Map(previous).set(runId, state));
}

/** The newest page of the log: the server pages it from its start. */
async function newestPage(runId: string, tail: number): Promise<LogPage> {
  const path = `/api/runs/${encodeURIComponent(runId)}/logs?tail=${tail}`;
  const page = await apiGet<LogPage>(path);
  if (!page?.has_more || !page.total || !page.limit) return page;
  return { ...await apiGet<LogPage>(`${path}&offset=${page.total - page.limit}`), has_more: true };
}

/** Whether an output file filled its share of the answer, so that it may hold earlier lines. */
function isCut(lines: ReadonlyArray<Record<string, unknown>>, tail: number): boolean {
  const counts = new Map<string, number>();
  for (const line of lines) {
    const file = `${String(line.stream)} ${String(line.node_id)}`;
    const count = (counts.get(file) ?? 0) + 1;
    if (count >= tail && line.stream !== 'event') return true;
    counts.set(file, count);
  }
  return false;
}

/**
 * Puts the run's stored log in the buffer in place of the lines the buffer
 * holds of it. With `tail`, the last lines of each output file only. A run
 * that is still going has no stored log yet and keeps its live lines.
 */
export async function loadRunLog(runId: string, tail = STORED_LOG_LINES): Promise<void> {
  const run = getRuns().find(candidate => candidate.run_id === runId);
  if (run && (isActiveRun(run) || run.options?.cloud === true)) return;
  requestSeq += 1;
  const request = requestSeq;
  requests.set(runId, request);
  setLogState(runId, 'loading');
  try {
    const page = await newestPage(runId, tail);
    if (requests.get(runId) !== request) return;
    const raw = Array.isArray(page?.logs) ? page.logs : [];
    const lines = raw.slice(-STORED_LOG_LINES).map((line): LogEntry => ({
      run_id: runId,
      node_id: String(line.node_id || 'engine'),
      level: (line.level as LogEntry['level']) || 'info',
      message: String(line.message ?? ''),
      timestamp: String(line.timestamp ?? ''),
    }));
    // Without a finish time the log is still being written: the live lines say more.
    if (lines.length > 0 && page.finished_at !== null) {
      // Ahead of the other lines, so that these are the first to go when the buffer is full.
      setLogs(previous => [
        ...lines, ...previous.filter(line => line.run_id !== runId).slice(-(MAX_LOGS - lines.length)),
      ]);
    }
    setLogState(runId, lines.length === 0 ? 'none' : tail < STORED_LOG_LINES && isCut(raw, tail) ? 'part' : 'whole');
  } catch (err) {
    if (requests.get(runId) !== request) return;
    setLogState(runId, (err as { status?: unknown } | null)?.status === 404 ? 'none' : 'failed');
  }
}

/** Reads the end of a finished run's log unless some of its lines are there already. */
export function ensureRunLog(runId: string): void {
  flushLogs();
  if (store.get(storedLogStatesAtom).get(runId) === 'loading' || store.get(logsAtom).some(line => line.run_id === runId)) return;
  void loadRunLog(runId, LOG_TAIL_LINES);
}
