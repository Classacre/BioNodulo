import { apiGetText } from '../../api/client';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow, WorkflowNode } from '../../types';
import { defaultsFor } from '../../utils';
import type { AppFileActionCopy } from '../../utils/appFileActionCopy';

export interface WorkspaceFileDropEvent {
  preventDefault: () => void;
  clientX: number;
  clientY: number;
  dataTransfer: Pick<DataTransfer, 'getData'>;
}

export interface WorkspaceFileDropDeps {
  objectInfo: ObjectInfo;
  canvasRef: { current: Pick<WorkflowCanvasRef, 'screenToFlowPosition'> | null };
  activeWorkflowRef: { current: Pick<Workflow, 'nodes'> };
  commitHistoryPatch: (patch: Pick<Workflow, 'nodes'>) => boolean;
  appFileActionCopy: Pick<AppFileActionCopy, 'fileTypeFallback' | 'error' | 'toast'>;
  handleImport: (workflow: Workflow) => void;
}

/** Drop handler of the main canvas: Workspace workflow files and Workspace data files. */
export function createWorkspaceFileDrop({
  objectInfo, canvasRef, activeWorkflowRef, commitHistoryPatch, appFileActionCopy, handleImport,
}: WorkspaceFileDropDeps) {
  return async (e: WorkspaceFileDropEvent) => {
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
      // Native React Flow screen->flow projection places the node exactly
      // under the drop point at any pan/zoom (no manual viewport math).
      const world = canvasRef.current?.screenToFlowPosition(e.clientX, e.clientY)
        ?? { x: e.clientX, y: e.clientY };
      const fileName = filePath.split(/[\\/]/).pop() || appFileActionCopy.fileTypeFallback;
      const newNode: WorkflowNode = {
        id: `input_file_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
        type: 'input_file',
        position: [Math.round(world.x), Math.round(world.y)],
        params: { ...defaultsFor(inputMeta), file: filePath },
        node_info: inputMeta,
        ui: { title: fileName },
      };
      if (!commitHistoryPatch({ nodes: [...activeWorkflowRef.current.nodes, newNode] })) return;
      toast.success(appFileActionCopy.toast.fileDropped, { message: fileName });
    }
  };
}
