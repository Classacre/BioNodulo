// The collaboration unit: everything that runs a session and keeps a room in
// step with the open tab. The shell loads it the first time a session is asked
// for (React.lazy) and talks to it through this component's props and through
// state/collabSession: it queues requests there, reads the session and the
// connection from there, and hands the open tab's edits to `collabRoom`.

import { memo, useCallback, useEffect, useMemo, useRef } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { apiPost } from '../api/client';
import { getToken } from '../auth/authStorage';
import { useEditorIdentity } from '../auth/identity';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import { useCollabPolling } from '../hooks/collab/useCollabPolling';
import { getMcpRuntime } from '../mcp/runtime';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom } from '../state/appAtoms';
import {
  collabConnectionAtom, collabPresenceAtom, collabRoom, collabRoomIdAtom, NO_COLLAB_CONNECTION,
  type CollabRoomSync,
} from '../state/collabSession';
import { logError } from '../state/logging';
import type { Workflow } from '../types';
import AuthDialog from './AuthDialog';
import { getRoster, useRoster } from './awarenessStore';
import { COLLAB_TRANSPORT } from './config';
import { RoomSync } from './roomSync';
import { useCollabSession } from './session/useCollabSession';
import type { SessionShell } from './session/transports';
import { useCollab } from './useCollab';
import { workflowToDoc } from './yjsDoc';

export interface CollabLayerProps {
  /** The workflow on screen. */
  workflowId: string;
  workflowName: string;
  /** An open tab's workflow as last rendered, by id; null when no tab holds it. */
  getWorkflow: (workflowId: string) => Workflow | null;
  /** Puts what a room holds into the tab of that workflow. */
  applyRemoteWorkflow: (workflowId: string, partial: Partial<Workflow>) => void;
  /** Changes the workflow on screen. */
  updateWorkflow: (partial: Partial<Workflow>) => void;
  openCloudWorkflow: (id: string) => Promise<boolean>;
  /** Tells the save queue which workflow a live room of several people is writing (null: none). */
  setSharedWorkflow: (workflowId: string | null) => void;
  /** Frames a workflow the room has just filled an empty tab with. */
  frameWorkflow: (workflowId: string) => void;
  /** The account sign-in of the hosted editor, when it is configured. */
  accountSignIn?: () => void;
}

function CollabLayer({
  workflowId, workflowName, getWorkflow, applyRemoteWorkflow, updateWorkflow, openCloudWorkflow,
  setSharedWorkflow, frameWorkflow, accountSignIn,
}: CollabLayerProps) {
  const shellRef = useRef({ getWorkflow, applyRemoteWorkflow, updateWorkflow, openCloudWorkflow, frameWorkflow });
  shellRef.current = { getWorkflow, applyRemoteWorkflow, updateWorkflow, openCloudWorkflow, frameWorkflow };
  const workflowIdRef = useRef(workflowId);
  workflowIdRef.current = workflowId;

  const shell = useMemo<SessionShell>(() => ({
    getWorkflow: () => shellRef.current.getWorkflow(workflowIdRef.current)!,
    updateWorkflow: partial => shellRef.current.updateWorkflow(partial),
    openCloudWorkflow: id => shellRef.current.openCloudWorkflow(id),
  }), []);
  const { session, ready, authDialog } = useCollabSession({ shell, accountSignIn });

  const editorMode = Boolean(useAtomValue(cloudConfigAtom)?.editorMode);
  const authUser = useAtomValue(authUserAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const requestedWorkflowId = useAtomValue(requestedWorkflowIdAtom);
  const identity = useEditorIdentity(workflowId);

  // A room is open for the workflow on screen while the session is active and
  // the person has an identity in it: an account, or the guest session a share
  // link gave for this very workflow. A join that is still bringing its
  // workflow on screen waits for it.
  const hasIdentity = Boolean(authUser) || Boolean(invite && invite.workflowId === workflowId);
  const roomId = (
    session.status === 'active' && ready && hasIdentity && !getMcpRuntime()
    && !(requestedWorkflowId && requestedWorkflowId !== workflowId)
  ) ? workflowId : null;
  const { room, localSessionId, connected, connecting, synced, offline, error, reconnectAttempt } = useCollab(roomId, identity);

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

  // The tab and its room document, bound for as long as that document lives.
  const syncRef = useRef<RoomSync | null>(null);
  const syncedRef = useRef(synced);
  syncedRef.current = synced;
  useEffect(() => {
    if (!room) return;
    const id = room.workflowId;
    const sync = new RoomSync(room.doc, id, {
      getWorkflow: () => shellRef.current.getWorkflow(id),
      applyRemote: partial => shellRef.current.applyRemoteWorkflow(id, partial),
      onRemoteFill: () => shellRef.current.frameWorkflow(id),
      // In the hosted editor the tab was just loaded from the saved workflow.
      adoptName: COLLAB_TRANSPORT === 'local',
    });
    syncRef.current = sync;
    sync.start(syncedRef.current);
    return () => {
      sync.stop();
      if (syncRef.current === sync) syncRef.current = null;
    };
  }, [room]);
  useEffect(() => {
    if (room && synced) syncRef.current?.markSynced();
  }, [room, synced]);
  // A rename reaches the room like any other edit.
  useEffect(() => {
    if (room?.workflowId === workflowId) syncRef.current?.bridge?.onNameChanged(workflowName);
  }, [room, workflowId, workflowName]);

  const publishSnapshot = useCallback(async (workflow: Workflow) => {
    // The cloud room keeps its own document; only the app's backend stores a
    // starting point for people who join later.
    if (COLLAB_TRANSPORT !== 'local' || !workflow.id || !getToken()) return;
    try {
      await apiPost(`/api/collab/workflows/${encodeURIComponent(workflow.id)}/snapshot`, { workflow });
    } catch (err) {
      // The room's document still carries the workflow.
      logError('collab.snapshot.publish', err);
    }
  }, []);

  useEffect(() => {
    if (!roomId) return;
    // Only edits of the room's own tab go to it, whatever is on screen by the time they are handed over.
    const bridge = () => (workflowIdRef.current === roomId ? syncRef.current?.bridge ?? null : null);
    const handle: CollabRoomSync = {
      onNodesChanged: nodes => bridge()?.onNodesChanged(nodes),
      onEdgesChanged: edges => bridge()?.onEdgesChanged(edges),
      onGroupsChanged: groups => bridge()?.onGroupsChanged(groups),
      onCommentsChanged: comments => bridge()?.onCommentsChanged(comments),
      replaceWorkflow: workflow => {
        const sync = syncRef.current;
        if (bridge() && sync) workflowToDoc(workflow, sync.doc);
        void publishSnapshot(workflow);
      },
      publishSnapshot,
      othersPresent: () => getRoster().length > 0,
    };
    collabRoom.current = handle;
    return () => {
      if (collabRoom.current === handle) collabRoom.current = null;
    };
  }, [roomId, publishSnapshot]);

  // Everyone in a live cloud room saves the same merged workflow to one row,
  // so a save of theirs is not a conflict for the others. That holds only
  // while the room is connected and someone else is in it: a tab alone in its
  // room is checked like any other.
  const others = useRoster().length;
  const liveRoomId = editorMode && connected && others > 0 ? roomId : null;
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
      cloud={authDialog.cloud}
      onLogin={authDialog.onLogin}
      onLoginWithAccount={authDialog.onLoginWithAccount}
      onClose={authDialog.onClose}
    />
  );
}

export default memo(CollabLayer);
