// What the editor shell knows about collaboration without loading it: whether
// a session was asked for, how far it has come, and the open room's
// connection. The collaboration unit (collab/CollabLayer) is loaded when a
// session is first asked for; it runs the session and writes these atoms.

import { lazy, useCallback, useEffect, useMemo, useState, type LazyExoticComponent } from 'react';
import { atom, getDefaultStore, useAtom, useAtomValue } from 'jotai';
import { setCollabHost, type CollabHost } from '../api/remoteBase';
import type CollabLayer from '../collab/CollabLayer';
import { buildCloudLandingUrl, buildCollabRoomUrl, readCollabLinkTarget, type CollabLinkTarget } from '../collab/shareLinks';
import { getMcpRuntime } from '../mcp/runtime';
import { getSetting, setSetting, useSettingsReady } from '../settings/store';
import { cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom } from './appAtoms';
import type { LivePresenceUser } from '../collab/types';
import type { Workflow, WorkflowEdge, WorkflowNode, WorkflowParameter } from '../types';

/** Something the person asked collaboration to do. */
export type CollabRequest =
  | { type: 'create' }
  /** Without a target the person is asked for a link. */
  | { type: 'join'; target?: CollabLinkTarget }
  /** `endedByHost`: the host of the room ended the session, not this person. */
  | { type: 'leave'; endedByHost?: boolean };

/** A create or join that waits for the person to sign in. */
export type CollabAuthAction = { type: 'create' } | { type: 'join'; target: CollabLinkTarget };

export type CollabSessionStatus = 'idle' | 'authPending' | 'joining' | 'active';

export interface CollabSessionState {
  status: CollabSessionStatus;
  /**
   * The host the session is with when its room is behind another machine's
   * tunnel; null for the app's own backend. Such a session needs no sign-in
   * here and is held to no switch of this app's backend.
   */
  host: CollabHost | null;
  /** What runs once the person has signed in. */
  pending: CollabAuthAction | null;
  /** The room this participant created or joined through an invitation (local transport). */
  invite: CollabLinkTarget | null;
  /**
   * Every workflow of their own this session made a link for. `invite` holds
   * the last one only, and on the join path somebody else's room as well, so
   * who may write in a room is read from here.
   */
  shared: readonly string[];
  /** The room this participant joined as someone else's guest, with the role it got there. */
  joined: { workflowId: string; role: string } | null;
  /** The public address guests reach a locally hosted room through. */
  publicBaseUrl: string | null;
  /** The share link made for a cloud workflow, with the workflow it is for, its id at the website and when it ends. */
  cloudLink: { workflowId: string; link: string; id: string; expiresAt?: string } | null;
  /** The last session ended because its host ended it (shown until the next one is asked for). */
  endedByHost?: boolean;
}

export const IDLE_COLLAB_SESSION: CollabSessionState = {
  status: 'idle', host: null, pending: null, invite: null, shared: [], joined: null, publicBaseUrl: null,
  cloudLink: null,
};

export const collabSessionAtom = atom<CollabSessionState>(IDLE_COLLAB_SESSION);

/**
 * Whether this session itself made a link for `roomId`, so that workflow is
 * this person's own in it. A room they joined as somebody else's guest is not
 * one they share, however the link that took them there was followed.
 */
export function sessionSharesRoom(session: CollabSessionState, roomId: string): boolean {
  return session.shared.includes(roomId) && session.joined?.workflowId !== roomId;
}

/** Requests the collaboration unit has not picked up yet. */
export const collabRequestsAtom = atom<CollabRequest[]>([]);

/** The workflow whose room is open, or null. Written by the collaboration unit. */
export const collabRoomIdAtom = atom<string | null>(null);

export interface CollabConnection {
  connected: boolean;
  connecting: boolean;
  /** The room's content has arrived over the open connection. */
  synced: boolean;
  /** The browser reports no network. */
  offline: boolean;
  error: string | null;
  reconnectAttempt: number;
  /** This editor's id in the room. */
  sessionId: string;
}

export const NO_COLLAB_CONNECTION: CollabConnection = {
  connected: false, connecting: false, synced: false, offline: false, error: null, reconnectAttempt: 0, sessionId: '',
};

export const collabConnectionAtom = atom<CollabConnection>(NO_COLLAB_CONNECTION);

/** The workflows whose room asked a question that waits for an answer: open, or closed without one. */
export const collabUnansweredAtom = atom<readonly string[]>([]);

/**
 * Where the work of a guest who came by a share link is. Their tab has no row
 * of its own and nothing of theirs is stored anywhere in the editor: the
 * shared session is the only place it goes, so only the room can say whether
 * it got there.
 * - `sent`: while the tab is bound to its room, whether the room holds
 *   everything written here. False while a connection is down, and from a
 *   connection that closed without another word from the room.
 * - `key`: while the tab is not bound (before the first sync, while a question
 *   waits, after Stop collaboration), the workflowSaveKey of what the tab and
 *   the room, or the invitation, last agreed on. A tab that holds anything
 *   else holds work no document counts.
 */
export type CollabGuestWork =
  | { id: string; sent: boolean }
  | { id: string; key: string };

/** Null while no guest session is open. Written by the collaboration unit. */
export const collabGuestWorkAtom = atom<CollabGuestWork | null>(null);

/** Who the backend says is in a room (local transport only; elsewhere the room's own presence is used). */
export const collabPresenceAtom = atom<LivePresenceUser[]>([]);

/**
 * The collaboration link the page was opened with (?workflow=<id>&invite=<token>),
 * read before anything rewrites the address.
 */
export const initialCollabLink: CollabLinkTarget | null = readCollabLinkTarget();

const collabLoadedAtom = atom(false);
/** The link the page was opened with is no longer followed. */
const collabLinkDroppedAtom = atom(false);

/**
 * Whether the collaboration unit is needed: something was asked of it, a
 * session is under way, the sign-in dialog is open, or the page was opened
 * with a link that joins a room. In the hosted editor ?workflow=<id> alone
 * only opens that workflow; there a link joins when it carries an invitation.
 * Once true it stays true, so the unit is loaded once and keeps its state.
 */
export function useCollabWanted(): boolean {
  const requested = useAtomValue(collabRequestsAtom).length > 0;
  const inSession = useAtomValue(collabSessionAtom).status !== 'idle';
  const signingIn = useAtomValue(showAuthDialogAtom);
  const config = useAtomValue(cloudConfigAtom);
  const linkDropped = useAtomValue(collabLinkDroppedAtom);
  const linked = Boolean(initialCollabLink) && !linkDropped && !getMcpRuntime()
    && (Boolean(initialCollabLink?.inviteToken) || (config !== null && !config.editorMode));
  const wanted = requested || inSession || signingIn || linked;
  const [loaded, setLoaded] = useAtom(collabLoadedAtom);
  useEffect(() => {
    if (wanted && !loaded) setLoaded(true);
  }, [wanted, loaded, setLoaded]);
  return loaded || wanted;
}

/**
 * Gives up on collaboration for now: what was asked for is dropped and the
 * unit is unloaded. For the unit's own failure to load or render, so that its
 * error can be closed (useCollabUnit then asks for its code again on the next
 * request).
 */
export function dismissCollab(): void {
  const store = getDefaultStore();
  store.set(collabRequestsAtom, []);
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  setCollabHost(null);
  store.set(showAuthDialogAtom, false);
  store.set(collabLinkDroppedAtom, true);
  store.set(collabLoadedAtom, false);
}

/**
 * The collaboration unit, loaded the first time a session is asked for, and
 * what closing its error does. React keeps a lazy component's rejected import
 * for good, so once the person has closed the error of a load that failed the
 * component is made anew: the next request asks for the code again. Where the
 * browser keeps the failed file as well, that request fails the same way, and
 * the error's Reload is what brings it.
 */
export function useCollabUnit(): { Unit: LazyExoticComponent<typeof CollabLayer>; dismiss: () => void } {
  const [attempt, setAttempt] = useState(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- a new attempt is a new lazy component
  const Unit = useMemo(() => lazy(() => import('../collab/CollabLayer')), [attempt]);
  const dismiss = useCallback(() => {
    dismissCollab();
    setAttempt(count => count + 1);
  }, []);
  return { Unit, dismiss };
}

/**
 * Keeps the backend's own switch in step with the session. The app's backend
 * asks for a sign-in token on runs and on its event socket only while its
 * setting bionodulo.collab.enabled is on, so the setting is on exactly while a
 * session on that backend is wanted (a guest at another host may have no token
 * for it). A session never survives a reload: a switch that was left
 * on (a closed window, a crash) is turned off when the editor starts, or the
 * next start would be refused its own events.
 */
export function useCollabBackendSwitch(): void {
  const settingsReady = useSettingsReady();
  useEffect(() => {
    if (!settingsReady) return;
    const store = getDefaultStore();
    const apply = () => {
      const { status, host } = store.get(collabSessionAtom);
      const on = status !== 'idle' && !host;
      if (getSetting('bionodulo.collab.enabled') !== on) setSetting('bionodulo.collab.enabled', on);
    };
    apply();
    return store.sub(collabSessionAtom, apply);
  }, [settingsReady]);
}

/** Asks collaboration to create, join or leave a session. Loads the unit when it is not loaded yet. */
export function requestCollab(request: CollabRequest): void {
  const store = getDefaultStore();
  store.set(collabRequestsAtom, [...store.get(collabRequestsAtom), request]);
}

/** The session as the people-facing controls show it for the workflow on screen. */
export interface CollabShare {
  /** A session is wanted or under way. */
  enabled: boolean;
  /** A link for this workflow was followed and can be joined. */
  hasJoinLink: boolean;
  /** The room Join opens without asking for a link, if one is known. */
  joinTarget: CollabLinkTarget | undefined;
  /** The address of this workflow's room; empty when there is none that others could use. */
  shareLink: string;
  /** That address lets people in who are not signed in to this host: an invitation was made for it. */
  linkCreated: boolean;
}

export function useCollabShare(workflowId: string): CollabShare {
  const session = useAtomValue(collabSessionAtom);
  const requestedWorkflowId = useAtomValue(requestedWorkflowIdAtom);
  const enabled = session.status !== 'idle';
  const invite = session.invite && session.invite.workflowId === workflowId ? session.invite : null;
  const cloudLink = session.cloudLink && session.cloudLink.workflowId === workflowId ? session.cloudLink.link : null;
  const inviteToken = invite?.inviteToken ?? null;
  const tunnelBase = session.host?.base;
  const shareLink = useMemo(() => {
    // The room is on another machine: this page's own address leads nobody to
    // it, only the invitation the person came with does.
    if (tunnelBase) return inviteToken ? buildCloudLandingUrl({ tunnelBase, workflowId, inviteToken }) : '';
    return cloudLink ?? buildCollabRoomUrl(workflowId, inviteToken, session.publicBaseUrl);
  }, [cloudLink, workflowId, inviteToken, session.publicBaseUrl, tunnelBase]);
  return {
    enabled,
    hasJoinLink: Boolean(requestedWorkflowId) && !enabled && requestedWorkflowId === workflowId,
    joinTarget: invite ?? (initialCollabLink && initialCollabLink.workflowId === workflowId ? initialCollabLink : undefined),
    shareLink,
    linkCreated: Boolean(cloudLink || inviteToken),
  };
}

/** What the open room takes from the shell: the open tab's edits. */
export interface CollabRoomSync {
  onNodesChanged: (nodes: WorkflowNode[]) => void;
  onEdgesChanged: (edges: WorkflowEdge[]) => void;
  onCommentsChanged: (comments: NonNullable<Workflow['comments']>) => void;
  onParametersChanged: (parameters: WorkflowParameter[] | undefined) => void;
  /**
   * The whole workflow was replaced (a template, an import, the assistant, a
   * restored version). Nothing is written for a viewer, who may not change
   * the room.
   */
  replaceWorkflow: (workflow: Workflow) => void;
  /** Whether this person may change the room: a viewer may not. */
  canWrite: () => boolean;
  /**
   * Whether this person may only view the session they joined, whichever tab
   * is on screen: a tab of their own has a room in the session too, which
   * they may write. Once they made a link for that tab it is theirs to share,
   * and the answer there is no.
   */
  viewerOfSession: () => boolean;
  /** Someone else is in the room right now. */
  othersPresent: () => boolean;
  /** Asks again a question about the room's tab that was closed without an answer. */
  askAgain: () => void;
}

/** The room bound to the open tab, or null. Set by the collaboration unit. */
export const collabRoom: { current: CollabRoomSync | null } = { current: null };
