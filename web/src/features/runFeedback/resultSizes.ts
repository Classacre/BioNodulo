// How tall the results on each step are, for the canvas to make room for them
// (components/canvas/model/resultRoom.ts). Measured where they are drawn: a
// picture or a table has its height only once it is there.
import { atom, getDefaultStore } from 'jotai';
import { canvasRunScopeAtom } from '../../state/runs';

export interface ResultSize {
  /** The step with its results, and without them. */
  height: number;
  rest: number;
}

/** The workflow whose results the steps show. */
export const resultsWorkflowIdAtom = atom(get => get(canvasRunScopeAtom).workflow?.id ?? '');

/** A copied tab has the same node ids, so a size belongs to a node of one workflow. */
export const resultSizeKey = (workflowId: string, nodeId: string) => `${workflowId}\n${nodeId}`;

/** By `resultSizeKey`, with the id of the node on the canvas. A node that is out of sight keeps its entry. */
export const resultSizesAtom = atom<ReadonlyMap<string, ResultSize>>(new Map());

let next: Map<string, ResultSize> | null = null;

/** All steps that are measured in one go change the canvas once. */
function note(key: string, size: ResultSize): void {
  const store = getDefaultStore();
  const known = (next ?? store.get(resultSizesAtom)).get(key);
  if (known ? known.height === size.height && known.rest === size.rest : size.height === size.rest) return;
  if (!next) {
    next = new Map(store.get(resultSizesAtom));
    queueMicrotask(() => {
      store.set(resultSizesAtom, next!);
      next = null;
    });
  }
  next.set(key, size);
}

/** Follows the height of `results`, the part of a step that holds what its last run left; `key` as in resultSizesAtom. */
export function watchResultSize(key: string, results: HTMLElement): () => void {
  const step = results.closest<HTMLElement>('.bio-node');
  if (!step || typeof ResizeObserver === 'undefined') return () => {};
  const measure = () => {
    const top = results.offsetTop - (results.offsetParent === step ? -step.clientTop : step.offsetTop);
    const end = top + results.offsetHeight;
    const below = step.offsetHeight - end;
    // A step that a person resized has a height of its own: its results may
    // fit into it, or hang out below it.
    const ownHeight = below < 0 || below > 2;
    note(key, results.offsetHeight === 0 ? { height: step.offsetHeight, rest: step.offsetHeight } : {
      height: Math.max(step.offsetHeight, end),
      rest: ownHeight ? Math.max(step.offsetHeight, top) : top + below,
    });
  };
  const observer = new ResizeObserver(measure);
  observer.observe(results);
  observer.observe(step);
  return () => observer.disconnect();
}
