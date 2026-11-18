import type { NodeMetadata, Workflow } from '../../types';
import { addNodesToActiveWorkflow, createNodeFromMeta } from './createNode';

export interface AddNodeFromPaletteDeps {
  meta: NodeMetadata;
  activeWorkflowRef: { current: Pick<Workflow, 'nodes' | 'edges'> };
  /** False once the history owner or document that built this entry was replaced. */
  isCurrentHistory: () => boolean;
  commitHistoryPatch: (patch: Partial<Pick<Workflow, 'nodes' | 'edges'>>) => boolean;
}

/** Command-palette "Add {Node}" action: the node goes to the middle of the visible canvas, selected. */
export function createAddNodeFromPalette({
  meta, activeWorkflowRef, isCurrentHistory, commitHistoryPatch,
}: AddNodeFromPaletteDeps) {
  return () => {
    if (!isCurrentHistory()) return;
    addNodesToActiveWorkflow({ activeWorkflowRef, commitHistoryPatch }, [createNodeFromMeta(meta, { select: true })]);
  };
}
