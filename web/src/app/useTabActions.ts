// What a person does to the workflow tabs themselves: a new tab, rename,
// duplicate, reorder, save (Ctrl+S), close and reopen. The close flow and the
// export formats a saved copy is written in load on first use.
import { useCallback, useMemo, useRef, type SetStateAction } from 'react';
import type { TFunction } from 'i18next';
import type { WorkflowTabsProps } from '../components/layout/WorkflowTabs';
import { foreignContent } from '../features/runs/foreignContent';
import { getClosedTabs, type ClosedTab } from '../features/workflow/closedTabs';
import type { TabCloseHost } from '../features/workflow/closeTabs';
import { workflowDocuments } from '../features/workflow/documents';
import { createNewWorkflowTab } from '../features/workflow/newWorkflowTab';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import { SAVED, type TabSave, type TabSaveState } from '../features/workflow/saveState';
import { logError } from '../state/logging';
import { toast } from '../state/notifications';
import type { Workflow } from '../types';
import type { BrowserStorageScope } from '../utils/browserStorageScope';
import { notifyCodeLoadFailure } from '../utils/codeLoadNotice';
import { duplicateWorkflow } from '../utils/duplicateWorkflow';
import { createWorkflowId } from '../utils/workflowId';

/**
 * Whether closing a tab keeps it as a downloaded copy: anything this browser
 * cannot keep once closed. A local tab is stored as it is edited unless its
 * write is still waiting; a cloud tab is kept when its row holds it. The tab
 * of a workflow a share link let this person into has no row of theirs: work
 * the shared session does not hold can only be kept as a file.
 */
export function keptAsDownload(editorMode: boolean) {
  return (state: TabSaveState, unkept: boolean) => (editorMode
    ? state === 'unsent' || (unkept && state === 'saved')
    : state !== 'pending');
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

/** What the tab actions hand out. Each keeps its identity for the life of the editor and acts on the tabs as they are when it is called. */
export interface TabActions {
  newTab: () => void;
  renameTab: (index: number, name: string) => void;
  duplicateTab: (index: number) => void;
  reorderTabs: (from: number, to: number) => void;
  /** Ctrl+S for one tab. */
  saveTab: (id: string) => Promise<void>;
  closeTabs: (ids: readonly string[]) => Promise<void>;
  /** The newest closed tab, or the remembered entry with this key. */
  reopenClosedTab: (key?: string) => Promise<void>;
}

export function useTabActions(input: TabActionsHost): TabActions {
  const latest = useRef(input);
  latest.current = input;
  return useMemo(() => {
    const newTab = () => createNewWorkflowTab(latest.current)();

    const renameTab = (index: number, name: string) => {
      latest.current.updateWorkflow(index, { name });
    };

    const duplicateTab = (index: number) => {
      const { workflowsRef, addWorkflow, t } = latest.current;
      const wf = workflowsRef.current[index];
      if (!wf) return;
      const copyId = addWorkflow(duplicateWorkflow(wf, createWorkflowId(), wf.name || t('common.untitled')), { distinctName: true });
      foreignContent.copy(wf.id, copyId);
    };

    const reorderTabs = (from: number, to: number) => {
      latest.current.reorderWorkflows(from, to);
    };

    // Ctrl+S: the local editor stores every tab as it is edited, so a person
    // asking to save gets a file; the cloud editor saves the row now.
    const saveLocalCopy = async (wf: Workflow, closing = false) => {
      workflowDocuments.flush();
      const { downloadWorkflowJson } = await import('../features/export/exportSpecs');
      const { filename, note } = downloadWorkflowJson(wf, closing);
      latest.current.markSaved(wf);
      toast.success(latest.current.t('workflowTabs.savedCopy', { name: filename }), { message: note });
    };
    const saveLocalCopies = async (wfs: readonly Workflow[]) => {
      workflowDocuments.flush();
      const { downloadWorkflowsArchive } = await import('../features/export/exportSpecs');
      const { filename, note } = downloadWorkflowsArchive(wfs);
      wfs.forEach(latest.current.markSaved);
      toast.success(latest.current.t('workflowTabs.savedCopy', { name: filename }), { message: note });
    };
    const saveTab = async (id: string) => {
      const { editorMode, workflowsRef, saveStateOf, isCloudRow, retryCloudSave, saveCloudWorkflowNow, t } = latest.current;
      const wf = workflowsRef.current.find(open => open.id === id);
      if (!wf) return;
      if (!editorMode) {
        await saveLocalCopy(wf);
        return;
      }
      // The row of a workflow a share link let this person into belongs to
      // another team: a save would be refused every time, so Ctrl+S keeps the
      // work the session does not hold as a file instead.
      const state = saveStateOf(id);
      if (state === 'unsent') {
        await saveLocalCopy(wf);
        return;
      }
      // What a save cannot do now is said instead: nobody is signed in, or
      // the row was overtaken or deleted (its tab menu has the way out).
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
    };

    // Every way of closing tabs (tab strip, its context menu, the palette and
    // the keys) closes a tab whose work is stored without a question, asks once
    // per batch about the others, and remembers what it closed. A local tab
    // that waits for its write is written; anything this browser cannot keep
    // once closed is kept as a downloaded copy. The close flow is read once its
    // code is there, so an edit made while it loads is part of what it closes.
    const closeTabs = async (ids: readonly string[]) => {
      const { closeWorkflowTabs } = await import('../features/workflow/closeTabs');
      const now = latest.current;
      const kept = keptAsDownload(now.editorMode);
      const host: TabCloseHost = {
        workflows: now.workflowsRef.current,
        scope: now.storageScope,
        t: now.t,
        cloud: now.editorMode,
        saveStateOf: now.saveStateOf,
        isCloudRow: now.isCloudRow,
        save: async (wf, state, unkept) => {
          if (kept(state, unkept)) await saveLocalCopy(wf, true);
          else if (!now.editorMode) workflowDocuments.flush();
          else if (state === 'conflict' || state === 'gone') await now.saveAsCopy(wf.id);
          else if (state !== 'signedOut') await now.saveCloudWorkflowNow(wf);
        },
        keptAsDownload: kept,
        saveCopies: saveLocalCopies,
        close: now.closeTabs,
        reopen: now.reopenTabs,
      };
      await closeWorkflowTabs(ids, host);
    };
    const reopenClosedTab = async (key?: string) => {
      const { storageScope, reopenTabs } = latest.current;
      const closed = getClosedTabs(storageScope);
      const entry = key ? closed.find(candidate => candidate.key === key) : closed[0];
      if (!entry) return;
      const { takeClosedTabs } = await import('../features/workflow/closedTabWrites');
      await reopenTabs(takeClosedTabs([entry.key], storageScope));
    };

    return { newTab, renameTab, duplicateTab, reorderTabs, saveTab, closeTabs, reopenClosedTab };
  }, []);
}

export interface TabStripInput {
  workflows: readonly Workflow[];
  activeIndex: number;
  /** Each tab's save state, by workflow id. */
  tabSaves: ReadonlyMap<string, TabSave>;
  setActiveIndex: (next: SetStateAction<number>) => void;
  actions: TabActions;
  t: TFunction;
}

export interface TabStrip {
  /** What the tab strip draws and does. */
  props: WorkflowTabsProps;
  /** Each open tab's name by workflow id. */
  names: Readonly<Record<string, string>>;
}

/**
 * The tab strip's tabs and handlers. The tabs are built anew when a tab opens,
 * closes, is renamed or changes its save state, not on an edit of its
 * workflow; the handlers keep their identity.
 */
export function useTabStrip({ workflows, activeIndex, tabSaves, setActiveIndex, actions, t }: TabStripInput): TabStrip {
  const namesKey = JSON.stringify(workflows.map(wf => [wf.id ?? '', wf.name || '']));
  const named = useMemo(() => (JSON.parse(namesKey) as Array<[string, string]>)
    .map(([id, name]) => [id, name || t('common.untitled')] as const), [namesKey, t]);
  const tabs = useMemo(() => named.map(([id, name]) => ({ id, name, save: tabSaves.get(id) ?? SAVED })), [named, tabSaves]);
  const names = useMemo(() => Object.fromEntries(named.filter(([id]) => id)), [named]);

  const workflowsRef = useRef(workflows);
  workflowsRef.current = workflows;
  // The close flow loads on first use: a close whose code cannot be fetched says so.
  const close = useCallback((ids: string[]) => {
    actions.closeTabs(ids).catch(err => {
      logError('workflowTabs.close', err);
      notifyCodeLoadFailure(err);
    });
  }, [actions]);
  const onClose = useCallback((index: number) => {
    const id = workflowsRef.current[index]?.id;
    if (id) close([id]);
  }, [close]);
  const onCloseMany = useCallback((ids: string[]) => { close(ids); }, [close]);

  const props = useMemo<WorkflowTabsProps>(() => ({
    tabs,
    active: activeIndex,
    onChange: setActiveIndex,
    onClose,
    onCloseMany,
    onAdd: actions.newTab,
    onRename: actions.renameTab,
    onDuplicate: actions.duplicateTab,
    onReorder: actions.reorderTabs,
  }), [tabs, activeIndex, setActiveIndex, onClose, onCloseMany, actions]);
  return { props, names };
}
