// What the last run left on a step, as one list: for the eye in its header, for
// what stands on the step and for the names of its files, after a run on this
// computer as after one in the cloud. A picture comes first, then a table, then
// any other text, a web page and what nobody can show. Loaded with the results
// of a run (components/canvas/NodeResults.tsx).
import { useMemo } from 'react';
import { atom, useAtomValue, useSetAtom, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { runsAtom } from '../../state/runs';
import { previewUrl } from '../../utils/nodePreview';
import type { CloudPreviewOutput } from '../../utils/cloudPreview';
import { cloudResultsAgeAtom, cloudResultsAtom, cloudSource, type CloudResults } from '../cloudRuns/cloudResults';
import { cloudPreviewScopeAtom } from '../cloudRuns/readCloudOutput';
import { uncheckedPreviewsAtom } from '../runs/previewRecords';
import { useOpenResult } from './openResult';
import { chooseResult } from './resultChoice';
import { inOrder, isShownKind, resultKind, type ResultKind, type ShownKind } from './resultKind';
import type { ResultRead, ResultSource } from './resultReads';
import { classifyOutput, fileName, nodeResultAtomFamily, outputText, samePath, stalePreviewsAtom } from './runResults';

export interface StepResult {
  key: string;
  /** The file behind the folder of its step; its last part is the name. */
  path: string;
  kind: ResultKind;
  /** In bytes, where it is known. */
  size?: number;
  /** The output of the step that gave it, where the run says so. */
  output?: string;
  /** The engine's page of the first lines of a file that is not known: it stands on the step and is no result. */
  standIn?: boolean;
  /** The step itself showed this page (local runs). Another one is only listed: it can need the files beside it. */
  shownByStep?: boolean;
  /** Where the browser reads a picture of a run on this computer. */
  src?: string;
  /** The result of a cloud run. */
  cloud?: CloudPreviewOutput;
  /** How its start, or a picture of a cloud run, is read; null where nothing is. */
  source: ResultSource | null;
  /** Opens it where its kind is shown, and makes it what the step shows first. `title`: what a page of the engine's own is called. */
  open: (title?: string) => void;
}

export type ShownResult = StepResult & { kind: ShownKind };

export interface StepResults {
  place: 'here' | 'cloud';
  runId: string;
  results: StepResult[];
}

interface LocalFile { path: string; kind: ResultKind; output?: string; shownByStep?: boolean; standIn?: boolean }
interface LocalResults { runId: string; files: LocalFile[]; retry?: number; headPage?: string }

/** The engine's page of the first lines of a file, which is a result itself or was one of an earlier step. */
const isMadeForAnyFile = (path: string) => /[\\/]_head_preview[\\/]/.test(path);

/**
 * The files the last run on this computer left on the step: its outputs, and a
 * plot or report it shows that is none of them. A run of other steps leaves the
 * results to an earlier run: then they are what the step has.
 */
function localResultsAtom(nodeId: string): Atom<LocalResults | null> {
  return selectAtom(atom((get): LocalResults | null => {
    const filesOf = (outputs: object | null | undefined): LocalFile[] => Object.entries(outputs ?? {})
      .filter(([, value]) => classifyOutput(value) === 'path')
      .map(([output, value]) => ({ path: outputText(value), kind: resultKind(outputText(value)), output }));
    const result = get(nodeResultAtomFamily(nodeId));
    const preview = get(nodePreviewsAtom)[nodeId];
    const own = filesOf(result?.outputs);
    const runId = own.length > 0 ? result?.runId : preview?.runId;
    if (!runId) return null;
    const run = get(runsAtom).find(item => item.run_id === runId);
    const files: LocalFile[] = [];
    const outputs = own.length > 0 ? own : filesOf(run?.node_outputs?.[nodeId]);
    const add = (file: LocalFile) => { if (!files.some(known => samePath(known.path, file.path))) files.push(file); };
    if (preview?.runId !== runId) {
      outputs.forEach(add);
      return { runId, files };
    }
    const shown = run?.previews?.[nodeId] ?? preview.path;
    const shows = (path: string) => {
      if (!isMadeForAnyFile(path)) add(outputs.find(output => samePath(output.path, path)) ?? { path, kind: resultKind(path) });
    };
    // In a loop the outputs can be those of the pass before the one that shows its pictures now.
    [...preview.pictures ?? [], preview.path].filter(path => resultKind(path) === 'image').forEach(shows);
    outputs.forEach(add);
    [preview.path, shown].forEach(shows);
    const headPage = isMadeForAnyFile(shown) ? shown : undefined;
    if (files.length === 0 && headPage) files.push({ path: headPage, kind: 'text', standIn: true });
    return {
      runId, retry: preview.retry, headPage,
      files: files.map(file => (samePath(file.path, shown) ? { ...file, shownByStep: true } : file)),
    };
  }), results => results, (a, b) => JSON.stringify(a) === JSON.stringify(b));
}

interface LastResults { cloud: Atom<CloudResults | null>; local: Atom<LocalResults | null> }
const atomsOf = new WeakMap<object, LastResults>();

/** What both kinds of runs left, once for the eye, the names and the frame of a step; forgotten with its result (forgetNodeResultAtoms). */
function lastResultsAtoms(nodeId: string): LastResults {
  const step = nodeResultAtomFamily(nodeId);
  let atoms = atomsOf.get(step);
  if (!atoms) atomsOf.set(step, atoms = { cloud: cloudResultsAtom(nodeId), local: localResultsAtom(nodeId) });
  return atoms;
}

async function readLocal(file: { src: string; path: string; kind: ResultKind; page?: string }, signal: AbortSignal): Promise<ResultRead> {
  const { readLocalStart } = await import('../../components/canvas/previewStart');
  return readLocalStart(file, signal);
}

/** The results of a step in the order in which it shows them; null when the last run left none. */
export function useStepResults(nodeId: string): StepResults | null {
  const atoms = lastResultsAtoms(nodeId);
  const cloud = useAtomValue(atoms.cloud);
  const local = useAtomValue(atoms.local);
  const scope = useAtomValue(cloudPreviewScopeAtom);
  const openCloudResult = useSetAtom(cloudPreviewSelectionAtom);
  const openResult = useOpenResult();
  return useMemo(() => {
    if (cloud && scope) {
      const { runId } = cloud;
      return {
        place: 'cloud', runId, results: inOrder(cloud.outputs.map((output): StepResult => {
          const kind = resultKind(output.name);
          return {
            key: output.key, path: output.key, kind, size: output.size, cloud: output,
            source: isShownKind(kind) ? cloudSource(scope, runId, output, kind) : null,
            open: () => { chooseResult(nodeId, { path: output.key, kind }); openCloudResult({ runId, output, scope }); },
          };
        })),
      };
    }
    if (!local || local.files.length === 0) return null;
    const { runId, retry, headPage } = local;
    const files = inOrder(local.files);
    const pictures = files.filter(({ kind }) => kind === 'image').map(({ path }) => path);
    return {
      place: 'here', runId, results: files.map((file): StepResult => {
        const { path, kind } = file;
        const src = previewUrl({ runId, nodeId, path, retry });
        const page = headPage && !file.standIn ? previewUrl({ runId, nodeId, path: headPage, retry }) : undefined;
        return {
          ...file, key: path, ...(kind === 'image' && { src }),
          source: kind === 'table' || kind === 'text' ? { key: `here ${src}`, read: signal => readLocal({ src, path, kind, page }, signal) } : null,
          open: title => {
            chooseResult(nodeId, file);
            openResult({ runId, nodeId, path, pictures, retry }, page ? headPage : null, title);
          },
        };
      }),
    };
    // openResult only sets state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cloud, local, scope, nodeId, openCloudResult]);
}

/** Those that stand on the step, one at a time. */
export const shownOnStep = (found: StepResults): ShownResult[] => (
  found.results.filter((result): result is ShownResult => isShownKind(result.kind)));

/** The web page the step has a button for, where nothing of it can stand there. */
export const pageOnStep = ({ place, results }: StepResults): StepResult | undefined => (
  results.find(({ kind, shownByStep }) => kind === 'page' && (place === 'cloud' || shownByStep)));

/** Results of the same name (a loop, a step that writes folders) are told apart by the folder in front of it. */
export function labelsOf(results: readonly Pick<StepResult, 'path'>[]): string[] {
  const names = results.map(({ path }) => fileName(path));
  return results.map(({ path }, index) => (
    names.filter(name => name === names[index]).length > 1 ? path.split(/[\\/]/).filter(Boolean).slice(-2).join('/') : names[index]));
}

/** Whether what stands on the step is from before the last change, and whether nobody can say so. */
export function useResultsAge(nodeId: string, place: StepResults['place'], runId: string): { stale: boolean; unchecked: boolean } {
  const ageAtom = useMemo(() => selectAtom(atom(get => {
    if (place === 'cloud') {
      const { stale, unchecked } = get(cloudResultsAgeAtom);
      return [stale.has(nodeId), unchecked?.has(nodeId) ?? true];
    }
    if (get(nodePreviewsAtom)[nodeId]) {
      const stale = get(stalePreviewsAtom).has(nodeId);
      return [stale, !stale && get(uncheckedPreviewsAtom).has(nodeId)];
    }
    const result = get(nodeResultAtomFamily(nodeId));
    const run = get(runsAtom).find(item => item.run_id === runId);
    const stale = result?.runId === runId && result.stale;
    return [stale, !stale && run?.node_params_hash?.[nodeId] === undefined];
  }), age => age, (a, b) => String(a) === String(b)), [nodeId, place, runId]);
  const [stale, unchecked] = useAtomValue(ageAtom);
  return { stale, unchecked };
}
