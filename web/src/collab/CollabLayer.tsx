// The collaboration unit: everything that runs a session and keeps a room in
// step with the open tab. The shell loads it the first time a session is asked
// for (React.lazy) and talks to it through this component's props and through
// state/collabSession: it queues requests there, reads the session and the
// connection from there, and hands the open tab's edits to `collabRoom`.

import { memo, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import type * as Y from 'yjs';
import { apiGet } from '../api/client';
import { isTunnelGuest, useEditorIdentity } from '../auth/identity';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import { toast } from '../components/ui';
import { foreignContent, noteForeignContent } from '../features/runs/foreignContent';
import { workflowDocuments } from '../features/workflow/documents';
import { newestOf } from '../features/workflow/newest';
import { workflowSaveKey } from '../features/workflow/openWorkflow';
import { useCollabPolling } from '../hooks/collab/useCollabPolling';
import i18n from '../i18n';
import { getMcpRuntime } from '../mcp/runtime';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom } from '../state/appAtoms';
import {
  collabConnectionAtom, collabGuestWorkAtom, collabPresenceAtom, collabRoom, collabRoomIdAtom, collabSessionAtom,
  collabUnansweredAtom, NO_COLLAB_CONNECTION, requestCollab, sessionSharesRoom,
  type CollabRoomSync,
} from '../state/collabSession';
import { logError } from '../state/logging';
import type { Workflow } from '../types';
import { createWorkflowId } from '../utils/workflowId';
import AuthDialog from './AuthDialog';
import { getRoster, useRoster } from './awarenessStore';
import type { WorkflowYjsBridge } from './bridge';
import { COLLAB_TRANSPORT } from './config';
import type { RoomRole } from './firstSync';
import type { RoomDelivery } from './roomDelivery';
import { RoomDocs } from './roomDocs';
import { askRoomQuestion } from './roomQuestions';
import { isBlank, RoomSync, rowBase, workflowOfSaveKey, type RoomHost } from './roomSync';
import { openCopyTab, openRoomTab, type TabShell } from './roomTab';
import { noteRoomRole, useCollabSession } from './session/useCollabSession';
import { askRoomRole, type SessionShell } from './session/transports';
import type { LivePresenceUser } from './types';
import { useCollab, type AskRole } from './useCollab';
import { docContentId, readRoomStamp, roomContentId, workflowToDoc, writeRoomStamp } from './yjsDoc';
import '../features/workflow/roomSteps';
import '../i18n/locales/en-surfaces/collab';

export interface CollabLayerProps {
  /** The workflow on screen. */
  workflowId: string;
  workflowName: string;
  /** The ids of the open tabs, one per line: a room's document lives as long as its tab. */
  openWorkflowIds: string;
  /** The open tabs as last rendered, the place of the one on screen, and which hold work not stored yet. */
  getTabs: TabShell['getTabs'];
  /** Changes the tab at a place. */
  updateTab: TabShell['updateTab'];
  /**
   * Puts what a room holds into the tab of that workflow: not an edit of this
   * person's. `change` is applied to the tab as it is when it lands.
   */
  applyRemoteTab: (workflowId: string, change: (tab: Workflow) => Partial<Workflow>) => void;
  /** Adds a blank tab after the last one, and shows it unless told not to. */
  addTab: TabShell['addTab'];
  showTab: (index: number) => void;
  openCloudWorkflow: (id: string) => Promise<boolean>;
  /** Tells the save queue which workflow a live room of several people is writing (null: none). */
  setSharedWorkflow: (workflowId: string | null) => void;
  /** Frames a workflow the room has just filled an empty tab with. */
  frameWorkflow: (workflowId: string) => void;
  /** The account sign-in of the hosted editor, when it is configured. */
  accountSignIn?: () => void;
}

/** The roles that may change a room. */
const WRITE_ROLES = new Set(['owner', 'editor']);

/** The room this person joined as a guest, as the session holds it now, also where it is not drawn yet. */
const joinedRoom = () => getDefaultStore().get(collabSessionAtom).joined;

/**
 * Asks the backend at a new connection which role this person has in the room
 * they joined, keeps the session's word on it current, and tells the person
 * when they may no longer edit, or may again. Nothing is asked for a cloud
 * room, whose token says it, nor for a room of one's own.
 */
const askRole: AskRole = (workflowId, stillOpen) => {
  if (COLLAB_TRANSPORT === 'cloud' || joinedRoom()?.workflowId !== workflowId) return null;
  return askRoomRole(workflowId, getDefaultStore().get(collabSessionAtom).host).then(role => {
    const before = joinedRoom();
    // An answer that comes after its connection closed may be older than the one of the next.
    if (!stillOpen() || before?.workflowId !== workflowId) return null;
    noteRoomRole(workflowId, role);
    const could = WRITE_ROLES.has(before.role);
    const canWrite = WRITE_ROLES.has(role);
    if (could && !canWrite) toast.info(i18n.t('collab.nowViewerTitle'), { message: i18n.t('collab.nowViewerMessage') });
    if (!could && canWrite) toast.info(i18n.t('collab.nowEditorTitle'));
    return { canWrite, lowered: could && !canWrite };
  });
};

function CollabLayer({
  workflowId, workflowName, openWorkflowIds, getTabs, updateTab, applyRemoteTab, addTab, showTab,
  openCloudWorkflow, setSharedWorkflow, frameWorkflow, accountSignIn,
}: CollabLayerProps) {
  const shellRef = useRef({ getTabs, updateTab, applyRemoteTab, addTab, showTab, openCloudWorkflow, frameWorkflow });
  shellRef.current = { getTabs, updateTab, applyRemoteTab, addTab, showTab, openCloudWorkflow, frameWorkflow };
  // A room is tied to its workflow: its tab is found by workflow id, never by what is on screen.
  const [tabOf] = useState(() => (id: string): Workflow | null => (
    shellRef.current.getTabs().workflows.find(tab => tab.id === id) ?? null
  ));
  const workflowIdRef = useRef(workflowId);
  workflowIdRef.current = workflowId;
  // Where a share-link guest's work is (collabGuestWorkAtom), set below.
  const guestWork = useRef<(id: string, delivery: RoomDelivery, beside: boolean) => void>(() => undefined);
  // The room documents of this session, one per open tab whose room was opened.
  // A room of the app's backend has no revisions to tell a tab's age by, so
  // what each tab last shared with its room is remembered in this browser.
  const [docs] = useState(() => new RoomDocs(
    COLLAB_TRANSPORT === 'local',
    (id, delivery, dropped) => guestWork.current(id, delivery, dropped),
  ));
  // A document holds what one person has not sent yet, and what is remembered
  // is that person's: neither outlives them. This is the first effect of the
  // unit, so nothing reads the documents of whoever was here before.
  const authUser = useAtomValue(authUserAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const guest = invite && !invite.member ? invite : null;
  // At another machine's host this person is the guest it knows them as.
  const tunnel = useAtomValue(collabSessionAtom).host;
  const person = `${authUser?.id ?? ''}\n${guest ? `${guest.workflowId}\n${guest.name}` : ''}`
    + (tunnel?.guest ? `\n${tunnel.base}\n${tunnel.guest.user.id}` : '');
  useEffect(() => {
    docs.setOwner(person);
  }, [docs, person]);

  // Who this person is in the room of a workflow (set below, with the rooms' hosts).
  const roleOf = useRef<(id: string) => RoomRole>(() => 'localHost');
  // What an invitation handed a joined room's tab, until its room opens: the
  // state edits made while the room was on its way were made from.
  const [openedWith] = useState(() => new Map<string, Workflow>());
  const shell = useMemo<SessionShell>(() => ({
    getWorkflow: () => tabOf(workflowIdRef.current)!,
    openRoomTab: (id, room = {}) => {
      if (room.content && !docs.get(id)?.sync) openedWith.set(id, { ...room.content, id });
      openRoomTab(shellRef.current, id, {
        content: room.content,
        // An open tab of that id is the room's tab only when it holds nothing,
        // what the invitation hands over, or what it held when it last matched
        // the room. Anything else is the person's own and stays theirs.
        isRoomsTab: open => Boolean(room.own || isBlank(open) || docs.get(id)?.sync?.bound)
          || roomContentId(open) === (room.content ? roomContentId(room.content) : docs.matchedContent(id)),
        othersWithTabOnScreen: getRoster().length > 0,
      });
      // Opening a whole workflow into a tab ends with the canvas framing it.
      if (room.content) shellRef.current.frameWorkflow(id);
    },
    openCloudWorkflow: id => shellRef.current.openCloudWorkflow(id),
    hostedRooms: () => docs.ids().filter(id => roleOf.current(id) === 'localHost'),
  }), [docs, openedWith, tabOf]);
  const { session, ready, authDialog } = useCollabSession({ shell, accountSignIn });

  const editorMode = Boolean(useAtomValue(cloudConfigAtom)?.editorMode);
  const requestedWorkflowId = useAtomValue(requestedWorkflowIdAtom);
  const identity = useEditorIdentity(workflowId);
  const who = useRef({ session, invite });
  who.current = { session, invite };

  // Nor does a document outlive the session or its tab.
  const sessionActive = session.status === 'active';
  useEffect(() => {
    if (sessionActive) return;
    docs.dropAll();
    openedWith.clear();
  }, [docs, openedWith, sessionActive]);
  useEffect(() => {
    docs.retain(new Set(openWorkflowIds.split('\n')));
  }, [docs, openWorkflowIds]);
  useEffect(() => () => docs.dropAll(), [docs]);
  useEffect(() => {
    const remember = () => docs.rememberAll();
    const whenHidden = () => { if (document.visibilityState === 'hidden') remember(); };
    window.addEventListener('pagehide', remember);
    document.addEventListener('visibilitychange', whenHidden);
    return () => {
      window.removeEventListener('pagehide', remember);
      document.removeEventListener('visibilitychange', whenHidden);
    };
  }, [docs]);

  // A room is open for the workflow on screen while the session is active and
  // the person has an identity in it: an account, or the guest session a share
  // link gave for this very workflow. The host of a room behind a tunnel gave
  // its guest token for the room that was joined: the other tabs of this
  // person are not shown to that machine. A join that is still bringing its
  // workflow on screen waits for it.
  const hasIdentity = session.host
    ? session.joined?.workflowId === workflowId
    : Boolean(authUser) || Boolean(invite && invite.workflowId === workflowId);
  const roomId = (
    sessionActive && ready && hasIdentity && !getMcpRuntime()
    && !(requestedWorkflowId && requestedWorkflowId !== workflowId)
  ) ? workflowId : null;
  const {
    room, localSessionId, connected, connecting, synced, offline, error, reconnectAttempt, endedByHost,
  } = useCollab(roomId, identity, docs, person, askRole);
  // The host ended the session: this person's goes too, and the workflow stays in its tab.
  useEffect(() => {
    if (endedByHost) requestCollab({ type: 'leave', endedByHost: true });
  }, [endedByHost]);

  const setRoomId = useSetAtom(collabRoomIdAtom);
  useEffect(() => {
    setRoomId(roomId);
    return () => setRoomId(null);
  }, [roomId, setRoomId]);

  const setConnection = useSetAtom(collabConnectionAtom);
  useEffect(() => {
    setConnection({ connected, connecting, synced, offline, error, reconnectAttempt, sessionId: localSessionId });
  }, [connected, connecting, synced, offline, error, reconnectAttempt, localSessionId, setConnection]);
  useEffect(() => () => setConnection(NO_COLLAB_CONNECTION), [setConnection]);

  // Drawn again once a tab is bound to its room: a document's sync is not state of this component.
  const [, noteBound] = useReducer((count: number) => count + 1, 0);
  // What a room's first sync is decided from, and what it may do to its tab.
  const [hostOf] = useState(() => (id: string): Omit<RoomHost, 'delivered'> => {
    const guestOf = () => {
      const now = who.current.invite;
      return now && !now.member && now.workflowId === id ? now : null;
    };
    const role = (): RoomRole => {
      if (COLLAB_TRANSPORT === 'cloud') return guestOf() ? 'cloudGuest' : 'cloudMember';
      return who.current.session.joined?.workflowId === id || isTunnelGuest() ? 'localGuest' : 'localHost';
    };
    const canWrite = () => {
      if (COLLAB_TRANSPORT === 'cloud') return guestOf()?.role !== 'viewer';
      const joined = joinedRoom();
      return joined?.workflowId === id ? WRITE_ROLES.has(joined.role) : true;
    };
    return {
      getWorkflow: () => tabOf(id),
      openedWith: () => {
        const content = openedWith.get(id) ?? null;
        openedWith.delete(id);
        return content;
      },
      handedRevision: () => guestOf()?.rowRevision ?? undefined,
      applyRemote: change => shellRef.current.applyRemoteTab(id, change),
      onRemoteFill: () => shellRef.current.frameWorkflow(id),
      role,
      canWrite,
      countOthers: () => {
        // The cloud room sends who is in it before its content. The app's
        // backend sends a newcomer nobody until they move, so it is asked.
        const seen = getRoster().length;
        if (COLLAB_TRANSPORT === 'cloud') return seen;
        return apiGet<{ users?: LivePresenceUser[] }>('/api/collab/presence').then(presence => {
          const there = (presence.users ?? []).filter(user => user.workflow_id === id && user.session_id !== sessionIdRef.current);
          return Math.max(seen, there.length);
        }, (err: unknown) => {
          logError('collab.presence.fetch', err);
          return seen > 0 ? seen : null;
        });
      },
      savedBase: () => rowBase(workflowDocuments, id, tabOf(id)),
      matched: () => docs.matchedContent(id),
      leftUnconfirmed: () => docs.leftUnconfirmed(id),
      noteMatched: (content, confirmed) => docs.noteMatched(id, content, confirmed),
      beforeReplace: () => workflowDocuments.contentReplaced(id, tabOf(id) ?? undefined),
      ask: askRoomQuestion,
      onUnanswered: waiting => {
        const store = getDefaultStore();
        const ids = store.get(collabUnansweredAtom).filter(other => other !== id);
        store.set(collabUnansweredAtom, waiting ? [...ids, id] : ids);
      },
      keepCopy: (workflow, of) => {
        const name = workflow.name || i18n.t('common.untitled');
        const copy = {
          ...workflow,
          id: createWorkflowId(),
          name: of === 'mine' ? i18n.t('cloudSave.copyName', { name }) : i18n.t('collab.firstSync.sessionCopyName', { name }),
        };
        // The session's version was not made here; a copy of the tab is what the tab was.
        if (of === 'mine') foreignContent.copy(id, copy.id);
        else noteForeignContent(null, copy);
        openCopyTab(shellRef.current, copy);
        // A viewer was not asked, so they are told.
        if (of === 'mine' && !canWrite()) toast.info(i18n.t('collab.viewerCopyKept'), { message: copy.name });
      },
      onBound: () => {
        stampRef.current(id, 'bound');
        roomSeen.current(id);
        noteBound();
      },
      onRoomSeen: () => roomSeen.current(id),
      // No action and no automatic restore: the person's own Undo still holds
      // their version, and using it would replace the colleague's in turn.
      onSubgraphReplaced: nodeId => {
        const step = tabOf(id)?.nodes.find(node => node.id === nodeId);
        const name = step?.ui?.title || step?.node_info?.display_name || i18n.t('canvas.subgraphFallbackName');
        toast.warning(i18n.t('collab.subgraphReplaced.title', { name }), {
          id: `collab-subgraph-replaced:${id}:${nodeId}`,
          message: i18n.t('collab.subgraphReplaced.message'),
          duration: null,
        });
      },
    };
  });
  roleOf.current = id => hostOf(id).role();
  const sessionIdRef = useRef(localSessionId);
  sessionIdRef.current = localSessionId;

  // A share-link guest's work lives in their tab and in the room, nowhere
  // else: no row is theirs to save to and the editor stores nothing of it. So
  // the room is the only thing that can say whether their work left the page,
  // and it says it here (useWorkflow reads the atom and marks the tab, asks
  // before it is closed and offers a downloaded copy).
  // `beside`: the tab is not in the room - its document is not bound yet, or is
  // gone - so what the room holds of it is all it will ever hold, and the tab
  // is judged against that from here on by what it holds.
  guestWork.current = (id, delivery, beside) => {
    if (COLLAB_TRANSPORT !== 'cloud') return;
    const host = hostOf(id);
    if (host.role() !== 'cloudGuest' || !host.canWrite()) return;
    const tab = tabOf(id);
    if (!tab) return;
    getDefaultStore().set(collabGuestWorkAtom, beside
      ? (delivery.carried ? { id, key: workflowSaveKey(tab) } : { id, sent: false })
      : { id, sent: !delivery.unsent });
  };
  // Nothing of a guest's is followed once their session is not theirs any more.
  const guestWorkflowId = guest?.workflowId ?? null;
  useEffect(() => {
    if (guestWorkflowId) return;
    getDefaultStore().set(collabGuestWorkAtom, null);
  }, [guestWorkflowId]);
  useEffect(() => () => getDefaultStore().set(collabGuestWorkAtom, null), []);

  // A team member writes into the room which saved revision it holds: whoever
  // opens the room later reads from that stamp whether the room or their row
  // is the newer one. The stamp names a revision and the content saved as it.
  //
  // A revision that a save or a load of this tab confirmed while the tab is
  // bound stamps the room also when the room has moved on since. What a bound
  // tab saves is a state of its room, so the room is that revision plus later
  // edits, and the content named with the revision tells a reader that the
  // room holds more. Stamping only a room that still held exactly what was
  // saved left a session people were editing without a stamp for most of its
  // saves, and a team member who joined could not tell it from a stale room.
  //
  // Two kinds of revision are another matter, and stamp the room only while
  // it holds exactly what the row holds there:
  // - the one a tab already had when it bound: the tab may have just taken a
  //   room that has nothing to do with that revision;
  // - one the save queue read from the row and moved the tab onto (a refused
  //   save whose row the tab holds all changes of, a room that was left).
  //   Nothing of this tab is confirmed there: the row holds somebody else's
  //   form of the content, and if the tab's own save never lands, the room
  //   would stay stamped with a revision it never held and be taken, without
  //   a question, by whoever wrote that revision. A colleague's save from the
  //   room stamps the room itself, and this tab's resend stamps it once it is
  //   confirmed.
  const [boundAt] = useState(() => new WeakMap<Y.Doc, string | undefined>());
  const stampRef = useRef((id: string, when: 'bound' | 'saved') => {
    const entry = docs.get(id);
    if (!entry) return;
    if (when === 'bound') boundAt.set(entry.doc, workflowDocuments.updatedAt(id));
    if (COLLAB_TRANSPORT !== 'cloud' || !entry.sync?.bound || hostOf(id).role() !== 'cloudMember') return;
    const baseline = workflowDocuments.baseline(id);
    if (!baseline?.savedKey || !baseline.updatedAt || baseline.conflict) return;
    const stamp = readRoomStamp(entry.doc);
    if (newestOf(baseline.updatedAt, stamp) === 'room') return;
    const saved = workflowOfSaveKey(baseline.savedKey);
    const content = roomContentId(saved);
    const confirmedSinceBound = when === 'saved' && !baseline.rebased
      && boundAt.has(entry.doc) && boundAt.get(entry.doc) !== baseline.updatedAt;
    if (confirmedSinceBound || content === docContentId(entry.doc, saved)) writeRoomStamp(entry.doc, { revision: baseline.updatedAt, content });
  });
  // What the room of a bound tab says by now: when the two are bound, when the
  // room's content has arrived again, and when its stamp changes. The save
  // queue reads the stamp from the documents (a refused save is the room's
  // only when the stamp says so), so it is handed over only from a tab that is
  // bound: a document whose first sync is not decided holds a stamp its tab
  // knows nothing of. A conflict the tab met while the room's content or the
  // colleague's stamp was on its way may be settled by now (settleWithRoom).
  // And this tab's own confirmed save stamps once more: two members who stamp
  // at the same moment write one key, and the room keeps one of the two
  // whatever their revisions are, so the later save says so again.
  const roomSeen = useRef((id: string) => {
    const entry = docs.get(id);
    if (!entry?.sync?.bound) return;
    const stamp = readRoomStamp(entry.doc);
    workflowDocuments.noteRoomStamp(id, stamp?.revision ?? null);
    stampRef.current(id, 'saved');
    if (stamp && COLLAB_TRANSPORT === 'cloud' && hostOf(id).role() === 'cloudMember') {
      workflowDocuments.announceRoomTaken(id, stamp.revision);
    }
  });
  useEffect(() => {
    const stamped = new Map<string, string | undefined>();
    return workflowDocuments.subscribe(() => {
      for (const id of docs.ids()) {
        // Only a revision this editor has not looked at yet: the saved state
        // of every tab is announced together.
        const revision = workflowDocuments.updatedAt(id);
        if (stamped.get(id) === revision) continue;
        stamped.set(id, revision);
        stampRef.current(id, 'saved');
      }
    });
  }, [docs]);

  // The tab and its room document. The first sync decides once what they do
  // with each other; after that they stay bound while the tab is open.
  const syncedRef = useRef(synced);
  syncedRef.current = synced;
  useEffect(() => {
    if (!room) return;
    const entry = docs.entry(room.workflowId, () => room.doc);
    if (entry.doc !== room.doc || entry.sync) return;
    const host = hostOf(room.workflowId);
    const { delivery } = entry;
    // Until a connection says otherwise.
    if (!host.canWrite()) delivery.accepted = false;
    // The app's own backend answers only the one who asked, so it is known
    // exactly what the room holds; a cloud room answers every socket in it, so
    // the most that can be told there is that nothing was left behind.
    const delivered = () => (COLLAB_TRANSPORT === 'cloud' ? delivery.carried : delivery.settled);
    // Until the first sync a guest's tab is beside the room: their work is
    // what it holds beyond the content the invitation handed over. Only at
    // that opening - a guest who comes back keeps what was noted at the drop.
    if (openedWith.has(room.workflowId)) guestWork.current(room.workflowId, delivery, true);
    entry.sync = new RoomSync(room.doc, room.workflowId, {
      ...host,
      delivered,
      onBound: () => {
        host.onBound?.();
        guestWork.current(room.workflowId, delivery, false);
      },
    });
    // Goes with the document when that is dropped.
    room.doc.getMap('meta').observe(event => {
      if (event.keysChanged.has('saved')) roomSeen.current(room.workflowId);
    });
    entry.sync.start(syncedRef.current);
  }, [docs, hostOf, openedWith, room]);
  useEffect(() => {
    const sync = room && synced ? docs.get(room.workflowId)?.sync : null;
    if (!sync) return;
    sync.markSynced();
    // The connection closes, or its tab leaves the screen: the room is out of sight.
    return () => sync.markAway();
  }, [docs, room, synced]);
  useEffect(() => {
    docs.get(roomId)?.sync?.resume();
  }, [docs, roomId]);
  // A rename reaches the room like any other edit. Only a rename: the name a
  // tab shows when its room binds is not one (the room has it already, or the
  // tab has just taken the room's and does not show it yet), and a tab renamed
  // while another was on screen hands its name over when it comes back.
  const shownName = useRef<{ workflowId: string; name: string } | null>(null);
  useEffect(() => {
    const before = shownName.current;
    shownName.current = { workflowId, name: workflowName };
    if (roomId !== workflowId || before?.workflowId !== workflowId || before.name === workflowName) return;
    docs.get(roomId)?.sync?.bridge?.onNameChanged(workflowName);
  }, [docs, roomId, workflowId, workflowName]);

  useEffect(() => {
    if (!roomId) return;
    // Only edits of the room's own tab go to it, whatever is on screen by the
    // time they are handed over, and only once the first sync has bound the
    // two: until then the tab is worked on like any tab, and what was done to
    // it meanwhile is settled when the room's content is there.
    const bound = () => {
      const sync = workflowIdRef.current === roomId ? docs.get(roomId)?.sync : null;
      return sync?.bridge ? { sync, bridge: sync.bridge } : null;
    };
    const edit = <T,>(write: (bridge: WorkflowYjsBridge, value: T) => void) => (value: T) => {
      const target = bound();
      if (target) write(target.bridge, value);
    };
    const handle: CollabRoomSync = {
      onNodesChanged: edit((bridge, nodes) => bridge.onNodesChanged(nodes)),
      onEdgesChanged: edit((bridge, edges) => bridge.onEdgesChanged(edges)),
      onCommentsChanged: edit((bridge, comments) => bridge.onCommentsChanged(comments)),
      onParametersChanged: edit((bridge, parameters) => bridge.onParametersChanged(parameters)),
      replaceWorkflow: workflow => {
        const target = bound();
        // The room's server refuses a viewer's writes too: written here, they
        // would leave this document apart from the room until it is reopened.
        if (!target || !hostOf(roomId).canWrite()) return;
        workflowToDoc(workflow, target.sync.doc);
      },
      canWrite: () => hostOf(roomId).canWrite(),
      // The session says who this person joined it as. An invitation is known
      // beyond the session it opened, and speaks of its own workflow only.
      // Every workflow of their own they made a link for is theirs in it too,
      // the earlier ones as well as the last.
      viewerOfSession: () => {
        const session = getDefaultStore().get(collabSessionAtom);
        const sharesIt = sessionSharesRoom(session, roomId);
        const { joined } = session;
        return !hostOf(roomId).canWrite() || Boolean(joined && !sharesIt && !WRITE_ROLES.has(joined.role));
      },
      othersPresent: () => getRoster().length > 0,
      askAgain: () => docs.get(roomId)?.sync?.resume(),
    };
    collabRoom.current = handle;
    return () => {
      if (collabRoom.current === handle) collabRoom.current = null;
    };
  }, [docs, hostOf, roomId]);

  // Everyone in a live cloud room saves the same merged workflow to one row,
  // so a save of theirs is not a conflict for the others. That holds only
  // while the room is connected and someone else is in it: a tab alone in its
  // room is checked like any other. And it holds only for a tab that is bound
  // to its room. Until the first sync has decided, and while its question
  // waits for an answer, the tab is beside the room, not in it: the row may
  // hold a save the tab knows nothing of, and that is a change from elsewhere
  // for it. The save queue counts what the row holds when a room stops being
  // named as the room's last save (leaveRoom), which the tab's next save may
  // replace. So a room is not named before the tab holds what the room held,
  // nor in the render in which its tab comes back on screen, where the
  // connection and the people are still those of the room before (`room` is null).
  const others = useRoster().length;
  const inRoom = room !== null && Boolean(docs.get(roomId)?.sync?.bound);
  const liveRoomId = editorMode && connected && others > 0 && inRoom ? roomId : null;
  useEffect(() => {
    setSharedWorkflow(liveRoomId);
  }, [setSharedWorkflow, liveRoomId]);
  useEffect(() => () => setSharedWorkflow(null), [setSharedWorkflow]);

  const setPresence = useSetAtom(collabPresenceAtom);
  const localRoomOpen = COLLAB_TRANSPORT === 'local' && Boolean(roomId);
  useCollabPolling({ collabEnabled: localRoomOpen, setLivePresenceUsers: setPresence });
  useEffect(() => {
    if (!localRoomOpen) setPresence([]);
  }, [localRoomOpen, setPresence]);

  return (
    <AuthDialog
      isOpen={authDialog.open}
      purpose={session.pending?.type === 'create' ? 'create' : 'join'}
      cloud={authDialog.cloud}
      name={authDialog.name}
      room={authDialog.room}
      onLogin={authDialog.onLogin}
      onLoginWithAccount={authDialog.onLoginWithAccount}
      onClose={authDialog.onClose}
    />
  );
}

export default memo(CollabLayer);
