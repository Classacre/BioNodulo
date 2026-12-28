// What the runs behind the previews on the canvas were made with. A run of
// selected steps leaves the previews of the other steps to an earlier run, and
// after a reload the fingerprints that tell an outdated result are only in the
// record of the run each preview comes from (GET /api/runs/{id}). Until they
// are read, and when they cannot be, nobody knows whether a preview is from
// before the last change: the step says so. Loaded with the first run.

import { atom, getDefaultStore } from 'jotai';
import { apiGet } from '../../api/client';
import { logError } from '../../state/logging';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { canvasRunAtom, getRuns, runsAtom, updateRun } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import { withReadableLinks } from '../../utils/workflowEdges';
import { workflowLinksHashes, workflowParamsHashes } from '../runFeedback/runResults';
import { olderInputsKnown, withTodaysNames } from '../workflow/olderInputs';

type Stored = Record<string, unknown>;

const store = getDefaultStore();

/** By node id: the previews that cannot be compared with the workflow as it is now. */
export const uncheckedPreviewsAtom = atom((get): ReadonlySet<string> => {
  const runs = new Map(get(runsAtom).map(run => [run.run_id, run]));
  return new Set(Object.values(get(nodePreviewsAtom)).filter(({ runId, nodeId }) => {
    const run = runs.get(runId);
    return run?.node_params_hash?.[nodeId] === undefined || run.node_links_hash?.[nodeId] === undefined;
  }).map(({ nodeId }) => nodeId));
});

/**
 * The fingerprints a run submitted before the page was loaded lost: the record
 * holds the workflow it ran, as it was sent, so its links can be in any form
 * the engine reads. Where one of them cannot be read, nothing is said about
 * the links. What the run did is told in any case, also without fingerprints.
 * `shaped` brings the workflow into the shape of an open tab.
 */
export function fingerprints(
  data: Stored, shaped: (workflow: Workflow) => Workflow = workflow => workflow,
): Pick<RunRecord, 'node_params_hash' | 'node_links_hash'> {
  const stored = data.workflow as Workflow | null | undefined;
  if (!Array.isArray(stored?.nodes)) return { node_params_hash: undefined };
  try {
    const { workflow: readable, dropped } = withReadableLinks(stored);
    const workflow = shaped(readable);
    return {
      node_params_hash: workflowParamsHashes(workflow),
      ...(Array.isArray(stored.edges) && dropped === 0 && { node_links_hash: workflowLinksHashes(workflow) }),
    };
  } catch (error) {
    logError('run.fingerprints', error);
    return { node_params_hash: undefined };
  }
}

/**
 * Runs whose record was asked for, once each: what the engine stored of a run
 * does not change. For its previews only the fingerprints are taken; the run
 * on the canvas is read as a whole, also when its fingerprints are here.
 */
export const askedRecords = new Map<string, 'fingerprints' | 'whole'>();

/** Those of them whose record did not come, or came too late to be taken as a whole. */
export const missingRecords = new Set<string>();

/** Runs of which only the fingerprints were taken: what else their record holds is still to be read when the canvas shows them. */
export const onlyFingerprints = new Set<string>();

/** Takes from a run's record what it was made with, and nothing else. */
export async function takeFingerprints(runId: string, data: Stored): Promise<void> {
  // An open tab holds a value under the name its input has today, once the catalogue is there.
  await olderInputsKnown;
  const found = fingerprints(data, withTodaysNames);
  // Deleted from the list, or read as a whole, meanwhile.
  const run = getRuns().find(item => item.run_id === runId);
  if (!run || run.node_params_hash || !found.node_params_hash) return;
  onlyFingerprints.add(runId);
  updateRun(runId, found);
}

async function readFingerprints(runId: string): Promise<void> {
  try {
    const data = await apiGet<Stored | null>(`/api/runs/${encodeURIComponent(runId)}`);
    if (data) await takeFingerprints(runId, data);
  } catch {
    // Gone from the history, or not to be reached: the preview stays unchecked.
    missingRecords.add(runId);
  }
}

/** A new snapshot: the engine can be reached again, so what did not come is asked for once more. */
export function askForMissingAgain(): void {
  missingRecords.forEach(runId => askedRecords.delete(runId));
  missingRecords.clear();
}

/** Asks once for the record of every run that a preview comes from and that lacks its fingerprints. */
export function completePreviewRuns(): void {
  const runs = new Map(getRuns().map(run => [run.run_id, run]));
  // The run on the canvas is read as a whole (storedRun.ts).
  const shown = store.get(canvasRunAtom)?.run_id;
  for (const { runId } of Object.values(store.get(nodePreviewsAtom))) {
    if (runId === shown || askedRecords.has(runId) || runs.get(runId)?.node_params_hash) continue;
    askedRecords.set(runId, 'fingerprints');
    void readFingerprints(runId);
  }
}
