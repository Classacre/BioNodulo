// Finished runs that left the engine's memory, read from its run store page by
// page. The engine sorts the store by when a run was created, while the runs
// the editor lists from the start are those that finished last, so the runs
// listed are not the first rows of the store: a page is asked for by how many
// of the rows read so far are still there, and what is listed already is left
// out of it. Loaded with the surfaces that list these runs, not at the start.

import { useMemo } from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { ApiError, apiGet } from '../../api/client';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import { getRuns, isActiveRun, olderRunsAtom, useRuns } from '../../state/runs';
import type { RunRecord } from '../../types';
import { runRecordsFromQueueAndHistory } from './runActions';

/** Older runs one press asks for. */
const PAGE_RUNS = 100;
/** The longest page the engine answers. */
const MAX_LIMIT = 500;

interface StorePage {
  rows: unknown[];
  hasMore: boolean;
}

const store = getDefaultStore();

function listedRuns(): RunRecord[] {
  return [...getRuns(), ...store.get(olderRunsAtom)];
}

function listedIds(): Set<string> {
  return new Set(listedRuns().map(run => run.run_id));
}

export function isFinishedLocalRun(run: RunRecord): boolean {
  return !isActiveRun(run) && run.options?.cloud !== true;
}

function finishedIds(): Set<string> {
  return new Set(listedRuns().filter(isFinishedLocalRun).map(run => run.run_id));
}

/** Whether every run of `finished` left the list since: the history was cleared while an answer was on its way. */
function wasCleared(finished: ReadonlySet<string>): boolean {
  if (finished.size === 0) return false;
  const listed = listedIds();
  return ![...finished].some(id => listed.has(id));
}

function rowId(row: unknown): string | undefined {
  const id = (row as { run_id?: unknown } | null | undefined)?.run_id;
  return typeof id === 'string' ? id : undefined;
}

async function readPage(limit: number, offset: number): Promise<StorePage | null> {
  const answer = await apiGet<{ runs?: unknown; has_more?: unknown } | null>(
    `/api/runs?status=cancelled,completed,failed,interrupted&limit=${limit}&offset=${offset}`,
  );
  return Array.isArray(answer?.runs) ? { rows: answer.runs, hasMore: answer.has_more === true } : null;
}

function recordsOf(rows: unknown[]): RunRecord[] {
  return runRecordsFromQueueAndHistory(null, { history: rows }, i18n.t('console.untitledWorkflow'));
}

/** Lists the finished runs that are neither listed now nor in `except`; returns how many there were. */
function append(records: RunRecord[], except: ReadonlySet<string>): number {
  const listed = listedIds();
  const added = records.filter(run => !isActiveRun(run) && !listed.has(run.run_id) && !except.has(run.run_id));
  if (added.length > 0) store.set(olderRunsAtom, previous => [...previous, ...added]);
  return added.length;
}

/**
 * Whether the store holds finished runs that are not listed. One row more than
 * is listed is enough to tell; past the longest page it can say yes without
 * need, and reading a page then finds that there are none.
 */
export async function hasOlderRuns(): Promise<boolean> {
  const before = listedIds();
  const page = await readPage(Math.min(MAX_LIMIT, finishedIds().size + 1), 0);
  if (!page) return false;
  const now = listedIds();
  return page.hasMore || page.rows.some(row => {
    const id = rowId(row);
    return id !== undefined && !before.has(id) && !now.has(id);
  });
}

/**
 * Lists the next older runs and says how many there were and whether more may
 * follow. `seen` holds the ids of the rows read so far and belongs to the
 * caller. Null when the history was cleared meanwhile: the answer is dropped.
 */
export async function readOlderRuns(seen: Set<string>): Promise<{ added: number; more: boolean } | null> {
  let startedOver = false;
  for (;;) {
    const listedBefore = listedIds();
    const finished = finishedIds();
    // Rows read and still listed. A run that finished since only moves rows
    // into view again, and one deleted here is no longer counted.
    const offset = [...finished].filter(id => seen.has(id)).length;
    // The last row read is asked for again: when another one is in its place,
    // runs were deleted elsewhere and rows after it would be skipped.
    const anchor = offset > 0 ? 1 : 0;
    const page = await readPage(Math.min(MAX_LIMIT, finished.size - offset + PAGE_RUNS + anchor), offset - anchor);
    if (!page) throw new Error('The engine answered no list of runs');
    if (wasCleared(finished)) return null;
    if (anchor && !startedOver && !seen.has(rowId(page.rows[0]) ?? '')) {
      seen.clear();
      startedOver = true;
      continue;
    }
    const records = recordsOf(page.rows);
    if (page.rows.length > 0 && records.length === 0) throw new Error('No row of the list of runs could be read');
    const seenBefore = seen.size;
    for (const row of page.rows) {
      const id = rowId(row);
      if (id !== undefined) seen.add(id);
    }
    // A run that was listed when the page was asked for and is not now was deleted meanwhile.
    const added = append(records, listedBefore);
    if (added > 0 || !page.hasMore) return { added, more: page.hasMore };
    if (seen.size === seenBefore) return { added: 0, more: false };
  }
}

/**
 * Lists one stored run by its id. It is not counted as a row read, so the
 * paging still finds the runs around it. 'gone' when the engine no longer has it.
 */
export async function readRunById(runId: string): Promise<'shown' | 'gone' | 'failed'> {
  const finished = finishedIds();
  try {
    const [run] = recordsOf([await apiGet<unknown>(`/api/runs/${encodeURIComponent(runId)}`)]);
    if (!run) return 'failed';
    if (wasCleared(finished)) return 'gone';
    // Like a row of a page: its steps and outputs are read when it is opened.
    append([{ ...run, node_statuses: [], execution_plan: [], previews: {}, artifacts: {} }], new Set());
    return 'shown';
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return 'gone';
    logError('runs.older.readOne', err);
    return 'failed';
  }
}

/** The older runs read so far, without those the run list has as well. */
export function useOlderRuns(): RunRecord[] {
  const runs = useRuns();
  const older = useAtomValue(olderRunsAtom);
  return useMemo(() => {
    const listed = new Set(runs.map(run => run.run_id));
    return older.some(run => listed.has(run.run_id)) ? older.filter(run => !listed.has(run.run_id)) : older;
  }, [runs, older]);
}
