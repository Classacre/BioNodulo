// The collaboration session: asking for one, signing in for it, opening and
// leaving it. Its state is the reducer below, kept in collabSessionAtom so the
// badge, the Share dialog and the settings rows read it without this code.
//
//   idle -> authPending -> joining -> active -> idle
//
// A create or a join by someone who is not signed in waits in authPending and
// runs when they are. A room that cannot be opened returns to idle.
//
// A room on another machine, behind its tunnel, has a sign-in of its own: the
// person gives a name, its host issues a guest token, and that token goes with
// the join (CollabLinkTarget.host). Their sign-in in this browser is neither
// used nor touched. It is remembered while the app runs, so whoever opens the
// link again is the same person there, and only agrees to join.
//
// The app's own backend cannot check the token of a cloud account either (a
// self-hosted app with the account's provider can). A person who is signed in
// is asked for a name when it refuses them; what it then issues is kept beside
// the account (auth/authStorage), and a refusal ends only that.

import { useCallback, useEffect, useRef, useState } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { retryEvents } from '../../api/events';
import { keepGuest, keptGuest, setCollabHost, type CollabHost } from '../../api/remoteBase';
import { clearOwnSession, clearToken, cloudAccount, type AuthSession } from '../../auth/authStorage';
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
import i18n from '../../i18n';
import { useSettingsReady } from '../../settings/store';
import type { Workflow } from '../../types';
import { joinCloudInvite } from '../cloudInvite';
import { asksForNewIdentity, collabErrorMessage, recoverAndReprompt } from '../collabAuthRecovery';
import { clearCollabLinkParams, parseCollabLinkTarget, type CollabLinkTarget } from '../shareLinks';
import { sessionTransport, type OpenedRoom, type SessionShell, type SessionTransport } from './transports';
import '../../i18n/locales/en-surfaces/collab';

export type CollabSessionEvent =
  /** A create or join needs the person to sign in first. */
  | { type: 'authRequired'; action: CollabAuthAction }
  /** The person closed the sign-in dialog without signing in. */
  | { type: 'authCancelled' }
  /** A signed-in create or join is under way. */
  | { type: 'started'; host?: CollabHost }
  /** The room is open. */
  | ({ type: 'opened' } & OpenedRoom)
  /** The backend said which role this person has now in the room they joined. */
  | { type: 'roleRead'; workflowId: string; role: string }
  /** A join that could not open its workflow was given up; a session that was open stays open. */
  | { type: 'cancelled' }
  /** The create or join failed; a session that was open stays open. */
  | { type: 'failed' }
  /** `endedByHost`: the host of the room ended the session. */
  | { type: 'left'; endedByHost?: boolean };

/** The host on another machine an action is for; null for the app's own backend. */
function hostOf(action: CollabAuthAction): CollabHost | null {
  return (action.type === 'join' && action.target.host) || null;
}

export function collabSessionReducer(state: CollabSessionState, event: CollabSessionEvent): CollabSessionState {
  switch (event.type) {
    case 'authRequired': {
      const host = hostOf(event.action);
      // Asked for a name at another host, a person who is in a session stays in it.
      if (host && state.status === 'active') return { ...state, pending: event.action };
      return { ...state, status: 'authPending', host, pending: event.action, endedByHost: undefined };
    }
    case 'authCancelled':
      if (state.status === 'active') return { ...state, pending: null };
      return state.status === 'authPending' ? IDLE_COLLAB_SESSION : state;
    case 'started':
      return state.status === 'active'
        ? { ...state, pending: null }
        : { ...state, status: 'joining', host: event.host ?? null, pending: null, endedByHost: undefined };
    case 'opened': {
      const { type: _type, ...opened } = event;
      const host = opened.host ?? null;
      // A session is with one backend: what is known of the rooms at another one goes with them.
      const kept = state.host || host ? IDLE_COLLAB_SESSION : state;
      // A link followed while this room was being opened still asks for a name at its host.
      const pending = state.pending && hostOf(state.pending) ? state.pending : null;
      // Every workflow this session really made a link for, not the last one
      // only. The join path puts somebody else's room into `invite` too, and
      // that event names it in `joined`, so such a room is left out.
      const ownLink = opened.invite && opened.joined?.workflowId !== opened.invite.workflowId
        ? opened.invite.workflowId
        : null;
      const shared = ownLink && !kept.shared.includes(ownLink) ? [...kept.shared, ownLink] : kept.shared;
      return { ...kept, ...opened, host, status: 'active', pending, shared };
    }
    case 'roleRead':
      if (state.joined?.workflowId !== event.workflowId || state.joined.role === event.role) return state;
      return { ...state, joined: { ...state.joined, role: event.role } };
    case 'cancelled':
    case 'failed':
      // A session that is open stays open: the room that could not be created or joined is another one.
      return state.status === 'joining' ? IDLE_COLLAB_SESSION : state;
    case 'left':
      return event.endedByHost ? { ...IDLE_COLLAB_SESSION, endedByHost: true } : IDLE_COLLAB_SESSION;
  }
}

function dispatch(event: CollabSessionEvent): void {
  const store = getDefaultStore();
  const next = collabSessionReducer(store.get(collabSessionAtom), event);
  // Another machine's host is where the open room's requests go, and only
  // while it is open: a join that is under way or came to nothing changes
  // nothing about where they go.
  setCollabHost(next.status === 'active' ? next.host : null, next.joined?.workflowId);
  store.set(collabSessionAtom, next);
}

/** Keeps the role in the joined room current: the session is the one place that says it. */
export function noteRoomRole(workflowId: string, role: string): void {
  dispatch({ type: 'roleRead', workflowId, role });
}

/**
 * Ends what this person hosts and says how it went: people may be in a session
 * that could not be ended, so nobody is told that it stopped. `quiet`: only
 * that is said.
 */
function endHosted(via: SessionTransport, shell: SessionShell, quiet = false): void {
  const { t } = i18n;
  const say = (open: readonly string[]) => {
    if (open.length > 0) {
      toast.error(t('collab.notEndedTitle'), {
        id: 'collab-not-ended',
        message: t('collab.notEndedMessage', { count: open.length, names: open.join(', ') }),
        duration: null,
        actions: [{ label: t('common.retry'), onClick: () => endHosted(via, shell), dismiss: true }],
      });
    } else if (!quiet) toast.info(t('collab.appCollaborationStopped'), { message: t('collab.appOfflineModeRestored') });
  };
  const open = via.leave(shell, { endedByHost: false });
  if (Array.isArray(open)) say(open);
  else void open.then(say);
}

export interface CollabSessionApi {
  session: CollabSessionState;
  /** The session may open rooms: settings and sign-in state are known. */
  ready: boolean;
  /** What the sign-in dialog needs while it is wanted. */
  authDialog: {
    open: boolean;
    cloud: boolean;
    /** The name the field starts with: the account's, or the one the person goes by already. */
    name: string;
    onLogin: (name: string) => void;
    onLoginWithAccount?: () => void;
    /** The room on another machine the name is asked for, and what the sign-in there resumes. */
    room?: { target: CollabLinkTarget; name: string; known: AuthSession | null; onGuest: (target: CollabLinkTarget, guest: AuthSession) => void };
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
  } = useAuth({
    // The app's own backend is asked who this person is only for a session on it.
    collabEnabled: session.status !== 'idle' && !session.host, settingsReady, accountIdentity: editorMode,
  });
  const setAuthUser = useSetAtom(authUserAtom);
  const setRequestedWorkflowId = useSetAtom(requestedWorkflowIdAtom);
  const setInviteSession = useSetAtom(cloudInviteSessionAtom);

  const latest = useRef({ shell, t, authUser, transport, editorMode });
  latest.current = { shell, t, authUser, transport, editorMode };

  // The cloud account whose sign-in the app's own backend has no say in. In
  // the hosted editor there is none: the account is that backend's to know,
  // and until the website has confirmed a stored one it says nothing.
  const accountBeside = useCallback(() => (latest.current.editorMode ? null : cloudAccount()), []);

  const requireAuth = useCallback((action: CollabAuthAction) => {
    // The dialog first: an account stays signed in, so with it closed the
    // waiting action would run again by itself.
    if (!hostOf(action)) setShowAuthDialog(true);
    dispatch({ type: 'authRequired', action });
  }, [setShowAuthDialog]);

  /** The app's own backend refused this person: what it issued goes. The account is not its to end. */
  const dropSignIn = useCallback(() => {
    if (accountBeside()) {
      clearOwnSession();
      return;
    }
    clearToken();
    setAuthUser(null);
  }, [accountBeside, setAuthUser]);

  const create = useCallback(async () => {
    const { shell: host, t: tr, authUser: user, transport: via } = latest.current;
    if (!user && !accountBeside()) {
      requireAuth({ type: 'create' });
      return;
    }
    dispatch({ type: 'started' });
    try {
      dispatch({ type: 'opened', ...await via.create(host, tr) });
    } catch (err) {
      if (recoverAndReprompt(err, { dropSignIn, requestCollabAuth: requireAuth, action: { type: 'create' } })) return;
      dispatch({ type: 'failed' });
      toast.error(tr('collab.appCreateLinkError'), { message: collabErrorMessage(err) });
      logError('collab.room.create', err);
    }
  }, [accountBeside, dropSignIn, requireAuth]);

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
    const { host: roomHost } = joinTarget;
    if (roomHost && !roomHost.guest) {
      requireAuth({ type: 'join', target: joinTarget });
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
    if (!roomHost && !latest.current.authUser && !accountBeside()) {
      requireAuth({ type: 'join', target: joinTarget });
      return;
    }
    dispatch({ type: 'started', host: roomHost });
    try {
      const opened = await via.join(joinTarget, host, tr);
      if (!opened) giveUp();
      else if (roomHost?.guest) keepGuest(roomHost.base, roomWorkflowId, roomHost.guest);
      // The session goes to another machine: the rooms this person hosts end, as when they leave.
      if (opened?.host) endHosted(via, host, true);
      dispatch(opened ? { type: 'opened', ...opened } : { type: 'cancelled' });
    } catch (err) {
      // What another machine's host refuses is its own guest token, which is
      // dropped with this join. It says nothing about the sign-in here.
      if (!roomHost && recoverAndReprompt(err, { dropSignIn, requestCollabAuth: requireAuth, action: { type: 'join', target: joinTarget } })) return;
      giveUp();
      if (roomHost?.guest && roomHost.guest === keptGuest(roomHost.base, roomWorkflowId) && asksForNewIdentity(err)) {
        // It no longer knows them by the token of an earlier opening: they give a name, as at the first one.
        keepGuest(roomHost.base, roomWorkflowId, null);
        requireAuth({ type: 'join', target: { ...joinTarget, host: { ...roomHost, guest: null } } });
        return;
      }
      dispatch({ type: 'failed' });
      toast.error(tr('collab.appJoinError'), { message: collabErrorMessage(err) });
      logError('collab.room.join', err);
    }
  }, [accountBeside, dropSignIn, requireAuth, setRequestedWorkflowId]);

  const leave = useCallback((endedByHost = false) => {
    const { shell: host, t: tr, transport: via } = latest.current;
    dispatch({ type: 'left', endedByHost });
    setRequestedWorkflowId(null);
    clearCollabLinkParams();
    if (endedByHost) toast.info(tr('collab.sessionEndedTitle'), { message: tr('collab.sessionEndedMessage') });
    else endHosted(via, host);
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

  // The action that waited for sign-in. One for another machine's host waits
  // for the name given to that host (below), whoever is signed in here.
  //
  // An account stays signed in while the dialog asks for a name, so there the
  // answer is that the dialog is gone (closing it drops the action). In the
  // hosted editor the account itself is what was waited for.
  useEffect(() => {
    if (session.status !== 'authPending' || !session.pending || !authReady || !authUser) return;
    if (showAuthDialog && !editorMode) return;
    const action = session.pending;
    if (hostOf(action)) return;
    if (action.type === 'create') void create();
    else void join(action.target);
  }, [authReady, authUser, create, editorMode, join, session.pending, session.status, showAuthDialog]);

  const joinAsGuest = useCallback((target: CollabLinkTarget, guest: AuthSession) => {
    // The dialog was closed, or another link was followed, while the host answered.
    const { pending } = getDefaultStore().get(collabSessionAtom);
    if (!target.host || pending?.type !== 'join' || pending.target !== target) return;
    void join({ ...target, host: { ...target.host, guest } });
  }, [join]);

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
      dispatch({ type: 'opened', joined: { workflowId: target.workflowId, role: invited.role } });
      toast.success(tr('collab.appJoinedCollaboration'), {
        message: invited.role === 'viewer' ? tr('collab.joinedAsViewer') : tr('collab.joinedAsEditor'),
      });
    } catch (err) {
      // A link that ended or was cancelled is not found, like one that never was.
      const ended = (err as { status?: unknown } | null)?.status === 404;
      toast.error(tr('collab.appJoinError'), {
        message: ended ? tr('collab.connectionSessionEnded') : err instanceof Error ? err.message : String(err),
      });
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

  const { pending } = session;
  const guestRoom = pending?.type === 'join' && pending.target.host ? pending.target : null;
  const dialogOpen = showAuthDialog || invitePrompt || Boolean(guestRoom);
  // Right after a start a stored account is not in the page's state yet.
  const known = dialogOpen ? authUser ?? accountBeside() : null;
  const knownName = known && known.name !== known.id ? known.name : '';

  return {
    session,
    ready: settingsReady && authReady,
    authDialog: {
      open: dialogOpen,
      cloud: invitePrompt || editorMode,
      name: editorMode ? '' : knownName,
      onLogin: invitePrompt
        ? name => { setInvitePrompt(false); void redeemInvite(name); }
        : name => {
          handleAuthLogin(name);
          // The account stays who the person is, so nothing else says that there is a new token.
          if (accountBeside()) retryEvents();
        },
      onLoginWithAccount: accountSignIn && (() => {
        setInvitePrompt(false);
        accountSignIn();
        inviteSignInPending.current = true;
      }),
      room: guestRoom?.host ? {
        target: guestRoom, name: knownName, known: keptGuest(guestRoom.host.base, guestRoom.workflowId), onGuest: joinAsGuest,
      } : undefined,
      onClose: invitePrompt ? () => setInvitePrompt(false) : closeAuthDialog,
    },
  };
}
