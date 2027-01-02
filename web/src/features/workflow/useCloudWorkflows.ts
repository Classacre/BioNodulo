// The hosted editor's tabs as cloud workflows of one account and team: which
// were open last time, their rows and drafts, and the queue that saves them.
// A change of account or team parks that session whole and hides its tabs
// before the next owner can see a frame of them.

import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore,
  type Dispatch, type RefObject, type SetStateAction,
} from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import {
  cloudWorkflowRevision, cloudWriteContext, createCloudWorkflow, getCloudWorkflow, listCloudWorkflows, rowToWorkflow,
  type CloudWriteContext,
} from '../../api/website';
import type { CloudRunTarget } from '../../api/runs';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom } from '../../state/appAtoms';
import { collabRoom, collabRoomIdAtom } from '../../state/collabSession';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { readOpenWorkflowRecord, readOpenWorkflows, writeOpenWorkflows } from '../../state/openWorkflows';
import type { Workflow } from '../../types';
import { distinctWorkflowName } from '../../utils/workflowNaming';
import {
  clearCloudDrafts, CloudSaveQueue, cloudDraftsKey, cloudScopeId, readCloudDrafts, SIGNED_OUT_SCOPE, writeCloudDrafts,
  type CloudSaveHost, type CloudSaveStates, type ParkedQueue,
} from './cloudSaveQueue';
import { auditFlags, saveMarks } from '../auditLog/saveMarks';
import { workflowDocuments } from './documents';
import {
  createRequestId, emptyWorkflow, isSubstantiveDraft, noteDroppedLinks, openedFromOutside, workflowSaveKey, type OpenWorkflow,
} from './openWorkflow';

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
  loadError: number;
  queue: ParkedQueue;
}

/** The stored copy of a draft that this page has only read: another page may have gone on with it. */
const newestDraft = (read: WeakSet<OpenWorkflow>, stored: readonly OpenWorkflow[]) => (wf: OpenWorkflow) =>
  (read.has(wf) && stored.find(item => item.id === wf.id)) || wf;

const NO_SAVE_STATES: CloudSaveStates = {};
const SIGNED_OUT_DRAFTS_KEY = cloudDraftsKey(SIGNED_OUT_SCOPE);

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
    () => (editorMode ? cloudWriteContext(userId, teamId) : null),
    [editorMode, userId, teamId],
  );
  const cloudScopeRef = useRef(cloudScope);
  cloudScopeRef.current = cloudScope;
  // The scope of the newest render, committed or not: a queue of another scope
  // acts on nothing (CloudSaveQueue.alive), and acts again when that render is
  // thrown away and the scope comes back before anything was committed.
  const scopeRef = useRef(scope);
  scopeRef.current = scope;
  // The tab in which a share-link guest follows a room holds the inviting
  // team's workflow, which that team's editors save: it is not work of this
  // visitor that would be lost, and never this visitor's draft. No row is
  // created for it in the visitor's own team and it is not stored as a draft.
  const inviteSession = useAtomValue(cloudInviteSessionAtom);
  const guestRoomId = inviteSession && !inviteSession.member ? inviteSession.workflowId : null;
  const ownTabs = useCallback((tabs: readonly OpenWorkflow[]) => (guestRoomId ? tabs.filter(wf => wf.id !== guestRoomId) : tabs),
    [guestRoomId]);
  /** A tab holding work that cannot be saved anywhere while no account is known. */
  const isSignedOutWork = useCallback((wf: OpenWorkflow) => isSubstantiveDraft(wf) && !isLocalHistory(wf)
    && wf.id !== guestRoomId, [isLocalHistory, guestRoomId]);

  const mounted = useRef(true);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  // State, not just a ref: the effect that records open tabs has to re-run
  // when restoration finishes.
  const [restored, setRestored] = useState(false);
  // Which failure to load the remembered tabs is in effect: 0 for none, else
  // a number no earlier failure of this page had, so each is said once.
  const [loadError, setLoadError] = useState(0);
  const loadFailures = useRef(0);
  const loadFailed = useCallback(() => setLoadError(loadFailures.current += 1), []);
  // Dedups the load of the tabs that were open last time.
  const loadStarted = useRef(false);
  // The open-tab record may be rewritten only once every remembered tab is
  // open, so a partial or failed restore does not shrink it.
  const tabRecordReady = useRef(false);
  const openTabsRecord = useRef<string | null>(null);
  const parkedSessions = useRef(new Map<string, ParkedSession>());
  const hiddenWorkflow = useRef(emptyWorkflow());
  // Whether the work stored while no account was known has been opened in this stretch without one.
  const signedOutDraftsOpened = useRef(false);
  /** Those drafts as they were read: a tab that is changed is another object. */
  const readDrafts = useRef(new WeakSet<OpenWorkflow>());
  // Per conflicted tab, the creation key of its copy and the content it is for,
  // so asking again for the same copy resolves to the row already created.
  const copyRequests = useRef(new Map<string, { key: string; requestId: string }>());
  const copying = useRef(new Set<string>());

  const [host] = useState<CloudSaveHost>(() => ({
    documents: workflowDocuments,
    isMounted: () => mounted.current,
    currentScope: () => scopeRef.current,
    setRequestId: (draftId, requestId) => {
      setWorkflows(prev => prev.map(item => item.id === draftId ? { ...item, cloudRequestId: requestId } : item));
    },
    onCreated: (draftId, rowId, closed) => {
      setLoadError(0);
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
  const saveStates = useSyncExternalStore(queue.subscribe, queue.getStates);

  useLayoutEffect(() => {
    if (!scopeChanging) return;
    if (!editorMode) {
      queue.dispose();
      setQueue(new CloudSaveQueue(null, null, host));
      return;
    }
    const previousScope = queue.scope;
    const drafts = ownTabs(workflows).filter(wf => !queue.isServerBacked(wf.id) && isSubstantiveDraft(wf)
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
    // What was made while no account was known follows the account that signs
    // in: the drafts open now, and those an earlier page stored. Unchanged
    // desktop history is never assigned a cloud owner.
    let arriving: OpenWorkflow[] = [];
    if (!previousScope && scope) {
      const open = new Set(drafts.map(wf => wf.id));
      const stored = readCloudDrafts(SIGNED_OUT_DRAFTS_KEY);
      arriving = [...drafts.map(newestDraft(readDrafts.current, stored)), ...stored.filter(wf => !open.has(wf.id))];
    }
    if (arriving.length) {
      // Next to the drafts this account already has stored, never in their place.
      const arrivingIds = new Set(arriving.map(wf => wf.id));
      const stored = readCloudDrafts(cloudDraftsKey(scope)).filter(wf => !arrivingIds.has(wf.id));
      if (writeCloudDrafts(cloudDraftsKey(scope), [...stored, ...arriving])) clearCloudDrafts(SIGNED_OUT_DRAFTS_KEY);
    }
    const returningIds = new Set(returning?.workflows.map(wf => wf.id));
    const own = returning ? [...returning.workflows, ...arriving.filter(wf => !returningIds.has(wf.id))] : arriving;
    // The room a share-link guest follows stays open when the guest signs
    // in, as the room's tab, not as a draft of the account.
    const followed = !previousScope && scope
      ? workflows.filter(wf => wf.id === guestRoomId && !own.some(item => item.id === wf.id)) : [];
    const recovered = own.length || followed.length ? [...own, ...followed] : [emptyWorkflow()];
    signedOutDraftsOpened.current = false;
    const next = new CloudSaveQueue(scope, writeContext, host);
    // What a returning session left unsaved waits for a retry; what arrives
    // with it gets its row like any new draft.
    next.restore(returning?.queue, ownTabs(returning?.workflows ?? recovered));
    loadStarted.current = Boolean(returning?.restored);
    tabRecordReady.current = Boolean(returning?.tabRecordReady);
    setQueue(next);
    setRestored(Boolean(returning?.restored));
    setLoadError(returning?.loadError ?? 0);
    onOwnerChange();
    setWorkflows(recovered);
    setActiveIndexState(Math.max(0, Math.min(returning?.activeIndex ?? 0, recovered.length - 1)));
  }, [scopeChanging, editorMode, scope, queue, writeContext, host, workflows, activeIndex, restored, loadError,
    isLocalHistory, ownTabs, guestRoomId, onOwnerChange, setWorkflows, setActiveIndexState]);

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
    // The tabs that hold work once the restore has answered, besides the rows
    // it opened. A tab that is open is taken as it is now, never as it was
    // stored when the restore began: what was typed meanwhile stays, and a tab
    // closed meanwhile stays closed. It keeps the creation key of its stored
    // copy, so its row is not created twice.
    const draftTabs = (prev: OpenWorkflow[], restoredIds: ReadonlySet<string>) => {
      const added = prev.filter(wf => !idsAtRestoreStart.has(wf.id) && !restoredIds.has(wf.id));
      const taken = new Set([...restoredIds, ...added.map(wf => wf.id)]);
      const open = new Map(prev.map(wf => [wf.id, wf]));
      const drafts = savedDrafts.filter(wf => !taken.has(wf.id) && !queue.wasClosed(wf.id)).map(stored => {
        const live = open.get(stored.id);
        if (!live) return stored;
        return live.cloudRequestId || !stored.cloudRequestId ? live : { ...live, cloudRequestId: stored.cloudRequestId };
      });
      for (const wf of drafts) taken.add(wf.id);
      // Work made in a tab that was open and blank, or could not be stored,
      // when the restore began. Unchanged local history stays out of the account.
      const unstored = prev.filter(wf => !taken.has(wf.id) && isSubstantiveDraft(wf) && !isLocalHistory(wf));
      return { added, drafts: [...drafts, ...unstored] };
    };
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
            const { added, drafts } = draftTabs(prev, new Set());
            const next = [...added, ...drafts];
            setActiveIndexState(Math.max(0, next.length - 1));
            return next.length ? next : [emptyWorkflow()];
          });
          tabRecordReady.current = true;
          setLoadError(0);
          setRestored(true);
          return;
        }

        const loaded = await Promise.all(ids.map(id => getCloudWorkflow(id)
          .then(row => ({ ...openedFromOutside(row), revision: cloudWorkflowRevision(row), received: row }))
          .catch(() => null)));
        if (!queue.alive()) return;
        const rows = loaded.filter((row): row is NonNullable<typeof row> => row !== null);
        const opened = rows.map(row => row.workflow);
        if (opened.length === 0) {
          // A transient fetch failure must not replace the remembered tabs
          // with the local placeholder on the next visit.
          keepDrafts();
          loadFailed();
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
        // A row that is open already as a row of this account keeps what its
        // tab holds: it was opened while the restore was under way, or it is
        // the tab of a session that left before its restore finished and came
        // back, whose unsaved edits wait for a retry. Its saved state stays.
        const openRows = new Set(current.current.filter(wf => queue.isServerBacked(wf.id)).map(wf => wf.id));
        setWorkflows(prev => {
          // A new tab may have been created while the async restore fetched
          // rows. Preserve it rather than replacing it with the old snapshot.
          const { added: addedDuringRestore, drafts } = draftTabs(prev, new Set(opened.map(wf => wf.id)));
          const live = new Map(prev.filter(wf => openRows.has(wf.id)).map(wf => [wf.id, wf]));
          const next = [...opened.map(wf => live.get(wf.id) ?? wf), ...addedDuringRestore, ...drafts];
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
        for (const row of rows) {
          if (openRows.has(row.workflow.id)) continue;
          queue.trackServerRow(row.workflow, row.revision, row.dropped > 0, row.received);
          noteDroppedLinks(row.workflow.id, row.workflow.name, row.dropped);
        }
        tabRecordReady.current = opened.length === ids.length;
        if (opened.length === ids.length) setLoadError(0);
        else loadFailed();
        setRestored(true);
      } catch (err) {
        if (!queue.alive()) return;
        logError('cloud.workflows.load', err);
        keepDrafts();
        loadFailed();
        // Let a DOI import fall back to a local draft if cloud restoration
        // fails; otherwise it remains queued forever behind `restored`.
        setRestored(true);
      }
    })();
  }, [editorMode, workflows, cloudScope, scopeChanging, queue, selectionEpoch, activeId, current, isLocalHistory, setWorkflows,
    setActiveIndexState, loadFailed]);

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
  // Server-backed tabs are recorded separately in openWorkflows. A tab whose
  // row turned out to be deleted is a draft from that moment, which only its
  // save state tells. While the tabs that were open last time are still being
  // restored, the stored drafts are not all in tabs yet: what is made meanwhile
  // is stored at once next to them, keeping each stored draft's creation key,
  // so a reload in that window loses nothing and creates no row twice.
  useEffect(() => {
    if (!editorMode || scopeChanging) return;
    const drafts = ownTabs(workflows).filter(wf => !queue.isServerBacked(wf.id) && isSubstantiveDraft(wf));
    if (restored) {
      writeCloudDrafts(queue.draftKey, drafts);
      return;
    }
    const made = drafts.filter(wf => !isLocalHistory(wf));
    if (made.length === 0) return;
    const stored = readCloudDrafts(queue.draftKey).filter(wf => !queue.wasClosed(wf.id));
    const storedById = new Map(stored.map(wf => [wf.id, wf]));
    const madeIds = new Set(made.map(wf => wf.id));
    writeCloudDrafts(queue.draftKey, [
      ...stored.filter(wf => !madeIds.has(wf.id)),
      ...made.map(wf => {
        const key = storedById.get(wf.id)?.cloudRequestId;
        return wf.cloudRequestId || !key ? wf : { ...wf, cloudRequestId: key };
      }),
    ]);
  }, [workflows, editorMode, restored, scopeChanging, saveStates, queue, isLocalHistory, ownTabs]);

  // Without a known account nothing can be saved to the cloud. What is made
  // then is kept in this browser under a scope of its own, opened again after
  // a reload, and follows the account that signs in.
  useEffect(() => {
    if (!editorMode || scope || scopeChanging) return;
    if (!signedOutDraftsOpened.current) {
      signedOutDraftsOpened.current = true;
      const open = new Set(workflows.map(wf => wf.id));
      const stored = readCloudDrafts(SIGNED_OUT_DRAFTS_KEY).filter(wf => !open.has(wf.id));
      if (stored.length) {
        for (const wf of stored) readDrafts.current.add(wf);
        setWorkflows(prev => (prev.length === 1 && !isSubstantiveDraft(prev[0]) ? stored : [...prev, ...stored]));
        return;
      }
    }
    // A stored draft that is in no tab, and that the visitor did not close,
    // lost its tab to something else (a room followed through a share link
    // takes the open tab): it stays stored.
    const open = new Set(workflows.map(wf => wf.id));
    const stored = readCloudDrafts(SIGNED_OUT_DRAFTS_KEY);
    const drafts = [...stored.filter(wf => !open.has(wf.id) && !queue.wasClosed(wf.id)), ...workflows.filter(isSignedOutWork).map(newestDraft(readDrafts.current, stored))];
    if (drafts.length) writeCloudDrafts(SIGNED_OUT_DRAFTS_KEY, drafts);
    else if (stored.length) clearCloudDrafts(SIGNED_OUT_DRAFTS_KEY);
  }, [workflows, editorMode, scope, scopeChanging, queue, isSignedOutWork, setWorkflows]);

  useEffect(() => {
    if (editorMode && !scopeChanging) queue.sync(ownTabs(workflows), restored);
  }, [workflows, editorMode, scopeChanging, restored, saveStates, queue, ownTabs]);

  const retryCloudSave = useCallback((id: string) => {
    if (!queue.alive()) return;
    const wf = workflows.find(item => item.id === id);
    if (wf) queue.retry(wf);
  }, [workflows, queue]);

  /** Only the hosted editor has cloud tabs: a workflow of the desktop app is copied to the cloud, never moved there. */
  const addCloudWorkflow = useCallback((wf: Workflow) => {
    if (!editorMode) throw new Error('This editor keeps its workflows on this computer');
    if (!wf.id) throw new Error('A cloud workflow must have a server ID');
    const { workflow: added, dropped } = openedFromOutside(wf);
    queue.trackServerRow(added, cloudWorkflowRevision(wf), dropped > 0, wf);
    workflowDocuments.announceLeave();
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, added];
    });
    noteDroppedLinks(added.id, added.name, dropped);
  }, [editorMode, queue, setWorkflows, setActiveIndex]);

  // Open a DB-backed cloud workflow as a tab. If it's already open, just focus
  // it; otherwise fetch it and append a tab, which only the hosted editor does.
  const openCloudWorkflow = useCallback(async (id: string): Promise<boolean> => {
    if (!id || !queue.alive()) return false;
    const already = current.current.findIndex(w => w.id === id);
    if (already >= 0) {
      workflowDocuments.announceLeave();
      setActiveIndex(already);
      return true;
    }
    if (!editorMode) return false;
    try {
      const row = await getCloudWorkflow(id);
      if (!queue.alive()) return false;
      const { workflow: wf, dropped } = openedFromOutside(row);
      queue.trackServerRow(wf, cloudWorkflowRevision(row), dropped > 0, row);
      setLoadError(0);
      workflowDocuments.announceLeave();
      setWorkflows(prev => {
        const existing = prev.findIndex(w => w.id === id);
        if (existing >= 0) { setActiveIndex(existing); return prev; }
        setActiveIndex(prev.length);
        return [...prev, wf];
      });
      noteDroppedLinks(wf.id, wf.name, dropped);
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
    const blank = emptyWorkflow();
    const placeholder: OpenWorkflow = {
      ...blank, name: distinctWorkflowName(blank.name, current.current.map(open => open.name || '')),
      cloudPending: true, cloudRequestId: createRequestId(),
    };
    // A fast POST can settle before React commits the placeholder render.
    // Preserve its selection when the partial-restore fallback records its ID.
    activeId.current = placeholder.id;
    workflowDocuments.announceLeave();
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, placeholder];
    });
    await queue.create(placeholder);
  }, [editorMode, queue, activeId, current, setWorkflows, setActiveIndex]);

  /**
   * The row's content replaces the tab's, whatever the tab held. The tab's
   * open room gets it too: a later edit writes only what it changed.
   */
  const adopt = useCallback((row: Workflow, revision?: string, elsewhere?: boolean) => {
    const { workflow: remote, dropped } = openedFromOutside(row);
    workflowDocuments.contentReplaced(remote.id, current.current.find(wf => wf.id === remote.id), elsewhere);
    queue.adopt(remote, revision, dropped > 0, row);
    setWorkflows(previous => previous.map(wf => wf.id === remote.id ? remote : wf));
    if (getDefaultStore().get(collabRoomIdAtom) === remote.id) collabRoom.current?.replaceWorkflow(remote);
    noteDroppedLinks(remote.id, remote.name, dropped);
  }, [queue, current, setWorkflows]);

  /**
   * Replaces what the tab holds with the newer revision someone else saved.
   * The replaced graph is one Undo away. Resolves to whether it was loaded.
   */
  const loadLatest = useCallback(async (id: string): Promise<boolean> => {
    if (!queue.alive()) return false;
    const runtime = getMcpRuntime();
    try {
      let row: Workflow;
      if (runtime) {
        const teamId = runtime.teamId;
        // Not the host's get_workflow: it masks the secrets, and the tab would save the masks over them.
        const hostRow = await runtime.readWorkflow(id);
        if (!queue.alive() || runtime.teamId !== teamId) return false;
        if (!hostRow.updatedAt || hostRow.id !== id) throw new Error('Invalid cloud workflow revision');
        row = rowToWorkflow(hostRow);
      } else {
        row = await getCloudWorkflow(id);
      }
      if (!queue.alive()) return false;
      adopt(row, cloudWorkflowRevision(row));
      return true;
    } catch (error) {
      logError('cloud.workflows.reload', error);
      toast.error(i18n.t('cloudSave.loadLatestFailedTitle'), {
        message: error instanceof Error ? error.message : i18n.t('cloudSave.loadLatestFailedMessage'),
      });
      return false;
    }
  }, [queue, adopt]);

  /**
   * The way out of a conflict that keeps this tab's content: it becomes a new
   * cloud workflow, opened in a tab of its own as saved, and the tab it came
   * from then takes the newer revision of its row. A tab whose row was deleted
   * has no newer revision to take: the tab itself goes on as the new workflow.
   */
  const saveAsCopy = useCallback(async (id: string) => {
    const context = queue.writeContext;
    const wf = current.current.find(item => item.id === id);
    // A second press while the copy is being made must not open it twice.
    if (!queue.alive() || !context || !wf || copying.current.has(id)) return;
    if (queue.isGone(id)) {
      queue.retry(wf);
      return;
    }
    const key = workflowSaveKey(wf);
    const pending = copyRequests.current.get(id);
    const requestId = pending?.key === key ? pending.requestId : createRequestId();
    copyRequests.current.set(id, { key, requestId });
    const name = i18n.t('cloudSave.copyName', { name: wf.name || i18n.t('common.untitled') });
    copying.current.add(id);
    try {
      const copy = await createCloudWorkflow(name, {
        clientRequestId: requestId, workflow: { ...wf, name }, ...context, audit: auditFlags(saveMarks.of(id)),
      });
      if (!queue.alive()) return;
      if (!copy.id) throw new Error('Cloud workflow has no ID');
      if (!current.current.some(item => item.id === copy.id)) addCloudWorkflow(copy);
      if (await loadLatest(id)) copyRequests.current.delete(id);
    } catch (error) {
      if (!queue.alive()) return;
      logError('cloud.workflows.copy', error);
      toast.error(i18n.t('cloudSave.copyFailedTitle'), { message: i18n.t('cloudSave.copyFailedMessage') });
    } finally {
      copying.current.delete(id);
    }
  }, [queue, current, addCloudWorkflow, loadLatest]);

  /** Saves a tab now and resolves once its row holds it; rejects when the save failed. */
  const saveNow = useCallback(async (wf: OpenWorkflow) => {
    await queue.saveNow(wf);
  }, [queue]);

  /**
   * Makes sure the row holds the definition a cloud run is about to use, and
   * resolves to the row and the revision it holds it at. A row that already
   * holds it is not written again. `sheetRow`: the definition is a row of a
   * sample sheet, and the tab goes on holding its own.
   */
  const persistForRun = useCallback(async (wf: Workflow, sheetRow?: boolean): Promise<CloudRunTarget> => {
    const context = queue.writeContext;
    if (!context) throw new Error('Cloud write identity unavailable');
    const id = wf.id || (await createCloudWorkflow(wf.name || i18n.t('common.untitled'), context)).id as string;
    if (!queue.alive()) return { id };
    const own = sheetRow && current.current.find(item => item.id === id);
    await (own ? queue.saveSheetRow({ ...wf, id }, own) : queue.saveNow({ ...wf, id }, sheetRow));
    return { id, revision: queue.revision(id) };
  }, [queue, current]);

  /** A run was refused for its revision: a revision at which the row holds this definition, if there is one to run against. */
  const revisionForRun = useCallback((wf: Workflow, id: string) => queue.revisionForRun({ ...wf, id }), [queue]);

  // A tab that took its room holds the save it was refused for.
  useEffect(() => workflowDocuments.onRoomTaken((id, revision) => { void queue.settleWithRoom(id, revision); }), [queue]);

  /** Names the tab that is in a live room with someone else in it, or none. */
  const setShared = useCallback((id: string | null) => queue.setShared(id), [queue]);

  // In a chat, a paid run's review checks the revision of its tab in the same store.
  useEffect(() => getMcpRuntime()?.readTabRevisions(id => queue.revision(id)), [queue]);

  const masked = editorMode && scopeChanging;
  return {
    queue, scopeChanging, masked, hiddenWorkflow: hiddenWorkflow.current,
    // Set while this is a cloud editor without a known account: tells which tabs hold work that nothing saves.
    signedOutWork: editorMode && !scope && !scopeChanging ? isSignedOutWork : null,
    saveStates: masked ? NO_SAVE_STATES : saveStates,
    restored: !scopeChanging && restored,
    loadError: scopeChanging ? 0 : loadError,
    retryCloudSave, addCloudWorkflow, openCloudWorkflow, newCloudWorkflow, loadLatest, saveAsCopy, saveNow,
    persistForRun, revisionForRun, setShared, adopt,
  };
}
