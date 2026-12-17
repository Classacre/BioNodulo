// Pasting a file (an image, a recording, any file blob on the clipboard) with
// Ctrl+V outside a text field uploads it to the workspace and adds an Input
// File node that reads it, in the middle of the view, selected. The canvas
// paste command leaves a clipboard that holds files to this listener.
import { useEffect, useRef } from 'react';
import { apiPost } from '../../api/client';
import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import type { ObjectInfo } from '../../types';
import { addNodesToActiveWorkflow, createNodeFromMeta, type ActiveWorkflowTarget } from './createNode';

interface UploadedFile {
  path?: string;
  original_name?: string;
  content_type?: string;
}

/** The files on a paste aimed at the page, not at a field that takes text. */
function pastedFiles(event: ClipboardEvent): File[] {
  const target = event.target as HTMLElement | null;
  if (target) {
    const tag = target.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable) return [];
  }
  const files: File[] = [];
  for (const item of Array.from(event.clipboardData?.items ?? [])) {
    if (item.kind !== 'file') continue;
    const file = item.getAsFile();
    if (file) files.push(file);
  }
  return files;
}

export function useMediaPaste({ objectInfo, target }: { objectInfo: ObjectInfo; target: ActiveWorkflowTarget }): void {
  const latest = useRef({ objectInfo, target });
  latest.current = { objectInfo, target };
  useEffect(() => {
    const handler = async (event: ClipboardEvent) => {
      const files = pastedFiles(event);
      if (files.length === 0) return;
      event.preventDefault();
      // The history of the tab the paste was made in: a tab switched to during the upload refuses the add.
      const { objectInfo: catalogue, target: pastedInto } = latest.current;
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
    };
    window.addEventListener('paste', handler);
    return () => window.removeEventListener('paste', handler);
  }, []);
}
