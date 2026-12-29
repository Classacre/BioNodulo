import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { serializeSelection } from '../../components/canvas/clipboard';
import { toast } from '../../state/notifications';
import { listWorkflowSnippets, type WorkflowSnippet } from '../../state/workflowSnippets';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';

/**
 * The saved snippets of this storage scope, and inserting one: it is pasted
 * like a copy, at the pointer (or in the middle of the view), clear of the
 * nodes already there, selected, as one undo step.
 */
export function useInsertWorkflowSnippet({ storageScope, isCurrent, getCanvas }: {
  storageScope: BrowserStorageScope;
  /** False once the document or the storage owner the editor showed has changed. */
  isCurrent: () => boolean;
  getCanvas: () => WorkflowCanvasRef | null;
}) {
  const { t } = useTranslation();

  const list = useCallback((): WorkflowSnippet[] => (
    storageScope.mode === 'blocked' ? [] : listWorkflowSnippets(storageScope)
  ), [storageScope]);

  const insert = useCallback((id: string) => {
    if (storageScope.mode === 'blocked' || !isCurrent()) return;
    const snippet = listWorkflowSnippets(storageScope).find(entry => entry.id === id);
    const canvas = getCanvas();
    if (!snippet || !canvas) return;
    const payload = serializeSelection(snippet.nodes, snippet.edges, snippet.nodes.map(node => node.id));
    if (!payload) {
      toast.info(t('snippets.empty'), { message: snippet.name });
      return;
    }
    if (canvas.actions.paste(payload).length) toast.success(t('snippets.insertedTitle'), { message: snippet.name });
  }, [storageScope, isCurrent, getCanvas, t]);

  return { list, insert };
}
