// The collaboration session: asking for one, signing in for it, opening and
// leaving it. Its state is the reducer below, kept in collabSessionAtom so the
// badge, the Share dialog and the settings rows read it without this code.
//
//   idle -> authPending -> joining -> active -> idle
//
// A create or a join by someone who is not signed in waits in authPending and
// runs when they are. A room that cannot be opened returns to idle.

import { useCallback, useEffect, useRef, useState } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { getCollabRemoteBase, setCollabRemoteBase } from '../../api/remoteBase';
import { clearToken } from '../../auth/authStorage';
import { cloudInviteSessionAtom, storedGuestName } from '../../auth/inviteSession';
import { promptDialog, toast } from '../../components/ui';
import { useAuth } from '../../hooks/collab/useAuth';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom } from '../../state/appAtoms';
import {
  collabRequestsAtom, collabSessionAtom, IDLE_COLLAB_SESSION, initialCollabLink,
  type CollabAuthAction, type CollabSessionState,
} from '../../state/collabSession';
import { logError } from '../../state/logging';
import { framesFromLegacyGroups } from '../../features/workflow/legacyGroups';
import { emptyWorkflow } from '../../features/workflow/openWorkflow';
import { useSettingsReady } from '../../settings/store';
import type { Workflow } from '../../types';
import { joinCloudInvite } from '../cloudInvite';
import { collabErrorMessage, recoverAndReprompt } from '../collabAuthRecovery';
import { clearCollabLinkParams, parseCollabLinkTarget, type CollabLinkTarget } from '../shareLinks';
import { sessionTransport, type OpenedRoom, type SessionShell, type SessionTransport } from './transports';
import '../../i18n/locales/en-surfaces/collab';

export type CollabSessionEvent =
  /** A create or join needs the person to sign in first. */
  | { type: 'authRequired'; action: CollabAuthAction }
  /** The person closed the sign-in dialog without signing in. */
  | { type: 'authCancelled' }
  /** A signed-in create or join is under way. */
  | { type: 'started' }
  /** The room is open. */
  | ({ type: 'opened' } & OpenedRoom)
  /** A join that could not open its workflow was given up; a session that was open stays open. */
  | { type: 'cancelled' }
  /** The create or join failed; a session that was open stays open. */
  | { type: 'failed' }
  /** `endedByHost`: the host of the room ended the session. */
  | { type: 'left'; endedByHost?: boolean };

export function collabSessionReducer(state: CollabSessionState, event: CollabSessionEvent): CollabSessionState {
  switch (event.type) {
    case 'authRequired':
      return { ...state, status: 'authPending', pending: event.action, endedByHost: undefined };
    case 'authCancelled':
      return state.status === 'authPending' ? IDLE_COLLAB_SESSION : state;
    case 'started':
      return state.status === 'active'
        ? { ...state, pending: null }
        : { ...state, status: 'joining', pending: null, endedByHost: undefined };
    case 'opened': {
      const { type: _type, ...opened } = event;
      return { ...state, ...opened, status: 'active', pending: null };
    }
    case 'cancelled':
    case 'failed':
      // A session that is open stays open: the room that could not be created or joined is another one.
      return state.status === 'joining' ? IDLE_COLLAB_SESSION : state;
    case 'left':
      return event.endedByHost ? { ...IDLE_COLLAB_SESSION, endedByHost: true } : IDLE_COLLAB_SESSION;
  }
}

// The address the open room is reached at: a host's tunnel, or null for the
// app's own backend.
let openRoomBase: string | null = null;

function dispatch(event: CollabSessionEvent): void {
  const store = getDefaultStore();
  const next = collabSessionReducer(store.get(collabSessionAtom), event);
  store.set(collabSessionAtom, next);
  // A desktop link names a tunnel before its join is asked for. A join that
  // comes to nothing gives that address up again: kept, it would be where the
  // next room is made, on somebody else's machine.
  if (event.type === 'opened') openRoomBase = getCollabRemoteBase();
  else if (next.status === 'idle') openRoomBase = null;
  if (next.status === 'idle' || event.type === 'failed' || event.type === 'cancelled') setCollabRemoteBase(openRoomBase);
}

export interface CollabSessionApi {
  session: CollabSessionState;
  /** The session may open rooms: settings and sign-in state are known. */
  ready: boolean;
  /** What the sign-in dialog needs while it is wanted. */
  authDialog: {
    open: boolean;
    cloud: boolean;
    onLogin: (name: string) => void;
    onLoginWithAccount?: () => void;
    onClose: () => void;
  };
}

export interface CollabSessionOptions {
  shell: SessionShell;
  /** The account sign-in of the hosted editor, when it is configured. */
  accountSignIn?: () => void;
  transport?: SessionTransport;
}

/**
 * Runs the collaboration session: takes the requests the shell queued (create,
 * join, leave), follows a collaboration link the page was opened with, and
 * keeps the session state current.
 */
export function useCollabSession({ shell, accountSignIn, transport = sessionTransport }: CollabSessionOptions): CollabSessionApi {
  const { t } = useTranslation();
  const session = useAtomValue(collabSessionAtom);
  const requests = useAtomValue(collabRequestsAtom);
  const config = useAtomValue(cloudConfigAtom);
  const settingsReady = useSettingsReady();
  const configResolved = config !== null;
  const editorMode = Boolean(config?.editorMode);
  // In the hosted editor the identity comes from the website session, so there
  // is no guest sign-in to do.
  const {
    authUser, authReady, showAuthDialog, setShowAuthDialog, handleAuthLogin, handleAuthClose,
  } = useAuth({ collabEnabled: session.status !== 'idle', settingsReady, accountIdentity: editorMode });
  const setAuthUser = useSetAtom(authUserAtom);
  const setRequestedWorkflowId = useSetAtom(requestedWorkflowIdAtom);
  const setInviteSession = useSetAtom(cloudInviteSessionAtom);

  const latest = useRef({ shell, t, authUser, transport });
  latest.current = { shell, t, authUser, transport };

  const requireAuth = useCallback((action: CollabAuthAction) => {
    dispatch({ type: 'authRequired', action });
    setShowAuthDialog(true);
  }, [setShowAuthDialog]);

  const create = useCallback(async () => {
    const { shell: host, t: tr, authUser: user, transport: via } = latest.current;
    if (!user) {
      requireAuth({ type: 'create' });
      return;
    }
    dispatch({ type: 'started' });
    try {
      dispatch({ type: 'opened', ...await via.create(host, tr) });
    } catch (err) {
      if (recoverAndReprompt(err, { clearToken, setAuthUser, requestCollabAuth: requireAuth, action: { type: 'create' } })) return;
      dispatch({ type: 'failed' });
      toast.error(tr('collab.appCreateLinkError'), { message: collabErrorMessage(err) });
      logError('collab.room.create', err);
    }
  }, [requireAuth, setAuthUser]);

  const join = useCallback(async (target?: CollabLinkTarget) => {
    const { shell: host, t: tr, transport: via } = latest.current;
    let joinTarget = target;
    if (!joinTarget) {
      const value = await promptDialog({
        title: tr('collab.appJoinPromptTitle'),
        message: tr('collab.appJoinPromptMessage'),
        inputLabel: tr('collab.appJoinPromptInputLabel'),
        placeholder: tr('collab.appJoinPromptPlaceholder'),
        confirmLabel: tr('collab.appJoinPromptConfirm'),
      });
      if (!value) return;
      joinTarget = parseCollabLinkTarget(value) ?? undefined;
    }
    if (!joinTarget) {
      toast.error(tr('collab.appInvalidLinkTitle'), { message: tr('collab.appInvalidLinkMessage') });
      return;
    }
    // Until the room's workflow is on screen no room is open. A join that
    // does not get there leaves the session and the tabs as they were: the
    // workflow it asked for is no longer waited for (it was already, when
    // this join had waited for a sign-in).
    const requestedBefore = getDefaultStore().get(requestedWorkflowIdAtom);
    const roomWorkflowId = joinTarget.workflowId;
    const giveUp = () => setRequestedWorkflowId(requestedBefore === roomWorkflowId ? null : requestedBefore);

    setRequestedWorkflowId(joinTarget.workflowId);
    if (!latest.current.authUser) {
      requireAuth({ type: 'join', target: joinTarget });
      return;
    }
    dispatch({ type: 'started' });
    try {
      const opened = await via.join(joinTarget, host, tr);
      if (!opened) giveUp();
      dispatch(opened ? { type: 'opened', ...opened } : { type: 'cancelled' });
    } catch (err) {
      if (recoverAndReprompt(err, { clearToken, setAuthUser, requestCollabAuth: requireAuth, action: { type: 'join', target: joinTarget } })) return;
      giveUp();
      dispatch({ type: 'failed' });
      toast.error(tr('collab.appJoinError'), { message: collabErrorMessage(err) });
      logError('collab.room.join', err);
    }
  }, [requireAuth, setAuthUser, setRequestedWorkflowId]);

  const leave = useCallback((endedByHost = false) => {
    const { shell: host, t: tr, transport: via } = latest.current;
    dispatch({ type: 'left', endedByHost });
    setRequestedWorkflowId(null);
    clearCollabLinkParams();
    via.leave(host, { endedByHost });
    if (endedByHost) toast.info(tr('collab.sessionEndedTitle'), { message: tr('collab.sessionEndedMessage') });
    else toast.info(tr('collab.appCollaborationStopped'), { message: tr('collab.appOfflineModeRestored') });
  }, [setRequestedWorkflowId]);

  // What the badge, the Share dialog, the settings rows and a desktop link asked for.
  useEffect(() => {
    const store = getDefaultStore();
    const queued = store.get(collabRequestsAtom);
    if (queued.length === 0) return;
    store.set(collabRequestsAtom, []);
    for (const request of queued) {
      if (request.type === 'create') void create();
      else if (request.type === 'join') void join(request.target);
      else leave(request.endedByHost);
    }
  }, [requests, create, join, leave]);

  // The action that waited for sign-in.
  useEffect(() => {
    if (session.status !== 'authPending' || !session.pending || !authReady || !authUser) return;
    const action = session.pending;
    if (action.type === 'create') void create();
    else void join(action.target);
  }, [authReady, authUser, create, join, session.pending, session.status]);

  // A collaboration link the page was opened with joins by itself, once. On
  // the app's own backend that is the ordinary join. The hosted editor redeems
  // the invitation the link carries instead: a guest who was here before goes
  // straight in under the name they used, anyone else is asked for a name or
  // to sign in (the account sign-in is in the page, so the join resumes when
  // the session is there).
  const autoJoinDone = useRef(false);
  const [invitePrompt, setInvitePrompt] = useState(false);
  const inviteSignInPending = useRef(false);

  const redeemInvite = useCallback(async (name: string | null) => {
    const { shell: host, t: tr } = latest.current;
    const target = initialCollabLink;
    if (!target?.inviteToken) return;
    try {
      const { session: invited, workflow } = await joinCloudInvite(target.inviteToken, name);
      setRequestedWorkflowId(target.workflowId);
      if (invited.member) {
        // A signed-in member of the owning team is in the room as a teammate.
        if (!await host.openCloudWorkflow(target.workflowId)) {
          toast.error(tr('collab.appJoinError'));
          return;
        }
        dispatch({ type: 'opened' });
        toast.success(tr('collab.appJoinedCollaboration'), { message: tr('collab.cloudCollabOn') });
        return;
      }
      // A guest takes the shared workflow, in a tab of its own, and the room
      // access that came with it.
      const definition = workflow.definition as Workflow | undefined;
      host.openRoomTab(target.workflowId, {
        content: definition && Array.isArray(definition.nodes)
          ? framesFromLegacyGroups({ ...definition, id: target.workflowId, name: workflow.name || definition.name })
          : { ...emptyWorkflow(), id: target.workflowId, name: workflow.name },
      });
      setInviteSession(invited);
      dispatch({ type: 'opened' });
      toast.success(tr('collab.appJoinedCollaboration'), {
        message: invited.role === 'viewer' ? tr('collab.joinedAsViewer') : tr('collab.joinedAsEditor'),
      });
    } catch (err) {
      toast.error(tr('collab.appJoinError'), { message: err instanceof Error ? err.message : String(err) });
      logError('collab.invite.join', err);
    }
  }, [setInviteSession, setRequestedWorkflowId]);

  useEffect(() => {
    if (autoJoinDone.current || !initialCollabLink) return;
    if (!settingsReady || !authReady || !configResolved) return;
    autoJoinDone.current = true;
    if (!editorMode) {
      void join(initialCollabLink);
      return;
    }
    if (!initialCollabLink.inviteToken) return;
    const stored = storedGuestName();
    if (stored) void redeemInvite(stored);
    else setInvitePrompt(true);
  }, [settingsReady, authReady, configResolved, editorMode, join, redeemInvite]);

  useEffect(() => {
    if (!inviteSignInPending.current || !authUser) return;
    inviteSignInPending.current = false;
    void redeemInvite(null);
  }, [authUser, redeemInvite]);

  const closeAuthDialog = useCallback(() => {
    dispatch({ type: 'authCancelled' });
    handleAuthClose();
  }, [handleAuthClose]);

  return {
    session,
    ready: settingsReady && authReady,
    authDialog: {
      open: showAuthDialog || invitePrompt,
      cloud: invitePrompt || editorMode,
      onLogin: invitePrompt
        ? name => { setInvitePrompt(false); void redeemInvite(name); }
        : handleAuthLogin,
      onLoginWithAccount: accountSignIn && (() => {
        setInvitePrompt(false);
        accountSignIn();
        inviteSignInPending.current = true;
      }),
      onClose: invitePrompt ? () => setInvitePrompt(false) : closeAuthDialog,
    },
  };
}
