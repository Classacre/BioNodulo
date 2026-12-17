// Saving the selection as a snippet: loaded when a person saves one, not with
// the editor.
import type { TFunction } from 'i18next';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { promptDialog } from '../../state/dialogs';
import { toast } from '../../state/notifications';
import { saveWorkflowSnippet } from '../../state/workflowSnippets';
import type { Workflow } from '../../types';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import '../../i18n/locales/en-surfaces/snippets';

export interface SnippetSave {
  workflow: Workflow;
  storageScope: BrowserStorageScope;
  /** The storage owner the save starts for, and the owner as it is now. */
  owner: object;
  ownerRef: { readonly current: object };
  canvas: WorkflowCanvasRef | null;
  t: TFunction;
}

/**
 * Saves the selected nodes of the open workflow, and the links between them,
 * as a snippet of this storage scope under a name the person gives. Nothing
 * is saved when the storage owner changed while the name was asked for.
 */
export async function saveSelectionAsSnippet({ workflow, storageScope, owner, ownerRef, canvas, t }: SnippetSave): Promise<void> {
  if (storageScope.mode === 'blocked') return;
  const selectedIds = canvas?.getSelectedNodeIds() ?? [];
  if (selectedIds.length === 0) {
    toast.info(t('snippets.selectAtLeastOne'));
    return;
  }
  const idSet = new Set(selectedIds);
  const nodes = workflow.nodes.filter(n => idSet.has(n.id));
  const edges = workflow.edges.filter(e => idSet.has(e.from.node) && idSet.has(e.to.node));
  const defaultName = nodes.length === 1
    ? t('snippets.singleDefaultName', { name: nodes[0].ui?.title || nodes[0].type })
    : t('snippets.multiDefaultName', { count: nodes.length });
  const name = await promptDialog({
    title: t('snippets.savePromptTitle'),
    message: t('snippets.savePromptMessage'),
    inputLabel: t('snippets.savePromptInputLabel'),
    defaultValue: defaultName,
  });
  if (!name || ownerRef.current !== owner) return;
  saveWorkflowSnippet({ name, nodes, edges }, storageScope);
  toast.success(t('snippets.savedTitle'), { message: t('snippets.savedMessage', { count: nodes.length }) });
}
