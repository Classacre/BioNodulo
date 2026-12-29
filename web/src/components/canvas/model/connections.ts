// The rules a new link is checked against: cycles are refused, data types are
// only advised on.
import type { WorkflowEdge } from '../../../types';
import { typesCompatible } from '../../../utils/typeCompat';

/**
 * Why a link was refused, in the user's terms, or null when it is fine.
 *
 * Type checking used to silently grey out the port, which left people
 * reasonably concluding the editor was broken: "don't know why i can't connect
 * fastqc to multiqc". A refusal has to say what it refused and why.
 */
export function connectionTypeWarning(
  outType: string,
  inType: string,
  labels: { source: string; target: string },
): string | null {
  if (typesCompatible(outType, inType)) return null;
  return (
    `${labels.source} produces ${outType}, but ${labels.target} expects ${inType}. ` +
    `Connect it anyway if the tool accepts it — the run will report the real error if not.`
  );
}

/** Source node id to the ids of the nodes its edges lead to. */
export function adjacencyOf(edges: readonly WorkflowEdge[]): Map<string, string[]> {
  const map = new Map<string, string[]>();
  for (const e of edges) {
    const list = map.get(e.from.node);
    if (list) list.push(e.to.node); else map.set(e.from.node, [e.to.node]);
  }
  return map;
}

/**
 * Whether a link from `source` to `target` would close a cycle, that is,
 * whether `target` already reaches `source`. A workflow that is not a DAG
 * cannot execute at all, so unlike a type mismatch this is refused.
 */
export function wouldCreateCycle(adjacency: ReadonlyMap<string, readonly string[]>, source: string, target: string): boolean {
  const seen = new Set<string>();
  const queue = [target];
  while (queue.length) {
    const id = queue.pop()!;
    if (id === source) return true;
    if (seen.has(id)) continue;
    seen.add(id);
    const next = adjacency.get(id);
    if (next) queue.push(...next);
  }
  return false;
}
