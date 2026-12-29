import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import type { ObjectInfo, Workflow } from '../../types';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { addNodesToActiveWorkflow, createNodeFromMeta, type ActiveWorkflowTarget } from './createNode';
import { NODE_DRAG_TYPE, readNodeDrag } from './nodeDrag';

/** What the canvas takes when dropped on it: a workflow or a data file from the Files panel, a node type from the Nodes panel. */
const CANVAS_DROP_TYPES = ['application/bionodulo-workflow-path', 'application/bionodulo-workspace-file', NODE_DRAG_TYPE];

/** Drag-over handler of the main canvas: it accepts, as a copy, only what its drop handler takes. */
export function canvasDragOver(e: { preventDefault: () => void; dataTransfer: Pick<DataTransfer, 'types' | 'dropEffect'> }): void {
  if (!CANVAS_DROP_TYPES.some(type => e.dataTransfer.types.includes(type))) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = 'copy';
}

export interface WorkspaceFileDropEvent {
  preventDefault: () => void;
  clientX: number;
  clientY: number;
  dataTransfer: Pick<DataTransfer, 'getData'>;
}

export interface WorkspaceFileDropDeps extends ActiveWorkflowTarget {
  objectInfo: ObjectInfo;
  canvasRef: { current: Pick<WorkflowCanvasRef, 'screenToFlow'> | null };
  handleImport: (workflow: Workflow) => void;
}

/**
 * Drop handler of the main canvas: Workspace workflow files, Workspace data
 * files and node types dragged from the Nodes panel.
 */
export function createWorkspaceFileDrop({
  objectInfo, canvasRef, activeWorkflowRef, commitHistoryPatch, handleImport,
}: WorkspaceFileDropDeps) {
  return async (e: WorkspaceFileDropEvent) => {
    // Native React Flow screen->flow projection places a node exactly under
    // the drop point at any pan/zoom (no manual viewport math).
    const dropPoint = () => canvasRef.current?.screenToFlow({ x: e.clientX, y: e.clientY })
      ?? { x: e.clientX, y: e.clientY };
    const target = { activeWorkflowRef, commitHistoryPatch };
    // A node type from the Nodes panel lands where it was dropped.
    const nodeType = readNodeDrag(e.dataTransfer);
    if (nodeType) {
      e.preventDefault();
      const meta = objectInfo[nodeType];
      if (meta) addNodesToActiveWorkflow(target, [createNodeFromMeta(meta, { position: dropPoint(), select: true })]);
      return;
    }
    // A file from the Files panel: what a drag carries and where it was
    // dropped is read now, while the event lasts; the rest loads on first use.
    const workflowPath = e.dataTransfer.getData('application/bionodulo-workflow-path');
    const filePath = e.dataTransfer.getData('application/bionodulo-workspace-file');
    if (!workflowPath && !filePath) return;
    e.preventDefault();
    const position = dropPoint();
    await import('./workspaceFileNodes').then(
      unit => (workflowPath ? unit.openWorkspaceWorkflow(workflowPath, handleImport)
        : unit.addWorkspaceFile(filePath, position, objectInfo, target)),
      notifyCodeLoadFailure,
    );
  };
}
