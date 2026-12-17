// What a person does to the workflow tabs themselves: a new tab, rename,
// duplicate, reorder, save (Ctrl+S), close and reopen. The close flow and the
// export formats a saved copy is written in load on first use.
import { useCallback } from 'react';
import type { TFunction } from 'i18next';
import { foreignContent } from '../features/runs/foreignContent';
import { getClosedTabs, type ClosedTab } from '../features/workflow/closedTabs';
import type { TabCloseHost } from '../features/workflow/closeTabs';
import { workflowDocuments } from '../features/workflow/documents';
import { createNewWorkflowTab } from '../features/workflow/newWorkflowTab';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import type { TabSaveState } from '../features/workflow/saveState';
import { toast } from '../state/notifications';
import type { Workflow } from '../types';
import type { BrowserStorageScope } from '../utils/browserStorageScope';
import { duplicateWorkflow } from '../utils/duplicateWorkflow';
import { createWorkflowId } from '../utils/workflowId';

/**
 * Whether closing a tab keeps it as a downloaded copy: anything this browser
 * cannot keep once closed. A local tab is stored as it is edited unless its
 * write is still waiting; a cloud tab is kept when its row holds it.
 */
export function keptAsDownload(editorMode: boolean) {
  return (state: TabSaveState, unkept: boolean) => (editorMode ? unkept && state === 'saved' : state !== 'pending');
}

export interface TabActionsHost {
  editorMode: boolean;
  /** The open tabs as they are now. */
  workflowsRef: { current: readonly OpenWorkflow[] };
  storageScope: BrowserStorageScope;
  saveStateOf: (id: string) => TabSaveState;
  isCloudRow: (id: string) => boolean;
  markSaved: (workflow: Workflow) => void;
  saveCloudWorkflowNow: (workflow: OpenWorkflow) => Promise<unknown>;
  retryCloudSave: (id: string) => void;
  saveAsCopy: (id: string) => Promise<unknown>;
  addTab: () => unknown;
  newCloudWorkflow: () => Promise<unknown>;
  addWorkflow: (workflow: Workflow, options?: { distinctName?: boolean }) => string;
  updateWorkflow: (index: number, partial: Partial<Workflow>) => void;
  reorderWorkflows: (from: number, to: number) => void;
  closeTabs: TabCloseHost['close'];
  reopenTabs: (entries: readonly ClosedTab[]) => Promise<void>;
  t: TFunction;
}

export function useTabActions({
  editorMode, workflowsRef, storageScope, saveStateOf, isCloudRow, markSaved, saveCloudWorkflowNow, retryCloudSave, saveAsCopy,
  addTab, newCloudWorkflow, addWorkflow, updateWorkflow, reorderWorkflows, closeTabs, reopenTabs, t,
}: TabActionsHost) {
  const newTab = createNewWorkflowTab({ editorMode, newCloudWorkflow, addTab });

  const renameTab = useCallback((index: number, name: string) => {
    updateWorkflow(index, { name });
  }, [updateWorkflow]);

  const duplicateTab = useCallback((index: number) => {
    const wf = workflowsRef.current[index];
    if (!wf) return;
    const copyId = addWorkflow(duplicateWorkflow(wf, createWorkflowId(), wf.name || t('common.untitled')), { distinctName: true });
    foreignContent.copy(wf.id, copyId);
  }, [workflowsRef, addWorkflow, t]);

  const reorderTabs = useCallback((from: number, to: number) => {
    reorderWorkflows(from, to);
  }, [reorderWorkflows]);

  // Ctrl+S: the local editor stores every tab as it is edited, so a person
  // asking to save gets a file; the cloud editor saves the row now.
  const saveLocalCopy = useCallback(async (wf: Workflow) => {
    workflowDocuments.flush();
    const { downloadWorkflowJson } = await import('../features/export/exportSpecs');
    const filename = downloadWorkflowJson(wf);
    markSaved(wf);
    toast.success(t('workflowTabs.savedCopy', { name: filename }));
  }, [markSaved, t]);
  const saveLocalCopies = useCallback(async (wfs: readonly Workflow[]) => {
    workflowDocuments.flush();
    const { downloadWorkflowsArchive } = await import('../features/export/exportSpecs');
    const filename = downloadWorkflowsArchive(wfs);
    wfs.forEach(markSaved);
    toast.success(t('workflowTabs.savedCopy', { name: filename }));
  }, [markSaved, t]);
  const saveTab = useCallback(async (id: string) => {
    const wf = workflowsRef.current.find(open => open.id === id);
    if (!wf) return;
    if (!editorMode) {
      await saveLocalCopy(wf);
      return;
    }
    // What a save cannot do now is said instead: nobody is signed in, or
    // the row was overtaken or deleted (its tab menu has the way out).
    const state = saveStateOf(id);
    if (state === 'signedOut' || state === 'conflict' || state === 'gone') {
      toast.warning(t(state === 'signedOut' ? 'workflowTabs.save.signedOut'
        : state === 'conflict' ? 'workflowTabs.save.conflict' : 'workflowTabs.save.gone'));
      return;
    }
    // A draft whose row is not there yet is created now.
    if (!isCloudRow(id)) {
      retryCloudSave(id);
      return;
    }
    try {
      await saveCloudWorkflowNow(wf);
      toast.success(t('workflowTabs.savedToCloud'));
    } catch (error) {
      toast.error(t('cloudSave.failedTitle'), { message: error instanceof Error ? error.message : String(error) });
    }
  }, [editorMode, workflowsRef, saveLocalCopy, saveStateOf, isCloudRow, retryCloudSave, saveCloudWorkflowNow, t]);

  // Every way of closing tabs (tab strip, its context menu, the palette and
  // the keys) closes a tab whose work is stored without a question, asks once
  // per batch about the others, and remembers what it closed. A local tab
  // that waits for its write is written; anything this browser cannot keep
  // once closed is kept as a downloaded copy.
  const closeTabsAsked = async (ids: readonly string[]) => {
    const kept = keptAsDownload(editorMode);
    const host: TabCloseHost = {
      workflows: workflowsRef.current,
      scope: storageScope,
      t,
      cloud: editorMode,
      saveStateOf,
      isCloudRow,
      save: async (wf, state, unkept) => {
        if (kept(state, unkept)) await saveLocalCopy(wf);
        else if (!editorMode) workflowDocuments.flush();
        else if (state === 'conflict' || state === 'gone') await saveAsCopy(wf.id);
        else if (state !== 'signedOut') await saveCloudWorkflowNow(wf);
      },
      keptAsDownload: kept,
      saveCopies: saveLocalCopies,
      close: closeTabs,
      reopen: reopenTabs,
    };
    const { closeWorkflowTabs } = await import('../features/workflow/closeTabs');
    await closeWorkflowTabs(ids, host);
  };
  const reopenClosedTab = async (key?: string) => {
    const closed = getClosedTabs(storageScope);
    const entry = key ? closed.find(candidate => candidate.key === key) : closed[0];
    if (!entry) return;
    const { takeClosedTabs } = await import('../features/workflow/closedTabWrites');
    await reopenTabs(takeClosedTabs([entry.key], storageScope));
  };

  return { newTab, renameTab, duplicateTab, reorderTabs, saveTab, closeTabs: closeTabsAsked, reopenClosedTab };
}
