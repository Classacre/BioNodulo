import { newNodePosition } from '../../state/canvasViewport';
import type { NodeMetadata, Workflow, WorkflowNode } from '../../types';
import { defaultsFor } from '../../utils';

export interface AddNodeFromPaletteDeps {
  meta: NodeMetadata;
  activeWorkflowRef: { current: Pick<Workflow, 'nodes'> };
  /** False once the history owner or document that built this entry was replaced. */
  isCurrentHistory: () => boolean;
  commitHistoryPatch: (patch: Pick<Workflow, 'nodes'>) => boolean;
}

/** Command-palette "Add {Node}" action: drop the node at the centre of the visible canvas. */
export function createAddNodeFromPalette({
  meta, activeWorkflowRef, isCurrentHistory, commitHistoryPatch,
}: AddNodeFromPaletteDeps) {
  return () => {
    if (!isCurrentHistory()) return;
    const [x, y] = newNodePosition();
    const newNode: WorkflowNode = {
      id: `${meta.id}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      type: meta.id,
      position: [Math.round(x), Math.round(y)],
      params: defaultsFor(meta),
      node_info: meta,
      ui: { title: meta.display_name },
    };
    commitHistoryPatch({ nodes: [...activeWorkflowRef.current.nodes, newNode] });
  };
}
