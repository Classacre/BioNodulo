import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type SetStateAction,
} from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { submitCloudRun, submitLocalRun, type RunOptions } from '../../api/runs';
import { CloudRunSubmissionError, cloudWriteContext } from '../../api/website';
import { forgetNodeResultAtoms } from '../../features/runFeedback/runResults';
import { noteOthersTurn, takeOthersTurns } from '../../features/auditLog/othersTurns';
import { auditFlags, saveMarks } from '../../features/auditLog/saveMarks';
import { noteEntries, untilLogged } from '../../features/auditLog/untilLogged';
import { foreignContent, noteForeignContent } from '../../features/runs/foreignContent';
import type { ClosedTab } from '../../features/workflow/closedTabs';
import { storedContentId } from '../../features/workflow/cloudSaveQueue';
import { workflowDocuments } from '../../features/workflow/documents';
import { offerLocalDraftImport } from '../../features/workflow/importLocalDrafts';
import { loadLocalWorkflows, LocalWorkflowWriter } from '../../features/workflow/localWorkflowStore';
import {
  createRequestId, emptyWorkflow, normalizeWorkflow, noteDroppedLinks, workflowSaveKey, type OpenWorkflow,
} from '../../features/workflow/openWorkflow';
import { isHostedEditorBuild } from '../../hostedBuild';
import { cloudSaveState, isStored, localSaveState, type TabSave, type TabSaveState } from '../../features/workflow/saveState';
import { useCloudSaveNotices } from '../../features/workflow/useCloudSaveNotices';
import { useLocalSaveNotices } from '../../features/workflow/useLocalSaveNotices';
import { useCloudWorkflows } from '../../features/workflow/useCloudWorkflows';
import { cloudAccount } from '../../auth/authStorage';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { cloudConfigAtom } from '../../state/appAtoms';
import { collabGuestWorkAtom, collabRoom, collabRoomIdAtom, type CollabGuestWork } from '../../state/collabSession';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { forgetNodeStatusAtoms } from '../../state/runs';
import type { Workflow } from '../../types';
import { browserStorageKey, resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import { withReadableLinks } from '../../utils/workflowEdges';
import { createWorkflowId } from '../../utils/workflowId';
import { distinctWorkflowName } from '../../utils/workflowNaming';
import { queueContentOpened } from './useQueueMode';
import { rebaseEdit } from './rebaseEdit';
import { useWorkflowValidation } from './useWorkflowValidation';

const NO_SAVES: ReadonlyMap<string, TabSave> = new Map();

/**
 * Whether the work in a share-link guest's tab is not in the shared session.
 * Either the room said so while the tab was bound to it, or the tab holds
 * something else than what it and the room last agreed on. Nothing else in the
 * editor knows: the tab has no row of its own and nothing of it is stored here.
 */
export function guestWorkUnsent(work: CollabGuestWork | null, wf: Workflow): boolean {
  if (!work || work.id !== wf.id) return false;
  return 'sent' in work ? !work.sent : work.key !== workflowSaveKey(wf);
}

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
    // The tabs come back with what they took from elsewhere still marked.
    foreignContent.reload();
    // Only a local editor opens the tabs stored in this browser. The hosted
    // editor's are cloud workflows, and that record is not its own to touch.
    const local = hosted || getMcpRuntime() ? null : loadLocalWorkflows();
    const tabs = local ?? { workflows: [emptyWorkflow()], activeIndex: 0 };
    for (const wf of tabs.workflows) workflowDocuments.markSaved(wf.id, workflowSaveKey(wf));
    workflowDocuments.setLocalSaveStatus('saved', local?.savedAt);
    return { tabs, local, localKeys: new Map((local?.workflows ?? []).map(wf => [wf.id, workflowSaveKey(wf)])) };
  });
  // A development build calls the initializer above twice and keeps the first
  // result, while the documents heard of the second: they are told again
  // which tabs the editor opened with, so those count as stored.
  useLayoutEffect(() => {
    for (const wf of boot.tabs.workflows) {
      if (workflowDocuments.savedKey(wf.id) === undefined) workflowDocuments.markSaved(wf.id, workflowSaveKey(wf));
    }
  }, [boot]);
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
  const { resolveReport, validate, resolve, clearResolveReport, reset } = useWorkflowValidation(isCurrentOwner);
  resetValidation.current = reset;
  useCloudSaveNotices(cloud.saveStates, cloud.masked ? undefined : workflows[activeIndex]?.id, {
    retry: cloud.retryCloudSave, loadLatest: cloud.loadLatest, saveAsCopy: cloud.saveAsCopy,
  });

  // Local persistence (never in a cloud editor): written once edits pause, and
  // at once when the page is hidden or closed. What a write stored is the
  // saved state of those tabs: a local tab is saved as soon as it is stored.
  // A tab whose workflow another window of the editor stored a newer version
  // of is marked (the documents' conflict flag) until it takes that version
  // or writes its own as a copy; one that is no longer behind holds what the
  // record holds.
  const [writer] = useState(() => {
    let warned = false;
    const localWriter: LocalWorkflowWriter = new LocalWorkflowWriter(ok => {
      if (ok) {
        for (const wf of localWriter.written?.workflows ?? []) {
          workflowDocuments.markSaved(wf.id, workflowSaveKey(wf));
          saveMarks.saved(wf.id, saveMarks.of(wf.id));
        }
      }
      workflowDocuments.setLocalSaveStatus(ok ? 'saved' : 'error', ok ? Date.now() : undefined);
      if (ok || warned) return;
      warned = true;
      toast.warning(i18n.t('localSave.failedTitle'), { message: i18n.t('localSave.failedMessage'), duration: 0 });
    }, boot.local, behind => {
      for (const wf of current.current) {
        if (behind.has(wf.id)) {
          workflowDocuments.setConflicted(wf.id);
          continue;
        }
        const held = localWriter.heldKey(wf.id);
        if (workflowDocuments.isConflicted(wf.id) && held !== undefined) workflowDocuments.markSaved(wf.id, held);
      }
    }, (replaced, savedAt) => {
      const taken = new Set(replaced.filter(([, now]) => workflowDocuments.takenByOthers.lostBy(now).lost).map(([, now]) => now.id));
      import('../../features/versions/keepReplaced').then(unit => unit.keepReplaced(replaced, savedAt, taken))
        .catch((error: unknown) => logError('versions.keepReplaced', error));
      const ofAssistant = new Set(replaced.map(([, now]) => now.id).filter(id => saveMarks.of(id).assistant));
      const turns = takeOthersTurns();
      noteEntries(import('../../features/auditLog/logReplaced').then(unit => unit.logReplaced(replaced, ofAssistant, turns))
        .catch((error: unknown) => logError('auditLog.logReplaced', error)));
    });
    return localWriter;
  });
  useEffect(() => {
    if (editorMode) {
      writer.cancel();
      return;
    }
    writer.schedule(workflows, activeIndex);
    // A refused write stays the status until a write goes through.
    if (writer.hasPending && !writer.failed) workflowDocuments.setLocalSaveStatus('saving');
  }, [workflows, activeIndex, editorMode, writer]);
  useEffect(() => {
    const stopListening = writer.listen();
    const unregister = workflowDocuments.onFlush(writer.flush);
    const unregisterApart = workflowDocuments.onSetApart(id => (live.current.editorMode ? live.current.queue.setApart(id) : writer.setApart()));
    return () => {
      stopListening();
      unregister();
      unregisterApart();
      writer.flush();
    };
  }, [writer]);

  // A document lives as long as its tab.
  useEffect(() => {
    if (cloud.scopeChanging) return;
    workflowDocuments.retain(new Set(workflows.map(wf => wf.id)));
  }, [workflows, cloud.scopeChanging]);

  // Unsaved tabs: a cloud tab while its row does not hold its content, a local
  // tab while this browser does not hold it (until the write that follows an
  // edit, an import or a new tab) unless it was exported as it is. In a cloud
  // editor without a known account nothing can be saved, so every tab that
  // holds work is unsaved.
  useSyncExternalStore(workflowDocuments.subscribe, workflowDocuments.getVersion);
  // A guest's tab of the workflow a share link let them into is the team's, saved by its team.
  const inviteSession = useAtomValue(cloudInviteSessionAtom);
  const guestRoomId = inviteSession && !inviteSession.member ? inviteSession.workflowId : null;
  // Work of theirs the shared session does not hold is unsaved like any other.
  const guestWork = useAtomValue(collabGuestWorkAtom);
  const unsentGuestTab = editorMode && guestRoomId
    ? workflows.find(wf => wf.id === guestRoomId && guestWorkUnsent(guestWork, wf))?.id ?? null : null;
  const dirtyKey = [...(cloud.signedOutWork ? workflows.filter(cloud.signedOutWork).map(wf => wf.id)
    : editorMode ? Object.keys(cloud.saveStates)
      : workflows.filter(wf => workflowDocuments.savedKey(wf.id) !== workflowSaveKey(wf)).map(wf => wf.id)),
  ...(unsentGuestTab ? [unsentGuestTab] : [])].join('\n');
  const dirtyIds = useMemo<ReadonlySet<string>>(() => new Set(dirtyKey ? dirtyKey.split('\n') : []), [dirtyKey]);

  // What each tab says about its work (see saveState.ts).
  useSyncExternalStore(workflowDocuments.subscribeStatus, workflowDocuments.getStatusVersion);
  const { signedOutWork, saveStates: cloudStates } = cloud;
  // Built anew only when some tab's state changed, not on every edit.
  const savesKey = JSON.stringify(workflows.map(wf => [
    wf.id,
    wf.id === unsentGuestTab ? 'unsent'
      : editorMode ? cloudSaveState(cloudStates[wf.id], Boolean(signedOutWork?.(wf)))
        : localSaveState(dirtyIds.has(wf.id), workflowDocuments.localSaveStatus(), workflowDocuments.isConflicted(wf.id)),
    workflowDocuments.savedAt(wf.id) ?? null,
  ]));
  const tabSaves = useMemo<ReadonlyMap<string, TabSave>>(() => new Map(
    (JSON.parse(savesKey) as Array<[string, TabSaveState, number | null]>).map(([id, state, savedAt]) => [id, {
      state, where: !editorMode ? 'local' : id === guestRoomId ? 'shared' : 'cloud', savedAt: savedAt ?? undefined,
    }]),
  ), [savesKey, editorMode, guestRoomId]);

  // The save state of a tab as it is now, not as last rendered: what closing
  // a tab and leaving the page read after a flush.
  const live = useRef({ editorMode, queue: cloud.queue, signedOutWork, guestRoomId });
  live.current = { editorMode, queue: cloud.queue, signedOutWork, guestRoomId };
  const saveStateOf = useCallback((id: string): TabSaveState => {
    const wf = current.current.find(item => item.id === id);
    if (!wf) return 'saved';
    const now = live.current;
    // From the store, not from the last render: it has to be true at the
    // moment the tab is closed or the page is left.
    if (now.editorMode && id === now.guestRoomId
      && guestWorkUnsent(getDefaultStore().get(collabGuestWorkAtom), wf)) return 'unsent';
    if (now.editorMode) return cloudSaveState(now.queue.getStates()[id], Boolean(now.signedOutWork?.(wf)));
    return localSaveState(workflowDocuments.savedKey(id) !== workflowSaveKey(wf), workflowDocuments.localSaveStatus(),
      workflowDocuments.isConflicted(id));
  }, []);

  // Leaving the page asks only while some tab holds work that is not stored
  // once the waiting local write is done.
  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      workflowDocuments.flush();
      if (current.current.every(wf => isStored(saveStateOf(wf.id)))) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [saveStateOf]);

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
    // A tab named after a room it joins keeps what was marked on it.
    const before = current.current[index];
    if (before && partial.id && partial.id !== before.id) foreignContent.rename(before.id, partial.id);
    setWorkflows(prev => prev.map((w, i) => i === index ? normalizeWorkflow({ ...w, ...partial }) : w));
  }, []);

  /**
   * An edit of this person's, made from the tab as last drawn: what it
   * changed is applied onto the tab as it is when the edit lands, so a change
   * that reached the tab in between (from its room, or a write that ended on
   * a timer) is kept rather than replaced by a list made without it.
   */
  const editWorkflow = useCallback((index: number, partial: Partial<Workflow>) => {
    const base = current.current[index];
    if (!base) return;
    setWorkflows(prev => prev.map(w => (w.id === base.id ? normalizeWorkflow({ ...w, ...rebaseEdit(partial, base, w) }) : w)));
  }, []);

  /**
   * Content the tab's collaboration room hands it: not an edit of this
   * person's. A room hands a tab its content every time it connects and every
   * time the tab comes back on screen, mostly the tab's own, in the room's
   * form. Only content that differs from what the tab holds marks the tab as
   * fed by its room, so a tab alone in its room is checked like any other;
   * content that changes what a run does is not run by a queue mode until this
   * person presses Run. None of it is an undo step of this person's.
   *
   * `change` is applied to the tab of that id as it is when the change lands:
   * two changes that arrive before the tab is drawn again both stand. What
   * the tab is checked against is the tab as last drawn, with this change.
   */
  const updateWorkflowFromRoom = useCallback((id: string, change: (tab: Workflow) => Partial<Workflow>) => {
    const before = current.current.find(w => w.id === id);
    if (before) {
      const roomFed = workflowDocuments.isRoomFed(before.id);
      // Nothing is left to learn from comparing a tab that is fed and marked already.
      if (roomFed && foreignContent.has(before.id)) foreignContent.mark(before.id);
      else {
        const next = normalizeWorkflow({ ...before, ...change(before) });
        noteForeignContent(before, next);
        if (!roomFed) {
          const held = workflowSaveKey(before);
          const handed = workflowSaveKey(next);
          if (handed !== held && storedContentId(handed) !== storedContentId(held)) workflowDocuments.noteRoomContent(before.id);
        }
      }
    }
    setWorkflows(prev => prev.map(w => {
      if (w.id !== id) return w;
      const next = normalizeWorkflow({ ...w, ...change(w) });
      // Heard once more when React runs this again: the same change of the same tab.
      workflowDocuments.noteRoomChange(id, w, next);
      // The website knows who saves, and not that it holds this.
      if (!live.current.editorMode) noteOthersTurn(id, w, next);
      else if (workflowDocuments.isRoomFed(id) && workflowSaveKey(w) !== workflowSaveKey(next)) saveMarks.note(id, 'others');
      return next;
    }));
  }, []);

  /**
   * Brings every open tab into the shape a workflow has when it opens now: the
   * editor learned something about its steps after the tab opened. That is no
   * edit: a tab that was saved stays saved, and no queue mode runs it.
   */
  const normalizeAgain = useCallback(() => {
    for (const wf of current.current) {
      const next = normalizeWorkflow(wf);
      if (next === wf) continue;
      const held = workflowSaveKey(wf);
      const key = workflowSaveKey(next);
      if (boot.localKeys.get(wf.id) === held) boot.localKeys.set(wf.id, key);
      if (workflowDocuments.savedKey(wf.id) === held && !workflowDocuments.isConflicted(wf.id)) {
        workflowDocuments.markSaved(wf.id, key, workflowDocuments.updatedAt(wf.id));
      }
      queue.noteConversion(wf.id, wf, next);
      queueContentOpened(wf.id);
    }
    setWorkflows(prev => {
      const next = prev.map(wf => normalizeWorkflow(wf));
      return next.some((wf, index) => wf !== prev[index]) ? next : prev;
    });
  }, [boot, queue]);

  const appendTab = useCallback((added: OpenWorkflow, show = true) => {
    workflowDocuments.announceLeave();
    setWorkflows(prev => {
      if (show) select(prev.length);
      return [...prev, added];
    });
  }, [select]);

  // `show: false` leaves the tab on screen there. Showing that one again after
  // this call would not do: the new tab is selected when the list is drawn.
  const addTab = useCallback((options?: { show?: boolean }) => {
    const blank = emptyWorkflow();
    appendTab({ ...blank, name: distinctWorkflowName(blank.name, current.current.map(open => open.name || '')) }, options?.show !== false);
  }, [appendTab]);

  // Imported JSON can carry an existing server id, while converters can
  // assign the same placeholder id to repeated imports. Every cloud copy
  // needs its own client tab id until POST returns its distinct server id.
  // A local tab keeps its id (runs and recents refer to it) unless that id is
  // already open: the same file opened twice, or two converter imports.
  const tabFor = useCallback((wf: Workflow): OpenWorkflow => {
    const taken = !wf.id || addedTabIds.current.has(wf.id) || current.current.some(open => open.id === wf.id);
    const added = normalizeWorkflow(editorMode ? { ...wf, id: createWorkflowId(),
      cloudPending: false, cloudRequestId: createRequestId() } : taken ? { ...wf, id: createWorkflowId() } : wf);
    addedTabIds.current.add(added.id);
    return added;
  }, [editorMode]);

  /**
   * Opens a workflow in a new tab and returns the tab's id. With
   * `distinctName`, a name another open tab has gets " (2)", " (3)": an
   * import of a file opened before, a duplicate.
   */
  const addWorkflow = useCallback((wf: Workflow, options: { distinctName?: boolean } = {}): string => {
    const name = options.distinctName && wf.name
      ? distinctWorkflowName(wf.name, current.current.map(open => open.name || '')) : wf.name;
    const { workflow, dropped } = withReadableLinks(name === wf.name ? wf : { ...wf, name });
    const added = tabFor(workflow);
    appendTab(added);
    noteDroppedLinks(added.id, added.name, dropped);
    return added.id;
  }, [tabFor, appendTab]);

  /**
   * Opens closed tabs again at the places they had, as far as the strip still
   * reaches: content in a tab of its own, a cloud workflow from its row. One
   * tab reopened is shown; a batch brought back by Undo leaves the open tab
   * on screen. Each comes back at the camera it was left at. An entry whose
   * workflow could not be read back is named in a message.
   */
  const reopenTabs = useCallback(async (entries: readonly ClosedTab[]) => {
    const keepId = entries.length > 1 ? activeId.current : undefined;
    const ordered = [...entries].sort((a, b) => a.index - b.index);
    const places = new Map<string, number>();
    const added: OpenWorkflow[] = [];
    for (const entry of ordered) {
      let id = entry.id;
      if (entry.workflow) {
        const tab = tabFor(entry.workflow);
        added.push(tab);
        id = tab.id;
        foreignContent.opened(entry.id, id);
      } else if (entry.content || !await cloud.openCloudWorkflow(entry.id)) {
        toast.error(i18n.t('workflowTabs.reopenFailed', { name: entry.name }));
        continue;
      }
      if (entry.viewport) workflowDocuments.setViewport(id, entry.viewport);
      places.set(id, entry.index);
    }
    if (places.size === 0) return;
    writer.broughtBackTabs(places.keys());
    const showId = keepId ?? [...places.keys()].pop();
    workflowDocuments.announceLeave();
    let shown = -1;
    setWorkflows(prev => {
      const placed = new Set(places.keys());
      const next = [...prev, ...added].filter(wf => !placed.has(wf.id));
      for (const [id, index] of places) {
        const wf = [...prev, ...added].find(item => item.id === id);
        if (wf) next.splice(Math.min(index, next.length), 0, wf);
      }
      shown = next.findIndex(wf => wf.id === showId);
      return next;
    });
    select(prev => (shown >= 0 ? shown : prev));
  }, [tabFor, cloud, activeId, select, writer]);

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
    // The run marks of nodes no open tab holds any more are dropped; a tab
    // opened again gets its marks back from the run list.
    const kept = new Set(current.current.filter(wf => !closing.has(wf.id)).flatMap(wf => wf.nodes.map(node => node.id)));
    const gone = current.current.filter(wf => closing.has(wf.id))
      .flatMap(wf => wf.nodes.map(node => node.id)).filter(nodeId => !kept.has(nodeId));
    forgetNodeStatusAtoms(gone);
    forgetNodeResultAtoms(gone);
    removeTabs(closing, wf => closing.has(wf.id));
  }, [removeTabs]);

  /**
   * The version of local tab `id` another window of the editor stored, which
   * this window takes from here on; null, said to the person, when the other
   * window closed that workflow meanwhile: then this tab's own content is
   * stored again.
   */
  const takeOtherWindowsVersion = useCallback((id: string): OpenWorkflow | null => {
    const theirs = writer.takeElsewhere(id);
    if (!theirs) toast.info(i18n.t('workflowTabs.otherWindowClosed'));
    return theirs;
  }, [writer]);

  /**
   * Tab `id` shows the other window's version: what it held is one Undo away,
   * and the tab's open room gets it. It is opened, not edited, so no queue
   * mode runs it for that, and a mark the other window gave it comes along.
   */
  const showOtherWindowsVersion = useCallback((id: string, theirs: OpenWorkflow) => {
    const mine = current.current.find(wf => wf.id === id);
    foreignContent.opened(id);
    queueContentOpened(id);
    workflowDocuments.contentReplaced(id, mine);
    workflowDocuments.markSaved(id, workflowSaveKey(theirs));
    setWorkflows(prev => prev.map(wf => (wf.id === id ? theirs : wf)));
    if (getDefaultStore().get(collabRoomIdAtom) === id) collabRoom.current?.replaceWorkflow(theirs);
    if (mine) void import('../../features/workflow/frameReplaced').then(({ frameIfRebuilt }) => frameIfRebuilt(mine, theirs)).catch(() => {});
  }, []);

  /** A local tab whose workflow another window stored a newer version of takes that version; false when there is none to take. */
  const loadFromOtherWindow = useCallback(async (id: string): Promise<boolean> => {
    const theirs = takeOtherWindowsVersion(id);
    if (!theirs) return false;
    showOtherWindowsVersion(id, theirs);
    return true;
  }, [takeOtherWindowsVersion, showOtherWindowsVersion]);

  /**
   * The local way out of another window's newer version that keeps this tab's
   * content: a new tab with it, and this tab takes that version. When the
   * other window closed the workflow meanwhile there is nothing to keep apart:
   * the tab keeps its content and no copy is made.
   */
  const keepMineAsCopy = useCallback(async (id: string) => {
    const mine = current.current.find(wf => wf.id === id);
    if (!mine) return;
    const theirs = takeOtherWindowsVersion(id);
    if (!theirs) return;
    const copyId = addWorkflow({
      ...mine, id: createWorkflowId(), name: i18n.t('cloudSave.copyName', { name: mine.name || i18n.t('common.untitled') }),
    });
    foreignContent.copy(id, copyId);
    if (saveMarks.of(id).assistant) saveMarks.note(copyId, 'assistant');
    showOtherWindowsVersion(id, theirs);
  }, [addWorkflow, takeOtherWindowsVersion, showOtherWindowsVersion]);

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
    if (!editorMode && !options?.forceCloud) {
      // The audit log lists the change a run goes with before the run.
      workflowDocuments.flush();
      await untilLogged();
      return submitLocalRun(wf, options);
    }
    // A run refused because the row is gone makes the tab a draft that says
    // so and offers to save it as a copy.
    const noteGone = (err: unknown) => {
      const tab = current.current.find(open => open.id === wf.id);
      if (editorMode && tab && err instanceof CloudRunSubmissionError && err.status === 404) void queue.noteMissingRow(tab);
      throw err;
    };
    // A row of a sample sheet is saved into the tab's own cloud workflow. The
    // tab's save of its own content waits until the website has read the row,
    // or the run would be refused for a workflow that moved on.
    const release = editorMode && options?.sheetRow && wf.id ? queue.hold(wf.id) : undefined;
    const account = cloudAccount()?.id;
    return submitCloudRun(wf, options, {
      ensureOwner: () => {
        if (editorMode ? !queue.alive() : cloudAccount()?.id !== account) {
          throw new Error('The account or team changed. Run this workflow again from its original account.');
        }
      },
      // A desktop workflow has no cloud row of its own, so the desktop
      // remembers which row it created for it, and writes it for every run.
      persist: editorMode ? target => persistForRun(target, options?.sheetRow) : async target => {
        const { persistRunOnCloudTarget, RUN_TARGETS_KEY } = await import('../../features/runs/cloudRunTarget');
        const targets = browserStorageKey(RUN_TARGETS_KEY, resolveBrowserStorageScope(cloudConfig));
        return { id: await persistRunOnCloudTarget(target, cloudWriteContext(cloudConfig?.user?.id, cloudConfig?.team?.id), targets, auditFlags({}, { sheet: options?.sheetRow })) };
      },
      currentRevision: editorMode ? revisionForRun : undefined,
      // On the desktop the tab is not the row: the next run finds the row
      // gone, forgets it and stores a new one (persistRunOnCloudTarget).
      deletedMessageKey: editorMode ? undefined : 'cloudSave.runTargetDeletedMessage',
    }).catch(noteGone).finally(release);
  }, [editorMode, queue, persistForRun, revisionForRun, cloudConfig]);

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

  // The same ways out as the tab menu's, for the words a local tab gets once another window overtook it.
  useLocalSaveNotices({
    saves: editorMode ? NO_SAVES : tabSaves, workflows, activeId: workflows[activeIndex]?.id,
    loadLatest: loadFromOtherWindow, saveAsCopy: keepMineAsCopy,
  });

  const { masked } = cloud;
  const activeWorkflow = masked ? cloud.hiddenWorkflow : workflows[activeIndex] || emptyWorkflow();
  return {
    workflows: masked ? [cloud.hiddenWorkflow] : workflows,
    activeIndex: masked ? 0 : activeIndex,
    activeWorkflow,
    dirtyIds, markSaved, tabSaves, saveStateOf,
    setWorkflow, updateWorkflow, editWorkflow, updateWorkflowFromRoom, normalizeAgain, addTab, addWorkflow, closeTab, closeTabs, reopenTabs,
    reorderWorkflows, setActiveIndex,
    isCloudRow: queue.isServerBacked.bind(queue),
    addCloudWorkflow: cloud.addCloudWorkflow, openCloudWorkflow: cloud.openCloudWorkflow, newCloudWorkflow: cloud.newCloudWorkflow,
    saveCloudWorkflowNow: cloud.saveNow,
    cloudSaveStates: cloud.saveStates, retryCloudSave: cloud.retryCloudSave,
    // The two ways out of a save conflict, for whatever shows a tab's save
    // status: in the cloud, a newer revision of the row; on this computer, a
    // newer version another window of the editor stored.
    loadLatest: editorMode ? cloud.loadLatest : loadFromOtherWindow,
    saveAsCopy: editorMode ? cloud.saveAsCopy : keepMineAsCopy,
    setSharedWorkflow: cloud.setShared,
    cloudRows: editorMode ? { queue, adopt: cloud.adopt } : null,
    validate, resolve, resolveReport: masked ? null : resolveReport, clearResolveReport, submitRun,
    cloudRestored: cloud.restored,
    cloudLoadError: cloud.loadError,
  };
}
