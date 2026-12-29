// A node type dragged from the Nodes panel onto the canvas. The drag carries
// the node type id under its own data type, so the canvas can tell it from a
// Workspace file and nothing else (a text field, another app) takes it.

export const NODE_DRAG_TYPE = 'application/bionodulo-node-type';

/** Starts the drag of a node type; the canvas copies it, nothing is moved. */
export function startNodeDrag(dataTransfer: Pick<DataTransfer, 'setData' | 'effectAllowed'>, nodeType: string): void {
  dataTransfer.setData(NODE_DRAG_TYPE, nodeType);
  dataTransfer.effectAllowed = 'copy';
}

/** Whether a drag carries a node type (its data is unreadable until the drop). */
export function carriesNodeType(dataTransfer: Pick<DataTransfer, 'types'>): boolean {
  return Array.from(dataTransfer.types).includes(NODE_DRAG_TYPE);
}

/** The node type id a drop carries, or null. */
export function readNodeDrag(dataTransfer: Pick<DataTransfer, 'getData'>): string | null {
  return dataTransfer.getData(NODE_DRAG_TYPE).trim() || null;
}
