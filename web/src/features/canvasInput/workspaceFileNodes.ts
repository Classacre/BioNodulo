// What becomes of a file dragged onto the canvas from the Files panel and of a
// file pasted into the page. Loaded with the first of them
// (workspaceFileDrop.ts, useMediaPaste.ts), not with the editor.
import { apiGetText, apiPost } from '../../api/client';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/workspace';
import type { FlowPoint } from '../../components/canvas/canvasModel';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import { cloudFileName } from '../../utils/workflowFiles';
import { addNodesToActiveWorkflow, createNodeFromMeta, type ActiveWorkflowTarget } from './createNode';

/** A workflow file of the workspace: imported like any other. */
export async function openWorkspaceWorkflow(path: string, handleImport: (workflow: Workflow) => void): Promise<void> {
  try {
    const text = await apiGetText(`/api/workspace/file?path=${encodeURIComponent(path)}`);
    const wf = JSON.parse(text);
    if (wf && (wf.nodes || Array.isArray(wf))) {
      handleImport(wf);
    }
  } catch { /* ignore */ }
}

/**
 * Workspace file drop: spawn an input_file node wired to the path so the user
 * can drop e.g. a FASTQ and have it ready to feed into the first downstream
 * node. Lands at the drop location in world coords.
 */
export function addWorkspaceFile(path: string, position: FlowPoint, objectInfo: ObjectInfo, target: ActiveWorkflowTarget): void {
  const inputMeta = objectInfo['input_file'];
  if (!inputMeta) {
    toast.warning(i18n.t('workspace.missingInputFileForDrop'));
    return;
  }
  const fileName = cloudFileName(path).split(/[\\/]/).pop() || i18n.t('workspace.fileTypeFallback');
  const newNode = createNodeFromMeta(inputMeta, { position, select: true, title: fileName, params: { file: path } });
  if (!addNodesToActiveWorkflow(target, [newNode])) return;
  toast.success(i18n.t('workspace.fileDropped'), { message: fileName });
}

interface UploadedFile {
  path?: string;
  original_name?: string;
  content_type?: string;
}

/** Uploads pasted files to the workspace, each with an Input File node that reads it. */
export async function addPastedFiles(files: readonly File[], catalogue: ObjectInfo, pastedInto: ActiveWorkflowTarget): Promise<void> {
  const meta = catalogue.input_file;
  if (!meta) {
    toast.warning(i18n.t('workspace.missingInputFileForPaste'));
    return;
  }
  for (const file of files) {
    const form = new FormData();
    form.append('file', file, file.name || `pasted_${Date.now()}`);
    form.append('subdir', 'uploads');
    try {
      const data = await apiPost<UploadedFile>('/api/workspace/upload', undefined, { body: form });
      if (!data.path) throw new Error(i18n.t('workspace.uploadResponseMissingPath'));
      const node = createNodeFromMeta(meta, {
        select: true, title: data.original_name || meta.display_name, params: { file: data.path },
      });
      if (!addNodesToActiveWorkflow(pastedInto, [node])) return;
      toast.success(i18n.t('workspace.pastedFileAdded'), {
        message: `${data.original_name || file.name} (${data.content_type || i18n.t('workspace.fileTypeFallback')})`,
      });
    } catch (err) {
      toast.error(i18n.t('workspace.couldNotUploadPastedFile'), { message: err instanceof Error ? err.message : String(err) });
    }
  }
}
