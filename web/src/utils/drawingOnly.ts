// Nodes that are drawn on the canvas and never run: a note, a frame (a node of
// type "group") and a reroute dot. The engine leaves them out of a run, so
// whatever counts, checks or runs "the steps of a workflow" leaves them out
// here, through this one list.

/** The node types that only draw. */
export const DRAWING_ONLY_TYPES: readonly string[] = ['note', 'group', 'reroute'];

const DRAWING_ONLY = new Set(DRAWING_ONLY_TYPES);

/** Whether a node (or a node type) is drawn only and never runs. */
export function isDrawingOnly(node: { type: string } | string): boolean {
  return DRAWING_ONLY.has(typeof node === 'string' ? node : node.type);
}
