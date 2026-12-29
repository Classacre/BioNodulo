// Nodes that are drawn on the canvas and are no step of their own: a note, a
// frame (a node of type "group") and a reroute dot. The engine leaves notes
// and frames out of a run (its UI_ONLY_NODE_TYPES) and runs a reroute as a
// plain pass-through that adds nothing of its own, so whatever counts, checks
// or runs "the steps of a workflow" leaves all three out here, through this
// one list.

/** The node types that only draw. */
export const DRAWING_ONLY_TYPES: readonly string[] = ['note', 'group', 'reroute'];

const DRAWING_ONLY = new Set(DRAWING_ONLY_TYPES);

/** Whether a node (or a node type) is drawn only and is no step of its own. */
export function isDrawingOnly(node: { type: string } | string): boolean {
  return DRAWING_ONLY.has(typeof node === 'string' ? node : node.type);
}
