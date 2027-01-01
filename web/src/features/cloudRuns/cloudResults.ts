// What a cloud run left on the steps: the list of it, how old it is, and the
// reads of it. They are for people who may see the results of the team, and kept
// until the step shows another run, another workflow is open or another person
// or team is signed in. Loaded with the results of a run.
import { atom, getDefaultStore, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudNodeOutputsAtom } from '../../state/cloudPreview';
import { canvasRunScopeAtom, isRunOf, runsAtom } from '../../state/runs';
import { CLOUD_PREVIEW_MAX_BYTES, type CloudPreviewOutput } from '../../utils/cloudPreview';
import { forgetReads, type ResultRead, type ResultSource } from '../runFeedback/resultReads';
import type { ResultKind } from '../runFeedback/resultKind';
import { staleNodes } from '../runFeedback/runResults';
import { cloudPreviewScopeAtom, readCloudOutput } from './readCloudOutput';
import { CLOUD_START_MAX_BYTES, pictureAddress, readCloudStart, teamOf } from './readCloudStart';

export interface CloudResults {
  runId: string;
  outputs: CloudPreviewOutput[];
}

// All entries are published anew with every update of a run and every edit, so
// a step compares its own by content and draws again only when that changed.
function sameResults(a: CloudResults | null, b: CloudResults | null): boolean {
  if (a === b) return true;
  return a !== null && b !== null && a.runId === b.runId && a.outputs.length === b.outputs.length
    && a.outputs.every((output, index) => JSON.stringify(output) === JSON.stringify(b.outputs[index]));
}

/**
 * What the last cloud run of the open workflow left of this step, for people
 * who may see it; else null, as where the desktop app ran the step here since.
 */
export const cloudResultsAtom = (nodeId: string): Atom<CloudResults | null> => selectAtom(atom(get => {
  const results = get(cloudPreviewScopeAtom) ? get(cloudNodeOutputsAtom)[nodeId] : undefined;
  if (!results) return null;
  const { workflow, editorMode } = get(canvasRunScopeAtom);
  if (editorMode) return results;
  for (const run of get(runsAtom)) {
    if (run.run_id === results.runId) break;
    if (run.options?.cloud !== true && isRunOf(run, workflow?.id) && run.execution_plan.includes(nodeId)) return null;
  }
  return results;
}), results => results, sameResults);

interface Age {
  stale: ReadonlySet<string>;
  /** The steps of which nobody can say it; null for all. */
  unchecked: ReadonlySet<string> | null;
}

/** By node id: which of these results are from before the last change to the workflow. */
export const cloudResultsAgeAtom = atom((get): Age => {
  const runId = Object.values(get(cloudNodeOutputsAtom))[0]?.runId;
  const run = get(runsAtom).find(item => item.run_id === runId);
  const none = new Set<string>();
  if (!run?.node_params_hash || !run.node_links_hash) return { stale: none, unchecked: null };
  const changed = staleNodes(run, get(canvasRunScopeAtom).workflow);
  return run.hashes_from_results ? { stale: none, unchecked: changed } : { stale: changed, unchecked: none };
});

/** A picture is read whole. A chat that shows the editor carries no bytes, so there it comes as text and has to be smaller. */
export const isTooLarge = (output: CloudPreviewOutput) => output.size > (getMcpRuntime() ? CLOUD_START_MAX_BYTES : CLOUD_PREVIEW_MAX_BYTES);

async function readPicture(runId: string, output: CloudPreviewOutput, signal: AbortSignal): Promise<ResultRead> {
  if (!getMcpRuntime()) return { url: URL.createObjectURL(await readCloudOutput(runId, output, signal, teamOf(output.key))) };
  const start = await readCloudStart(runId, output.key, CLOUD_START_MAX_BYTES, signal);
  if (!start) return { nameOnly: true };
  if (start.kind === 'none' && start.reason === 'too_large') return { tooLarge: true };
  const url = start.kind === 'image' ? pictureAddress(start) : null;
  return url ? { url } : { failed: '' };
}

async function readStart(runId: string, output: CloudPreviewOutput, kind: ResultKind, signal: AbortSignal): Promise<ResultRead> {
  const { HEAD_BYTES, headOf } = await import('../../components/canvas/previewStart');
  const start = await readCloudStart(runId, output.key, HEAD_BYTES, signal);
  if (start?.kind === 'text') return headOf(start.text, start.cut, output.name, kind);
  return start?.kind === 'none' && start.reason === 'empty' ? { empty: true } : { nameOnly: true };
}

const readKey = (scope: string | null, runId: string, output: CloudPreviewOutput) => (
  JSON.stringify([scope, runId, output.key, output.sha256]));

export function cloudSource(scope: string, runId: string, output: CloudPreviewOutput, kind: ResultKind): ResultSource {
  return {
    key: readKey(scope, runId, output), cloud: true,
    read: signal => (kind === 'image' ? readPicture(runId, output, signal) : readStart(runId, output, kind, signal)),
  };
}

const store = getDefaultStore();

/** The keys of all that the steps of the open workflow can show now. */
const presentAtom = atom((get): ReadonlySet<string> => {
  const scope = get(cloudPreviewScopeAtom);
  if (!scope) return new Set();
  return new Set(Object.values(get(cloudNodeOutputsAtom)).flatMap(({ runId, outputs }) => (
    outputs.map(output => readKey(scope, runId, output)))));
});

store.sub(presentAtom, () => forgetReads(store.get(presentAtom)));
