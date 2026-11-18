import { apiGetText } from '../../api/client';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import type { AppFileActionCopy } from '../../utils/appFileActionCopy';
import { addNodesToActiveWorkflow, createNodeFromMeta } from './createNode';
import { readNodeDrag } from './nodeDrag';

export interface WorkspaceFileDropEvent {
  preventDefault: () => void;
  clientX: number;
  clientY: number;
  dataTransfer: Pick<DataTransfer, 'getData'>;
}

export interface WorkspaceFileDropDeps {
  objectInfo: ObjectInfo;
  canvasRef: { current: Pick<WorkflowCanvasRef, 'screenToFlow'> | null };
  activeWorkflowRef: { current: Pick<Workflow, 'nodes' | 'edges'> };
  commitHistoryPatch: (patch: Partial<Pick<Workflow, 'nodes' | 'edges'>>) => boolean;
  appFileActionCopy: Pick<AppFileActionCopy, 'fileTypeFallback' | 'error' | 'toast'>;
  handleImport: (workflow: Workflow) => void;
}

/**
 * Drop handler of the main canvas: Workspace workflow files, Workspace data
 * files and node types dragged from the Nodes panel.
 */
export function createWorkspaceFileDrop({
  objectInfo, canvasRef, activeWorkflowRef, commitHistoryPatch, appFileActionCopy, handleImport,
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
        toast.warning(appFileActionCopy.error.missingInputFileForDrop);
        return;
      }
      const fileName = filePath.split(/[\\/]/).pop() || appFileActionCopy.fileTypeFallback;
      const newNode = createNodeFromMeta(inputMeta, {
        position: dropPoint(), select: true, title: fileName, params: { file: filePath },
      });
      if (!addNodesToActiveWorkflow(target, [newNode])) return;
      toast.success(appFileActionCopy.toast.fileDropped, { message: fileName });
    }
  };
}
