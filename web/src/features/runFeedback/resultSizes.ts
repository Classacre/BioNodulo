// How tall the results on each step are, for the canvas to make room for them
// (components/canvas/model/resultRoom.ts). measureResults.ts fills it in.
import { atom } from 'jotai';

export interface ResultSize {
  /** The step with its results, and without them. */
  height: number;
  rest: number;
}

/** A copied tab has the same node ids, so a size belongs to a node of one workflow. */
export const resultSizeKey = (workflowId: string, nodeId: string) => `${workflowId}\n${nodeId}`;

/** By `resultSizeKey`, with the id of the node on the canvas. A node that is out of sight keeps its entry. */
export const resultSizesAtom = atom<ReadonlyMap<string, ResultSize>>(new Map());
