// Which result a step shows first because a person opened it there, also after
// the next run. It is how this person looks at the workflow and no part of it:
// it is kept in this browser, for the account and team the page acts for, by
// workflow and step, and marks nothing as changed. Where the browser stores
// nothing (the editor in a chat) it holds while the page is open.
import { atom, getDefaultStore, type Atom } from 'jotai';
import { browserStorageScopeAtom } from '../../state/ownership';
import { browserStorageKey, type BrowserStorageScope } from '../../utils/browserStorageScope';
import { workflowDocuments } from '../workflow/documents';
import { resultsWorkflowIdAtom } from './measureResults';
import { isShownKind, type ResultKind, type ShownKind } from './resultKind';
import { fileName } from './runResults';

export const RESULT_CHOICE_KEY = 'bionodulo.results.shownFirst.v1';
/** Choices kept; the one that was not used for longest goes first. */
export const RESULT_CHOICE_LIMIT = 400;

export interface ResultChoice {
  /** The name of the file, behind the folder it lies in. */
  place: string;
  kind: ShownKind;
  /** The output of the step that gave it, where the run says so. */
  output?: string;
}

interface Chosen { workflowId: string; nodeId: string; choice: ResultChoice }

const store = getDefaultStore();
/** Counted up with every choice, for the steps to look again. */
const choicesMadeAtom = atom(0);

const entryKey = (workflowId: string, nodeId: string) => JSON.stringify([workflowId, nodeId]);

/** What was read last, oldest use first. `raw` is what it was read from, or null when nothing is stored. */
let known: { identity: string; raw: string | null; chosen: Map<string, Chosen> } = { identity: '', raw: null, chosen: new Map() };

function parsed(raw: string | null): Map<string, Chosen> {
  const chosen = new Map<string, Chosen>();
  try {
    for (const [workflowId, nodeId, place, kind, output] of JSON.parse(raw ?? '[]') as unknown[][]) {
      if (typeof workflowId !== 'string' || typeof nodeId !== 'string' || typeof place !== 'string') continue;
      if (kind !== 'image' && kind !== 'table' && kind !== 'text') continue;
      const choice: ResultChoice = { place, kind, ...(typeof output === 'string' && { output }) };
      chosen.set(entryKey(workflowId, nodeId), { workflowId, nodeId, choice });
    }
  } catch { /* damaged: nobody chose anything */ }
  return chosen;
}

function choicesOf(scope: BrowserStorageScope): Map<string, Chosen> {
  const key = browserStorageKey(RESULT_CHOICE_KEY, scope);
  let raw: string | null = null;
  try {
    raw = key && localStorage.getItem(key);
  } catch { /* no storage: what is known here holds */ }
  // Another window may have written since. What could not be stored stays known here.
  if (known.identity !== scope.identity || known.raw !== raw) known = { identity: scope.identity, raw, chosen: parsed(raw) };
  return known.chosen;
}

function keep(scope: BrowserStorageScope, chosen: Map<string, Chosen>): void {
  const key = browserStorageKey(RESULT_CHOICE_KEY, scope);
  if (!key) return;
  const raw = JSON.stringify([...chosen.values()].map(({ workflowId, nodeId, choice }) => (
    [workflowId, nodeId, choice.place, choice.kind, ...(choice.output === undefined ? [] : [choice.output])])));
  try {
    localStorage.setItem(key, raw);
    known.raw = raw;
  } catch { /* full, or none: it holds while the page is open */ }
}

/** The choice for a step, which counts as used. A draft that got its row since is found by that. */
function choiceFor(scope: BrowserStorageScope, workflowId: string, nodeId: string): ResultChoice | null {
  const chosen = choicesOf(scope);
  const key = entryKey(workflowId, nodeId);
  let found = chosen.get(key);
  if (!found) {
    for (const [draftKey, entry] of chosen) {
      if (entry.nodeId !== nodeId || workflowDocuments.currentId(entry.workflowId) !== workflowId) continue;
      found = { ...entry, workflowId };
      chosen.delete(draftKey);
      break;
    }
  }
  if (!found) return null;
  chosen.delete(key);
  chosen.set(key, found);
  return found.choice;
}

/** What the person chose for this step of the open workflow; the same object until they choose again. */
export function resultChoiceAtom(nodeId: string): Atom<ResultChoice | null> {
  return atom(get => {
    get(choicesMadeAtom);
    return choiceFor(get(browserStorageScopeAtom), get(resultsWorkflowIdAtom), nodeId);
  });
}

const parts = (path: string) => path.split(/[\\/]/).filter(Boolean);
const placeOf = (path: string) => parts(path).slice(-2).join('/');

interface Candidate { path: string; kind: ResultKind; output?: string }

/** A person opened this result from the step. One that cannot stand on a step changes nothing. */
export function chooseResult(nodeId: string, { path, kind, output }: Candidate): void {
  const workflowId = store.get(resultsWorkflowIdAtom);
  if (!isShownKind(kind) || !workflowId) return;
  const scope = store.get(browserStorageScopeAtom);
  const chosen = choicesOf(scope);
  const key = entryKey(workflowId, nodeId);
  chosen.delete(key);
  chosen.set(key, { workflowId, nodeId, choice: { place: placeOf(path), kind, ...(output !== undefined && { output }) } });
  for (const oldest of chosen.keys()) {
    if (chosen.size <= RESULT_CHOICE_LIMIT) break;
    chosen.delete(oldest);
  }
  keep(scope, chosen);
  store.set(choicesMadeAtom, made => made + 1);
}

/**
 * Which of `results`, all of a kind a step shows, stands there first: the file
 * of the chosen name (of several the one in a folder of the same name), else
 * what the same output gave, else the first of the same kind, else the first.
 */
export function firstShown(results: readonly Candidate[], choice: ResultChoice | null): number {
  if (!choice) return 0;
  const { place, output, kind } = choice;
  const rules: ((result: Candidate) => boolean)[] = [
    ({ path }) => placeOf(path) === place,
    ({ path }) => fileName(path) === fileName(place),
    result => output !== undefined && result.output === output,
    result => result.kind === kind,
  ];
  for (const rule of rules) {
    const at = results.findIndex(rule);
    if (at >= 0) return at;
  }
  return 0;
}
