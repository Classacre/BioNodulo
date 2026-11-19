// The hosted editor's tabs as cloud workflows of one account and team: which
// were open last time, their rows and drafts, and the queue that saves them.
// A change of account or team parks that session whole and hides its tabs
// before the next owner can see a frame of them.

import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore,
  type Dispatch, type RefObject, type SetStateAction,
} from 'react';
import { useAtomValue } from 'jotai';
import {
  cloudWorkflowRevision, createCloudWorkflow, getCloudWorkflow, listCloudWorkflows, rowToWorkflow,
  type CloudWriteContext, type WorkflowRow,
} from '../../api/website';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { readOpenWorkflowRecord, readOpenWorkflows, writeOpenWorkflows } from '../../state/openWorkflows';
import type { Workflow } from '../../types';
import {
  CloudSaveQueue, cloudDraftsKey, cloudScopeId, readCloudDrafts, writeCloudDrafts,
  type CloudSaveHost, type CloudSaveStates, type ParkedQueue,
} from './cloudSaveQueue';
import { workflowDocuments } from './documents';
import { createRequestId, emptyWorkflow, isSubstantiveDraft, normalizeWorkflow, type OpenWorkflow } from './openWorkflow';
import { useMcpRevisionPoller } from './useMcpRevisionPoller';

/** The tab state the cloud session reads and rewrites. */
export interface WorkflowTabs {
  workflows: OpenWorkflow[];
  activeIndex: number;
  setWorkflows: Dispatch<SetStateAction<OpenWorkflow[]>>;
  /** Selects a tab without that counting as the user's choice. */
  setActiveIndexState: Dispatch<SetStateAction<number>>;
  /** Selects a tab as the user's choice, which a restore that finishes later leaves alone. */
  setActiveIndex: (next: SetStateAction<number>) => void;
  selectionEpoch: RefObject<number>;
  activeId: RefObject<string | undefined>;
  current: RefObject<OpenWorkflow[]>;
}

interface ParkedSession {
  workflows: OpenWorkflow[];
  activeIndex: number;
  restored: boolean;
  tabRecordReady: boolean;
  loadError: boolean;
  queue: ParkedQueue;
}

const NO_SAVE_STATES: CloudSaveStates = {};

export function useCloudWorkflows({ editorMode, tabs, isLocalHistory, onOwnerChange }: {
  editorMode: boolean;
  tabs: WorkflowTabs;
  /** A tab that came from this browser's local workflows and was not changed since: it never follows into an account. */
  isLocalHistory: (wf: OpenWorkflow) => boolean;
  /** The account or team changed: what was derived from the old tabs must go. */
  onOwnerChange: () => void;
}) {
  const { workflows, activeIndex, setWorkflows, setActiveIndexState, setActiveIndex, selectionEpoch, activeId, current } = tabs;
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const userId = cloudConfig?.user?.id;
  const teamId = cloudConfig?.team?.id;
  const cloudScope = cloudScopeId(userId, teamId);
  // A queue belongs to one account and team; a local editor has none.
  const scope = editorMode ? cloudScope : null;
  const writeContext = useMemo<CloudWriteContext | null>(
    () => (editorMode && userId && teamId ? { expectedUserId: userId, expectedTeamId: teamId } : null),
    [editorMode, userId, teamId],
  );
  const cloudScopeRef = useRef(cloudScope);
  cloudScopeRef.current = cloudScope;

  const mounted = useRef(true);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  // State, not just a ref: the effect that records open tabs has to re-run
  // when restoration finishes.
  const [restored, setRestored] = useState(false);
  const [loadError, setLoadError] = useState(false);
  // Dedups the load of the tabs that were open last time.
  const loadStarted = useRef(false);
  // The open-tab record may be rewritten only once every remembered tab is
  // open, so a partial or failed restore does not shrink it.
  const tabRecordReady = useRef(false);
  const openTabsRecord = useRef<string | null>(null);
  const parkedSessions = useRef(new Map<string, ParkedSession>());
  const hiddenWorkflow = useRef(emptyWorkflow());

  const [host] = useState<CloudSaveHost>(() => ({
    documents: workflowDocuments,
    isMounted: () => mounted.current,
    setRequestId: (draftId, requestId) => {
      setWorkflows(prev => prev.map(item => item.id === draftId ? { ...item, cloudRequestId: requestId } : item));
    },
    onCreated: (draftId, rowId, closed) => {
      setLoadError(false);
      setWorkflows(prev => {
        const draftIndex = prev.findIndex(item => item.id === draftId);
        if (draftIndex < 0) return prev;
        const latestDraft = { ...prev[draftIndex], id: rowId, cloudPending: false, cloudRequestId: undefined };
        const existingIndex = prev.findIndex(item => item.id === rowId);
        if (existingIndex < 0) return prev.map((item, index) => index === draftIndex ? latestDraft : item);
        const existingAfterRemoval = existingIndex > draftIndex ? existingIndex - 1 : existingIndex;
        const next = prev.filter((_, index) => index !== draftIndex);
        next[existingAfterRemoval] = latestDraft;
        setActiveIndex(selected => selected === draftIndex ? existingAfterRemoval
          : selected > draftIndex ? selected - 1 : selected);
        return next;
      });
      // A row that arrives before the remembered tabs could all be opened is
      // added to the open-tab record, which is otherwise left as it was.
      if (!tabRecordReady.current && !closed) {
        const selectedId = activeId.current === draftId ? rowId : activeId.current;
        writeOpenWorkflows([...(readOpenWorkflows(cloudScopeRef.current) || []), rowId], cloudScopeRef.current, selectedId ?? null);
        openTabsRecord.current = null;
      }
    },
  }));
  const [queue, setQueue] = useState(() => new CloudSaveQueue(scope, writeContext, host));
  const scopeChanging = queue.scope !== scope;
  // Retired during render: its requests and timers can come back before the
  // effect below has swapped the tabs, and must find it no longer theirs.
  if (scopeChanging) queue.retire();
  const saveStates = useSyncExternalStore(queue.subscribe, queue.getStates);

  useLayoutEffect(() => {
    if (!scopeChanging) return;
    if (!editorMode) {
      queue.dispose();
      setQueue(new CloudSaveQueue(null, null, host));
      return;
    }
    const previousScope = queue.scope;
    const drafts = workflows.filter(wf => !queue.isServerBacked(wf.id) && isSubstantiveDraft(wf)
      && (previousScope || !isLocalHistory(wf)));
    const parkedQueue = queue.park();
    // Persistence is best effort. Its failure must never expose the old graph
    // in a new scope; the parked session remains recoverable in this page.
    if (previousScope) {
      writeCloudDrafts(cloudDraftsKey(previousScope), drafts);
      parkedSessions.current.set(previousScope, {
        workflows, activeIndex, restored, tabRecordReady: tabRecordReady.current, loadError, queue: parkedQueue,
      });
    }
    const returning = scope ? parkedSessions.current.get(scope) : undefined;
    // Only newly imported/edited pre-identity drafts may follow initial account
    // discovery. Unchanged desktop history is never assigned a cloud owner.
    const bootstrapDrafts = !previousScope && scope ? drafts : [];
    if (bootstrapDrafts.length) writeCloudDrafts(cloudDraftsKey(scope), bootstrapDrafts);
    const recovered = returning?.workflows ?? (bootstrapDrafts.length ? bootstrapDrafts : [emptyWorkflow()]);
    const next = new CloudSaveQueue(scope, writeContext, host);
    next.restore(returning?.queue, recovered);
    loadStarted.current = Boolean(returning?.restored);
    tabRecordReady.current = Boolean(returning?.tabRecordReady);
    setQueue(next);
    setRestored(Boolean(returning?.restored));
    setLoadError(Boolean(returning?.loadError));
    onOwnerChange();
    setWorkflows(recovered);
    setActiveIndexState(Math.max(0, Math.min(returning?.activeIndex ?? 0, recovered.length - 1)));
  }, [scopeChanging, editorMode, scope, queue, writeContext, host, workflows, activeIndex, restored, loadError,
    isLocalHistory, onOwnerChange, setWorkflows, setActiveIndexState]);

  // Cloud load: on first entry to editor mode, open the tabs that were open
  // last time (the deep-linked one focused first).
  useEffect(() => {
    if (!editorMode || !cloudScope || scopeChanging || loadStarted.current) return;
    loadStarted.current = true;
    const idsAtRestoreStart = new Set(workflows.map(wf => wf.id));
    const selectionAtRestoreStart = selectionEpoch.current;
    const persistedDrafts = readCloudDrafts(queue.draftKey);
    const persistedIds = new Set(persistedDrafts.map(wf => wf.id));
    const savedDrafts = [...persistedDrafts, ...workflows.filter(wf => wf.cloudRequestId
      && !queue.isServerBacked(wf.id) && !persistedIds.has(wf.id))];
    const keepDrafts = () => setWorkflows(prev => {
      const seen = new Set(prev.map(wf => wf.id));
      return [...prev, ...savedDrafts.filter(wf => !seen.has(wf.id))];
    });
    (async () => {
      try {
        const requested = getMcpRuntime()?.initialContext?.workflow_id ||
          (typeof window !== 'undefined'
            ? new URLSearchParams(window.location.search).get('workflow')
            : null);

        const list = await listCloudWorkflows();
        if (!queue.alive()) return;
        const known = new Set(list.map(summary => summary.id));
        const remembered = readOpenWorkflowRecord(cloudScope);

        // Restore exactly the tabs that were open, plus any deep link. Only a
        // browser that has never recorded a set falls back to recent work --
        // otherwise closing a tab would be undone on the next visit.
        const ids: string[] = [];
        if (requested) ids.push(requested);
        if (remembered === null) {
          // A browser that has never recorded a set gets the single most recent
          // workflow, not a wall of them. Opening eight tabs nobody asked for is
          // slow, buries the one that was wanted, and is what made closing tabs
          // feel futile.
          const mostRecent = list[0];
          if (mostRecent && !ids.includes(mostRecent.id)) ids.push(mostRecent.id);
        } else {
          for (const id of remembered.openIds) {
            // Drop anything deleted elsewhere; restoring it would 404.
            if (known.has(id) && !ids.includes(id)) ids.push(id);
          }
        }
        // An empty team opens a local placeholder. Creating a server row here
        // would add another unwanted blank workflow on every visit.
        if (ids.length === 0) {
          setWorkflows(prev => {
            const addedDuringRestore = prev.filter(wf => !idsAtRestoreStart.has(wf.id));
            const seen = new Set(addedDuringRestore.map(wf => wf.id));
            const next = [...addedDuringRestore, ...savedDrafts.filter(wf => !seen.has(wf.id))];
            setActiveIndexState(Math.max(0, next.length - 1));
            return next.length ? next : [emptyWorkflow()];
          });
          tabRecordReady.current = true;
          setLoadError(false);
          setRestored(true);
          return;
        }

        const loaded = await Promise.all(ids.map(id => getCloudWorkflow(id)
          .then(row => ({ wf: normalizeWorkflow(row), revision: cloudWorkflowRevision(row) }))
          .catch(() => null)));
        if (!queue.alive()) return;
        const rows = loaded.filter((row): row is NonNullable<typeof row> => row !== null);
        const opened = rows.map(row => row.wf);
        if (opened.length === 0) {
          // A transient fetch failure must not replace the remembered tabs
          // with the local placeholder on the next visit.
          keepDrafts();
          setLoadError(true);
          setRestored(true);
          return;
        }
        // Select the deep-linked workflow by identity, not by position.
        // Failed fetches are dropped, so if the requested one did not load,
        // index 0 is somebody's unrelated recent workflow -- the editor then
        // silently opens the wrong thing and looks like it ignored the link.
        const requestedIndex = requested ? opened.findIndex(w => w.id === requested) : -1;
        const rememberedIndex = remembered?.activeId ? opened.findIndex(w => w.id === remembered.activeId) : -1;
        if (requested && requestedIndex === -1) {
          logError(
            'cloud.workflows.deeplink',
            new Error(`Requested workflow ${requested} could not be opened`),
          );
        }
        setWorkflows(prev => {
          // A new tab may have been created while the async restore fetched
          // rows. Preserve it rather than replacing it with the old snapshot.
          const restoredIds = new Set(opened.map(wf => wf.id));
          const addedDuringRestore = prev.filter(wf => !idsAtRestoreStart.has(wf.id) && !restoredIds.has(wf.id));
          const seen = new Set([...opened, ...addedDuringRestore].map(wf => wf.id));
          const drafts = savedDrafts.filter(wf => !seen.has(wf.id));
          const next = [...opened, ...addedDuringRestore, ...drafts];
          const newerSelection = selectionEpoch.current !== selectionAtRestoreStart
            ? next.findIndex(wf => wf.id === activeId.current) : -1;
          // A newer explicit action wins over the initial URL; the URL still
          // takes precedence over the older remembered selection/drafts.
          setActiveIndexState(newerSelection >= 0 ? newerSelection
            : addedDuringRestore.length ? opened.length + addedDuringRestore.length - 1
              : requestedIndex >= 0 ? requestedIndex
                : drafts.length ? opened.length + drafts.length - 1
                  : rememberedIndex >= 0 ? rememberedIndex : 0);
          return next;
        });
        for (const row of rows) queue.trackServerRow(row.wf, row.revision);
        tabRecordReady.current = opened.length === ids.length;
        setLoadError(opened.length !== ids.length);
        setRestored(true);
      } catch (err) {
        if (!queue.alive()) return;
        logError('cloud.workflows.load', err);
        keepDrafts();
        setLoadError(true);
        // Let a DOI import fall back to a local draft if cloud restoration
        // fails; otherwise it remains queued forever behind `restored`.
        setRestored(true);
      }
    })();
  }, [editorMode, workflows, cloudScope, scopeChanging, queue, selectionEpoch, activeId, setWorkflows, setActiveIndexState]);

  // Remember which tabs are open, so the next visit restores this set and not
  // whatever happens to be recent. Every edit replaces `workflows`, but the
  // record changes only with the set of open tabs or the selection, so an
  // unchanged record is not rewritten.
  useEffect(() => {
    if (!editorMode || scopeChanging || !restored || !tabRecordReady.current) return;
    const openIds = workflows.filter(w => !w.cloudPending && queue.isServerBacked(w.id)).map(w => w.id);
    const selectedId = workflows[activeIndex]?.id ?? null;
    const record = JSON.stringify([cloudScope, openIds, selectedId]);
    if (record === openTabsRecord.current) return;
    openTabsRecord.current = record;
    writeOpenWorkflows(openIds, cloudScope, selectedId);
  }, [workflows, activeIndex, editorMode, restored, scopeChanging, cloudScope, queue]);

  // Keep unresolved cloud drafts and their idempotency keys across reloads.
  // Server-backed tabs are recorded separately in openWorkflows.
  useEffect(() => {
    if (!editorMode || scopeChanging || !restored) return;
    writeCloudDrafts(queue.draftKey, workflows.filter(wf => !queue.isServerBacked(wf.id) && isSubstantiveDraft(wf)));
  }, [workflows, editorMode, restored, scopeChanging, queue]);

  useEffect(() => {
    if (editorMode && !scopeChanging) queue.sync(workflows, restored);
  }, [workflows, editorMode, scopeChanging, restored, saveStates, queue]);

  const retryCloudSave = useCallback((id: string) => {
    if (!queue.alive()) return;
    const wf = workflows.find(item => item.id === id);
    if (wf) queue.retry(wf);
  }, [workflows, queue]);

  const addCloudWorkflow = useCallback((wf: Workflow) => {
    if (!wf.id) throw new Error('A cloud workflow must have a server ID');
    const added = normalizeWorkflow(wf);
    queue.trackServerRow(added, cloudWorkflowRevision(wf));
    workflowDocuments.announceLeave();
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, added];
    });
  }, [queue, setWorkflows, setActiveIndex]);

  // Open a DB-backed cloud workflow as a tab. If it's already open, just focus
  // it; otherwise fetch it and append a tab. No-op outside editor mode.
  const openCloudWorkflow = useCallback(async (id: string): Promise<boolean> => {
    if (!editorMode || !id || !queue.alive()) return false;
    const already = current.current.findIndex(w => w.id === id);
    if (already >= 0) {
      workflowDocuments.announceLeave();
      setActiveIndex(already);
      return true;
    }
    try {
      const row = await getCloudWorkflow(id);
      if (!queue.alive()) return false;
      const wf = normalizeWorkflow(row);
      queue.trackServerRow(wf, cloudWorkflowRevision(row));
      setLoadError(false);
      workflowDocuments.announceLeave();
      setWorkflows(prev => {
        const existing = prev.findIndex(w => w.id === id);
        if (existing >= 0) { setActiveIndex(existing); return prev; }
        setActiveIndex(prev.length);
        return [...prev, wf];
      });
      return true;
    } catch (err) {
      if (!queue.alive()) return false;
      logError('cloud.workflows.open', err);
      return false;
    }
  }, [editorMode, queue, current, setWorkflows, setActiveIndex]);

  // Create a fresh cloud workflow and open it as a new tab. The tab appears
  // IMMEDIATELY with a temp id (cloudPending) — the server round trip then
  // swaps in the real id while keeping any edits made in the meantime.
  const newCloudWorkflow = useCallback(async () => {
    if (!editorMode || !queue.alive()) return;
    const placeholder: OpenWorkflow = { ...emptyWorkflow(), cloudPending: true, cloudRequestId: createRequestId() };
    // A fast POST can settle before React commits the placeholder render.
    // Preserve its selection when the partial-restore fallback records its ID.
    activeId.current = placeholder.id;
    workflowDocuments.announceLeave();
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, placeholder];
    });
    await queue.create(placeholder);
  }, [editorMode, queue, activeId, setWorkflows, setActiveIndex]);

  /** The row's content replaces the tab's, whatever the tab held. */
  const adopt = useCallback((remote: OpenWorkflow, revision?: string) => {
    workflowDocuments.contentReplaced(remote.id);
    queue.adopt(remote, revision);
    setWorkflows(previous => previous.map(wf => wf.id === remote.id ? remote : wf));
  }, [queue, setWorkflows]);

  /** Gives up this tab's unsaved changes for the newer revision someone else saved. */
  const loadLatest = useCallback(async (id: string) => {
    if (!queue.alive()) return;
    const runtime = getMcpRuntime();
    try {
      let row: Workflow;
      if (runtime) {
        const teamId = runtime.teamId;
        const hostRow = await runtime.host.tool<WorkflowRow>('get_workflow', { workflow_id: id, team_id: teamId });
        if (!queue.alive() || runtime.teamId !== teamId) return;
        if (!hostRow.updatedAt || hostRow.id !== id) throw new Error('Invalid cloud workflow revision');
        runtime.acceptRevision(id, hostRow.updatedAt);
        row = rowToWorkflow(hostRow);
      } else {
        row = await getCloudWorkflow(id);
      }
      if (queue.alive()) adopt(normalizeWorkflow(row), cloudWorkflowRevision(row));
    } catch (error) {
      logError('cloud.workflows.reload', error);
      toast.error(i18n.t('cloudSave.loadLatestFailedTitle'), {
        message: error instanceof Error ? error.message : i18n.t('cloudSave.loadLatestFailedMessage'),
      });
    }
  }, [queue, adopt]);

  /** Saves a tab now and resolves once its row holds it; rejects when the save failed. */
  const saveNow = useCallback(async (wf: OpenWorkflow) => {
    await queue.saveNow(wf);
  }, [queue]);

  /** Stores the definition a cloud run is about to use and resolves to its row. */
  const persistForRun = useCallback(async (wf: Workflow): Promise<string> => {
    const context = queue.writeContext;
    if (!context) throw new Error('Cloud write identity unavailable');
    const id = wf.id || (await createCloudWorkflow(wf.name || i18n.t('common.untitled'), context)).id as string;
    if (!queue.alive()) return id;
    await queue.saveNow({ ...wf, id });
    return id;
  }, [queue]);

  useMcpRevisionPoller({
    activeId: workflows[activeIndex]?.id, enabled: restored && !scopeChanging, queue, current, adopt,
  });

  const masked = editorMode && scopeChanging;
  return {
    queue, scopeChanging, masked, hiddenWorkflow: hiddenWorkflow.current,
    saveStates: masked ? NO_SAVE_STATES : saveStates,
    restored: !scopeChanging && restored,
    loadError: !scopeChanging && loadError,
    retryCloudSave, addCloudWorkflow, openCloudWorkflow, newCloudWorkflow, loadLatest, saveNow, persistForRun,
  };
}
