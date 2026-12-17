import { apiGetText } from '../../api/client';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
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
    // Workflow JSON drop: import the workflow into the active tab.
    const workflowPath = e.dataTransfer.getData('application/bionodulo-workflow-path');
    if (workflowPath) {
      e.preventDefault();
      try {
        const text = await apiGetText(`/api/workspace/file?path=${encodeURIComponent(workflowPath)}`);
        const wf = JSON.parse(text);
        if (wf && (wf.nodes || Array.isArray(wf))) {
          handleImport(wf);
        }
      } catch { /* ignore */ }
      return;
    }
    // Workspace file drop: spawn an input_file node wired to the path so
    // the user can drop e.g. a FASTQ and have it ready to feed into the
    // first downstream node. Lands at the drop location in world coords.
    const filePath = e.dataTransfer.getData('application/bionodulo-workspace-file');
    if (filePath) {
      e.preventDefault();
      const inputMeta = objectInfo['input_file'];
      if (!inputMeta) {
        toast.warning(i18n.t('workspace.missingInputFileForDrop'));
        return;
      }
      const fileName = filePath.split(/[\\/]/).pop() || i18n.t('workspace.fileTypeFallback');
      const newNode = createNodeFromMeta(inputMeta, {
        position: dropPoint(), select: true, title: fileName, params: { file: filePath },
      });
      if (!addNodesToActiveWorkflow(target, [newNode])) return;
      toast.success(i18n.t('workspace.fileDropped'), { message: fileName });
    }
  };
}
