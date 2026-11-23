import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type SetStateAction,
} from 'react';
import { useAtomValue } from 'jotai';
import { submitCloudRun, submitLocalRun, type RunOptions } from '../../api/runs';
import { persistRunOnCloudTarget, RUN_TARGETS_KEY } from '../../features/runs/cloudRunTarget';
import { storedContentId } from '../../features/workflow/cloudSaveQueue';
import { workflowDocuments } from '../../features/workflow/documents';
import { offerLocalDraftImport } from '../../features/workflow/importLocalDrafts';
import { loadLocalWorkflows, LocalWorkflowWriter } from '../../features/workflow/localWorkflowStore';
import {
  createRequestId, emptyWorkflow, isHostedEditorBuild, normalizeWorkflow, workflowSaveKey, type OpenWorkflow,
} from '../../features/workflow/openWorkflow';
import { useCloudSaveNotices } from '../../features/workflow/useCloudSaveNotices';
import { useCloudWorkflows } from '../../features/workflow/useCloudWorkflows';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom } from '../../state/appAtoms';
import { toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { browserStorageKey, resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import { createWorkflowId } from '../../utils/workflowId';
import { useWorkflowValidation } from './useWorkflowValidation';

/**
 * The open workflow tabs: which are open, which one is on screen, and the
 * edits to them. Where they are kept (this browser, or the cloud rows of an
 * account and team), validation and run submission are wired in from their
 * own modules.
 */
export function useWorkflow() {
  const hosted = isHostedEditorBuild();
  const [boot] = useState(() => {
    workflowDocuments.reset();
    // Only a local editor opens the tabs stored in this browser. The hosted
    // editor's are cloud workflows, and that record is not its own to touch.
    const local = hosted || getMcpRuntime() ? null : loadLocalWorkflows();
    const tabs = local ?? { workflows: [emptyWorkflow()], activeIndex: 0 };
    for (const wf of tabs.workflows) workflowDocuments.markSaved(wf.id, workflowSaveKey(wf));
    return { tabs, local, localKeys: new Map((local?.workflows ?? []).map(wf => [wf.id, workflowSaveKey(wf)])) };
  });
  const [workflows, setWorkflows] = useState<OpenWorkflow[]>(boot.tabs.workflows);
  const [activeIndex, setActiveIndexState] = useState(boot.tabs.activeIndex);
  const selectionEpoch = useRef(0);
  const select = useCallback((next: SetStateAction<number>) => {
    selectionEpoch.current += 1;
    setActiveIndexState(next);
  }, []);
  const activeId = useRef(workflows[activeIndex]?.id);
  activeId.current = workflows[activeIndex]?.id;
  const current = useRef(workflows);
  current.current = workflows;
  // Ids given to tabs added since the last render, which `workflows` does not
  // list yet: two imports in one event must not share an id either.
  const addedTabIds = useRef(new Set<string>());
  useLayoutEffect(() => { addedTabIds.current.clear(); }, [workflows]);

  // Shared cloud editor: workflows live in the website DB instead of this
  // browser, and runs go to the cloud runner. The hosted build is one from its
  // first render; any other build learns it from /api/config.
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const editorMode = hosted || Boolean(cloudConfig?.editorMode);
  const runTargetsKey = browserStorageKey(RUN_TARGETS_KEY, resolveBrowserStorageScope(cloudConfig));
  const accountId = cloudConfig?.user?.id;
  const teamId = cloudConfig?.team?.id;

  // Tabs opened from this browser's record and unchanged since are local
  // history: a build that turns out to be a cloud editor must not hand them
  // to whichever account signs in.
  const isLocalHistory = useCallback((wf: OpenWorkflow) => boot.localKeys.get(wf.id) === workflowSaveKey(wf), [boot]);
  const resetValidation = useRef(() => {});
  const onOwnerChange = useCallback(() => resetValidation.current(), []);
  const cloud = useCloudWorkflows({
    editorMode, isLocalHistory, onOwnerChange,
    tabs: { workflows, activeIndex, setWorkflows, setActiveIndexState, setActiveIndex: select, selectionEpoch, activeId, current },
  });
  const { queue } = cloud;
  const isCurrentOwner = useCallback(() => !editorMode || queue.alive(), [editorMode, queue]);
  const { validation, resolveReport, validate, resolve, clearResolveReport, reset } = useWorkflowValidation(isCurrentOwner);
  resetValidation.current = reset;
  useCloudSaveNotices(cloud.saveStates, cloud.masked ? undefined : workflows[activeIndex]?.id, {
    retry: cloud.retryCloudSave, loadLatest: cloud.loadLatest, saveAsCopy: cloud.saveAsCopy,
  });

  // Local persistence (never in a cloud editor): written once edits pause, and
  // at once when the page is hidden or closed.
  const [writer] = useState(() => {
    let warned = false;
    return new LocalWorkflowWriter(ok => {
      workflowDocuments.setLocalSaveStatus(ok ? 'saved' : 'error');
      if (ok || warned) return;
      warned = true;
      toast.warning(i18n.t('localSave.failedTitle'), { message: i18n.t('localSave.failedMessage'), duration: 0 });
    }, boot.local);
  });
  useEffect(() => {
    if (editorMode) {
      writer.cancel();
      return;
    }
    writer.schedule(workflows, activeIndex);
    if (writer.hasPending) workflowDocuments.setLocalSaveStatus('saving');
  }, [workflows, activeIndex, editorMode, writer]);
  useEffect(() => {
    const stopListening = writer.listen();
    const unregister = workflowDocuments.onFlush(writer.flush);
    return () => {
      stopListening();
      unregister();
      writer.flush();
    };
  }, [writer]);

  // A document lives as long as its tab. A local tab seen for the first time
  // (its id was changed by joining a room) is as saved as it will ever be.
  useEffect(() => {
    if (cloud.scopeChanging) return;
    workflowDocuments.retain(new Set(workflows.map(wf => wf.id)));
    if (editorMode) return;
    for (const wf of workflows) {
      if (workflowDocuments.savedKey(wf.id) === undefined) workflowDocuments.markSaved(wf.id, workflowSaveKey(wf));
    }
  }, [workflows, editorMode, cloud.scopeChanging]);

  // Unsaved tabs: a cloud tab while its row does not hold its content, a local
  // tab while it differs from what was loaded, imported or last exported. In a
  // cloud editor without a known account nothing can be saved, so every tab
  // that holds work is unsaved.
  useSyncExternalStore(workflowDocuments.subscribe, workflowDocuments.getVersion);
  const dirtyKey = (cloud.signedOutWork ? workflows.filter(cloud.signedOutWork).map(wf => wf.id)
    : editorMode ? Object.keys(cloud.saveStates) : workflows.filter(wf => {
      const saved = workflowDocuments.savedKey(wf.id);
      return saved !== undefined && saved !== workflowSaveKey(wf);
    }).map(wf => wf.id)).join('\n');
  const dirtyIds = useMemo<ReadonlySet<string>>(() => new Set(dirtyKey ? dirtyKey.split('\n') : []), [dirtyKey]);

  /** The workflow was exported whole: a local tab holding exactly that has nothing unsaved. */
  const markSaved = useCallback((wf: Workflow) => {
    if (!editorMode && wf.id) workflowDocuments.markSaved(wf.id, workflowSaveKey(wf));
  }, [editorMode]);

  const setActiveIndex = useCallback((next: SetStateAction<number>) => {
    workflowDocuments.announceLeave();
    select(next);
  }, [select]);

  const setWorkflow = useCallback((index: number, updater: (w: Workflow) => Workflow) => {
    setWorkflows(prev => prev.map((w, i) => i === index ? normalizeWorkflow(updater(w)) : w));
  }, []);

  const updateWorkflow = useCallback((index: number, partial: Partial<Workflow>) => {
    setWorkflows(prev => prev.map((w, i) => i === index ? normalizeWorkflow({ ...w, ...partial }) : w));
  }, []);

  /**
   * Content the tab's collaboration room hands it: not an edit of this
   * person's. A room hands a tab its content every time it connects and every
   * time the tab comes back on screen, mostly the tab's own, in the room's
   * form. Only content that differs from what the tab holds marks the tab as
   * fed by its room, so a tab alone in its room is checked like any other.
   */
  const updateWorkflowFromRoom = useCallback((index: number, partial: Partial<Workflow>) => {
    const before = current.current[index];
    if (before && !workflowDocuments.isRoomFed(before.id)) {
      const held = workflowSaveKey(before);
      const handed = workflowSaveKey(normalizeWorkflow({ ...before, ...partial }));
      if (handed !== held && storedContentId(handed) !== storedContentId(held)) workflowDocuments.noteRoomContent(before.id);
    }
    updateWorkflow(index, partial);
  }, [updateWorkflow]);

  const appendTab = useCallback((added: OpenWorkflow) => {
    if (!editorMode) workflowDocuments.markSaved(added.id, workflowSaveKey(added));
    workflowDocuments.announceLeave();
    setWorkflows(prev => {
      select(prev.length);
      return [...prev, added];
    });
  }, [editorMode, select]);

  const addTab = useCallback(() => appendTab(emptyWorkflow()), [appendTab]);

  const addWorkflow = useCallback((wf: Workflow): string => {
    // Imported JSON can carry an existing server id, while converters can
    // assign the same placeholder id to repeated imports. Every cloud copy
    // needs its own client tab id until POST returns its distinct server id.
    // A local tab keeps its id (runs and recents refer to it) unless that id is
    // already open: the same file opened twice, or two converter imports.
    const taken = !wf.id || addedTabIds.current.has(wf.id) || current.current.some(open => open.id === wf.id);
    const added = normalizeWorkflow(editorMode ? { ...wf, id: createWorkflowId(),
      cloudPending: false, cloudRequestId: createRequestId() } : taken ? { ...wf, id: createWorkflowId() } : wf);
    addedTabIds.current.add(added.id);
    appendTab(added);
    return added.id;
  }, [editorMode, appendTab]);

  // Close several tabs in one update. Indices shift after every removal, so
  // tabs are identified by id, and the active workflow stays active unless it
  // was closed (then its nearest surviving neighbour, right first, takes over).
  const removeTabs = useCallback((closing: ReadonlySet<string>, isClosing: (wf: OpenWorkflow, index: number) => boolean) => {
    workflowDocuments.announceLeave();
    queue.close(closing);
    // Both updaters run in this order (workflows is declared first), so the
    // index updater sees the exact lists this removal produced. newIndex maps
    // each old position to its position after the removal, or -1.
    let newIndex: number[] = [];
    setWorkflows(prev => {
      const next: OpenWorkflow[] = [];
      newIndex = prev.map((wf, index) => (isClosing(wf, index) ? -1 : next.push(wf) - 1));
      // An empty editor is a local blank draft until New creates a server row.
      if (next.length === 0) next.push(emptyWorkflow());
      return next;
    });
    select(prev => {
      if ((newIndex[prev] ?? -1) >= 0) return newIndex[prev];
      for (let i = prev + 1; i < newIndex.length; i += 1) {
        if (newIndex[i] >= 0) return newIndex[i];
      }
      for (let i = Math.min(prev, newIndex.length) - 1; i >= 0; i -= 1) {
        if (newIndex[i] >= 0) return newIndex[i];
      }
      return 0;
    });
  }, [queue, select]);

  const closeTabs = useCallback((ids: readonly string[]) => {
    const closing = new Set(ids.filter(Boolean));
    if (closing.size === 0) return;
    removeTabs(closing, wf => closing.has(wf.id));
  }, [removeTabs]);

  const closeTab = useCallback((index: number) => {
    const closingId = workflows[index]?.id;
    if (closingId) removeTabs(new Set([closingId]), (_, position) => position === index);
  }, [workflows, removeTabs]);

  const reorderWorkflows = useCallback((from: number, to: number) => {
    setWorkflows(prev => {
      const next = [...prev];
      const [removed] = next.splice(from, 1);
      next.splice(to, 0, removed);
      return next;
    });
    select(prev => {
      if (prev === from) return to;
      if (from < to && prev > from && prev <= to) return prev - 1;
      if (from > to && prev < from && prev >= to) return prev + 1;
      return prev;
    });
  }, [select]);

  const { persistForRun, revisionForRun } = cloud;
  const submitRun = useCallback(async (wf: Workflow, options?: RunOptions) => {
    // The cloud editor's Run and the desktop's Run on Cloud go to the cloud
    // runner; dry-run previews are refused there, not sent to the local host.
    if (!editorMode && !options?.forceCloud) return submitLocalRun(wf, options);
    return submitCloudRun(wf, options, {
      ensureOwner: () => {
        if (editorMode && !queue.alive()) {
          throw new Error('The account or team changed. Run this workflow again from its original account.');
        }
      },
      // A desktop workflow has no cloud row of its own, so the desktop
      // remembers which row it created for it, and writes it for every run.
      persist: editorMode ? persistForRun : async target => ({ id: await persistRunOnCloudTarget(
        target, accountId && teamId ? { expectedUserId: accountId, expectedTeamId: teamId } : null, runTargetsKey) }),
      currentRevision: editorMode ? revisionForRun : undefined,
    });
  }, [editorMode, queue, persistForRun, revisionForRun, accountId, teamId, runTargetsKey]);

  // Workflows a signed-out visitor left in this browser are offered to the
  // first account that signs in to the hosted editor here.
  const importDraft = useRef(addWorkflow);
  importDraft.current = addWorkflow;
  const importOffered = useRef(false);
  const signedIn = Boolean(queue.scope) && cloud.restored;
  useEffect(() => {
    if (!hosted || !signedIn || importOffered.current) return;
    importOffered.current = true;
    offerLocalDraftImport(wf => { importDraft.current(wf); });
  }, [hosted, signedIn]);

  const { masked } = cloud;
  const activeWorkflow = masked ? cloud.hiddenWorkflow : workflows[activeIndex] || emptyWorkflow();
  return {
    workflows: masked ? [cloud.hiddenWorkflow] : workflows,
    activeIndex: masked ? 0 : activeIndex,
    activeWorkflow,
    dirtyIds, markSaved,
    validation: masked ? { valid: true, errors: [] } : validation,
    setWorkflow, updateWorkflow, updateWorkflowFromRoom, addTab, addWorkflow, closeTab, closeTabs, reorderWorkflows, setActiveIndex,
    addCloudWorkflow: cloud.addCloudWorkflow, openCloudWorkflow: cloud.openCloudWorkflow, newCloudWorkflow: cloud.newCloudWorkflow,
    saveCloudWorkflowNow: cloud.saveNow,
    cloudSaveStates: cloud.saveStates, retryCloudSave: cloud.retryCloudSave,
    // The two ways out of a save conflict, for whatever shows a tab's save status.
    loadLatest: cloud.loadLatest, saveAsCopy: cloud.saveAsCopy,
    setSharedWorkflow: cloud.setShared,
    validate, resolve, resolveReport: masked ? null : resolveReport, clearResolveReport, submitRun,
    cloudRestored: cloud.restored,
    cloudLoadError: cloud.loadError,
  };
}
