import { useCallback, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { promptDialog } from '../../state/dialogs';
import { toast } from '../../state/notifications';
import { saveWorkflowSnippet } from '../../state/workflowSnippets';
import type { Workflow } from '../../types';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';

/**
 * Saves the selected nodes of the open workflow, and the links between them,
 * as a snippet of this storage scope under a name the person gives. Nothing
 * is saved when the storage owner changed while the name was asked for.
 */
export function useSaveWorkflowSnippet({ workflow, storageScope, owner, ownerRef, getCanvas }: {
  workflow: Workflow;
  storageScope: BrowserStorageScope;
  /** The storage owner the save starts for, and the owner as it is now. */
  owner: object;
  ownerRef: { readonly current: object };
  getCanvas: () => WorkflowCanvasRef | null;
}): () => Promise<void> {
  const { t } = useTranslation();
  const latest = useRef({ workflow, storageScope, owner, t });
  latest.current = { workflow, storageScope, owner, t };

  return useCallback(async () => {
    const { workflow: open, storageScope: scope, owner: startedFor, t: tr } = latest.current;
    if (scope.mode === 'blocked') return;
    const selectedIds = getCanvas()?.getSelectedNodeIds() ?? [];
    if (selectedIds.length === 0) {
      toast.info(tr('snippets.selectAtLeastOne'));
      return;
    }
    const idSet = new Set(selectedIds);
    const snippetNodes = open.nodes.filter(n => idSet.has(n.id));
    const snippetEdges = open.edges.filter(e => idSet.has(e.from.node) && idSet.has(e.to.node));
    const defaultName = snippetNodes.length === 1
      ? tr('snippets.singleDefaultName', { name: snippetNodes[0].ui?.title || snippetNodes[0].type })
      : tr('snippets.multiDefaultName', { count: snippetNodes.length });
    const name = await promptDialog({
      title: tr('snippets.savePromptTitle'),
      message: tr('snippets.savePromptMessage'),
      inputLabel: tr('snippets.savePromptInputLabel'),
      defaultValue: defaultName,
    });
    if (!name || ownerRef.current !== startedFor) return;
    saveWorkflowSnippet({ name, nodes: snippetNodes, edges: snippetEdges }, scope);
    toast.success(tr('snippets.savedTitle'), { message: tr('snippets.savedMessage', { count: snippetNodes.length }) });
  }, [getCanvas, ownerRef]);
}
