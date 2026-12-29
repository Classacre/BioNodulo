// The pictures of a cloud run that stand on the steps. They come over the
// website's checked preview (readCloudOutput.ts), as bytes for an address that
// is good in this page only: a few at a time, only those somebody can see, and
// kept until the step shows another run, another workflow is open or another
// person or team is signed in. Loaded with the results of a run.
import { atom, getDefaultStore } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useMemo, useSyncExternalStore } from 'react';
import { useAtomValue } from 'jotai';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudNodeOutputsAtom } from '../../state/cloudPreview';
import { canvasRunScopeAtom, runsAtom } from '../../state/runs';
import { CLOUD_PREVIEW_MAX_BYTES, cloudPreviewKind, type CloudPreviewOutput } from '../../utils/cloudPreview';
import { staleNodes } from '../runFeedback/runResults';
import { cloudPreviewScopeAtom, readCloudOutput } from './readCloudOutput';

/** Read at the same time. */
const AT_ONCE = 2;
/** A picture has 2 MB at most: one that takes longer than this does not come any more. */
const TIME_LIMIT_MS = 60_000;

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

/** What the last cloud run of the open workflow left of this step, for people who may see it; else null. */
export function useCloudResults(nodeId: string): CloudResults | null {
  return useAtomValue(useMemo(() => selectAtom(
    atom(get => (get(cloudPreviewScopeAtom) ? get(cloudNodeOutputsAtom)[nodeId] ?? null : null)), results => results, sameResults,
  ), [nodeId]));
}

/** The pictures among them. A chat that shows the editor carries no bytes, so none stand on the steps there. */
export function picturesOf(results: CloudResults | null): CloudPreviewOutput[] {
  return results && !getMcpRuntime() ? results.outputs.filter(output => cloudPreviewKind(output) === 'image') : [];
}

export const isTooLarge = (output: CloudPreviewOutput) => output.size > CLOUD_PREVIEW_MAX_BYTES;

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

export interface CloudPicture {
  /** Its address in this page; missing when it could not be read. */
  url?: string;
  /** Then why. */
  reason?: string;
}

interface Wish {
  runId: string;
  output: CloudPreviewOutput;
  teamId: string;
  /** How many steps want it: a preview step shows the pictures of the step before it. */
  wanted: number;
}

const store = getDefaultStore();
const pictures = new Map<string, CloudPicture>();
const waiting = new Map<string, Wish>();
const reading = new Map<string, AbortController>();
const listeners = new Set<() => void>();

const pictureKey = (scope: string | null, runId: string, output: CloudPreviewOutput) => (
  JSON.stringify([scope, runId, output.key, output.sha256]));

function settle(key: string, controller: AbortController, picture: CloudPicture): void {
  if (reading.get(key) !== controller) return;
  reading.delete(key);
  pictures.set(key, picture);
  listeners.forEach(changed => changed());
  readNext();
}

function readNext(): void {
  for (const [key, { runId, output, teamId }] of waiting) {
    if (reading.size >= AT_ONCE) return;
    waiting.delete(key);
    const controller = new AbortController();
    reading.set(key, controller);
    const timer = setTimeout(() => {
      settle(key, controller, { reason: '' });
      controller.abort();
    }, TIME_LIMIT_MS);
    readCloudOutput(runId, output, controller.signal, teamId).then(
      // Nobody waits for the bytes of one that was given up: no address is made for them.
      blob => { if (reading.get(key) === controller) settle(key, controller, { url: URL.createObjectURL(blob) }); },
      (error: unknown) => settle(key, controller, { reason: error instanceof Error ? error.message : '' }),
    ).finally(() => clearTimeout(timer));
  }
}

function drop(key: string): void {
  const { url } = pictures.get(key) ?? {};
  if (url) URL.revokeObjectURL(url);
  pictures.delete(key);
}

/** The keys of all pictures the steps of the open workflow have now. */
const presentAtom = atom((get): ReadonlySet<string> => {
  const scope = get(cloudPreviewScopeAtom);
  if (!scope) return new Set();
  return new Set(Object.values(get(cloudNodeOutputsAtom)).flatMap(({ runId, outputs }) => (
    outputs.map(output => pictureKey(scope, runId, output)))));
});

store.sub(presentAtom, () => {
  const present = store.get(presentAtom);
  for (const key of [...pictures.keys()]) if (!present.has(key)) drop(key);
  for (const key of [...waiting.keys()]) if (!present.has(key)) waiting.delete(key);
  for (const [key, controller] of [...reading]) {
    if (present.has(key)) continue;
    reading.delete(key);
    controller.abort();
  }
  readNext();
});

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export interface CloudPictureSource {
  /** Undefined until it is there. */
  picture: CloudPicture | undefined;
  /** Asks for it; the returned function takes that back while it still waits its turn. */
  want: () => () => void;
  /** Asks again for one that could not be read. */
  again: () => void;
}

export function useCloudPicture(runId: string, output: CloudPreviewOutput): CloudPictureSource {
  const scope = useAtomValue(cloudPreviewScopeAtom);
  const teamId = useAtomValue(cloudConfigAtom)?.team?.id;
  const key = pictureKey(scope, runId, output);
  const picture = useSyncExternalStore(subscribe, () => pictures.get(key));
  return useMemo(() => {
    const want = () => {
      if (!teamId || pictures.has(key) || reading.has(key)) return () => {};
      const wish = waiting.get(key) ?? { runId, output, teamId, wanted: 0 };
      wish.wanted += 1;
      waiting.set(key, wish);
      readNext();
      return () => {
        wish.wanted -= 1;
        if (wish.wanted === 0 && waiting.get(key) === wish) waiting.delete(key);
      };
    };
    const again = () => {
      drop(key);
      listeners.forEach(changed => changed());
      want();
    };
    return { picture, want, again };
  }, [key, picture, runId, output, teamId]);
}
