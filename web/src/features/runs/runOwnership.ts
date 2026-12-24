// Which runs are this person's own. The run list holds more than those: the
// hosted editor restores the team's recent cloud runs, and the local engine
// reports runs that another client started (the MCP host, a script, another
// app on the same engine). Stop, the Stop state of the Run button and the
// end-of-run messages are for own runs only; the Runs panel lists every run
// and can cancel any of them.
//
// The engine's run records do not say who submitted a run, so the editor
// remembers the ids of the runs it submitted, per browser profile and, like the
// rest of its storage, per account and team. A run submitted from another
// window of the same profile is own too. The website's run summaries say
// whether the caller submitted a run (`mine`); an older website does not.

import { atom, getDefaultStore } from 'jotai';
import { useEffect } from 'react';
import type { RunSummary } from '@bionodulo/contract';
import { CLOUD_RUN_SUBMISSION_TIMEOUT_MS } from '../../api/website';
import { getRuns, isActiveRun } from '../../state/runs';
import type { RunRecord } from '../../types';

const STORAGE_BASE = 'bionodulo.runs.own.v1';
/**
 * Run ids kept before any is forgotten. Ended runs go first, then runs the run
 * list does not know, oldest first; a run known to be waiting or going is never
 * forgotten, so more than this many of those are all kept.
 */
export const OWN_RUNS_LIMIT = 500;

const store = getDefaultStore();

/** Ids of the runs this profile submitted, oldest first. */
export const ownRunIdsAtom = atom<ReadonlySet<string>>(new Set<string>());

/** Where the remembered ids are kept; null while the account is not known, when nothing is stored. */
let storageKey: string | null = null;

/** The one rule for whether a run is this person's own. */
export function isOwnRun(run: Pick<RunRecord, 'run_id'>, own: ReadonlySet<string>): boolean {
  return own.has(run.run_id);
}

export function isOwnRunId(runId: string): boolean {
  return isOwnRun({ run_id: runId }, store.get(ownRunIdsAtom));
}

/** `ids` within the limit; `fresh`, ids being added now, are not forgotten for being unknown yet. */
function bounded(ids: Iterable<string>, fresh: ReadonlySet<string> = new Set()): Set<string> {
  const list = [...new Set(ids)];
  let excess = list.length - OWN_RUNS_LIMIT;
  if (excess <= 0) return new Set(list);
  const runs = new Map(getRuns().map(run => [run.run_id, run]));
  const forgotten = new Set<string>();
  const forget = (evictable: (id: string) => boolean) => {
    for (const id of list) {
      if (excess <= 0) return;
      if (forgotten.has(id) || !evictable(id)) continue;
      forgotten.add(id);
      excess -= 1;
    }
  };
  forget(id => { const run = runs.get(id); return run !== undefined && !isActiveRun(run); });
  forget(id => !runs.has(id) && !fresh.has(id));
  return new Set(list.filter(id => !forgotten.has(id)));
}

function readStored(key: string): string[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
    return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string' && id.length > 0) : [];
  } catch {
    return [];
  }
}

// A run that has ended no longer needs an owner: Stop and the run messages
// only ask about runs that are going. The ids stay in memory for the session,
// so a late end message of such a run still finds it own.
function persist(ids: ReadonlySet<string>): void {
  if (storageKey === null) return;
  const runs = new Map(getRuns().map(run => [run.run_id, run]));
  const going = [...ids].filter(id => {
    const run = runs.get(id);
    return run === undefined || isActiveRun(run);
  });
  try {
    localStorage.setItem(storageKey, JSON.stringify(going));
  } catch {
    /* quota or storage blocked: the ids stay in memory */
  }
}

/** Called with the id the server gave a run this editor submitted. */
export function rememberOwnRun(runId: string): void {
  const own = store.get(ownRunIdsAtom);
  if (!runId || own.has(runId)) return;
  // A run the assistant queued is claimed before the run list has it.
  const next = bounded([...own, runId], new Set([runId]));
  store.set(ownRunIdsAtom, next);
  persist(next);
}

/**
 * Keeps the remembered ids under the account and team of `storageSuffix`
 * (the browser storage scope's suffix; null while it is not known or storage
 * is blocked). Runs submitted before the account was known stay own; another
 * account's runs never become own.
 */
export function setOwnRunStorage(storageSuffix: string | null): void {
  const key = storageSuffix === null ? null : `${STORAGE_BASE}${storageSuffix}`;
  if (key === storageKey) return;
  const unknownBefore = storageKey === null;
  storageKey = key;
  if (key === null) {
    store.set(ownRunIdsAtom, new Set<string>());
    return;
  }
  const carried = unknownBefore ? [...store.get(ownRunIdsAtom)] : [];
  // What was stored is what was going when it was written, and the run list
  // may not be loaded yet to tell which of it has ended since: nothing is
  // forgotten here, the next run remembered trims it.
  const next = new Set([...readStored(key), ...carried]);
  store.set(ownRunIdsAtom, next);
  if (carried.length > 0) persist(next);
}

/** The editor shell's side: follows the storage scope and the runs other windows of the profile submit. */
export function useOwnRunStorage(storageSuffix: string | null): void {
  useEffect(() => {
    setOwnRunStorage(storageSuffix);
  }, [storageSuffix]);
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (storageKey === null || event.key !== storageKey) return;
      const theirs = readStored(storageKey);
      store.set(ownRunIdsAtom, bounded([...store.get(ownRunIdsAtom), ...theirs], new Set(theirs)));
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);
}

/** How far the website's clock may be from this computer's when a lost submission's run is looked for. */
export const LOST_SUBMISSION_CLOCK_SLACK_MS = 2 * 60_000;

export interface LostSubmission {
  workflowId: string;
  /** Every run the editor knew when it gave up waiting for the answer. */
  knownRunIds: ReadonlySet<string>;
  /** When it gave up, by this computer's clock. */
  givenUpAt: number;
  /** When the request was sent, by the same clock; when not known, as long before giving up as a request may take. */
  sentAt?: number;
}

type LostRunCandidate = Pick<RunSummary, 'id' | 'workflowId' | 'createdAt' | 'mine'>;

/**
 * Whether the lost submission may have started this run: one of the submitted
 * workflow, submitted by this person (the summary's `mine`), created while the
 * request could have been admitted, that the editor did not know when it gave
 * up waiting.
 */
export function mayBeLostRun(
  summary: LostRunCandidate, { workflowId, knownRunIds, givenUpAt, sentAt = givenUpAt - CLOUD_RUN_SUBMISSION_TIMEOUT_MS }: LostSubmission,
): boolean {
  if (summary.mine !== true || summary.workflowId !== workflowId || knownRunIds.has(summary.id)) return false;
  const createdAt = summary.createdAt ? Date.parse(summary.createdAt) : NaN;
  return createdAt >= sentAt - LOST_SUBMISSION_CLOCK_SLACK_MS && createdAt <= givenUpAt + LOST_SUBMISSION_CLOCK_SLACK_MS;
}

/**
 * The run a cloud submission started when its answer was lost: the one run it
 * may have started (mayBeLostRun). A summary that does not say who submitted
 * it (an older website) is never taken: a teammate may have started the same
 * workflow, and Stop would then cancel their run. With two or more candidates
 * nothing says which one this request started, and none is taken.
 */
export function lostSubmissionRun(summaries: readonly LostRunCandidate[], lost: LostSubmission): string | null {
  const fresh = summaries.filter(summary => mayBeLostRun(summary, lost));
  return fresh.length === 1 ? fresh[0].id : null;
}
