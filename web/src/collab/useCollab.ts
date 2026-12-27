import { useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { getDefaultStore } from 'jotai';
import { useTranslation } from 'react-i18next';
import type * as Y from 'yjs';
import type { WebsocketProvider } from 'y-websocket';
import { createWorkflowDoc } from './yjsDoc';
import { attachAwareness, setLocalUser } from './awarenessStore';
import { onRoomArrived } from './roomArrival';
import { confirmDelivery, type RoomDelivery } from './roomDelivery';
import type { RoomDocs } from './roomDocs';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import { getCollabClientToken, WebsiteApiError } from '../api/website';
import { collabToken, getCollabHost, type CollabHost } from '../api/remoteBase';
import { logError } from '../state/logging';
import { appWebSocketUrl } from '../utils/appBase';
import { isChunkLoadError } from '../utils/chunkLoad';
import { renewGuestRoom, roomExpiryMs } from './cloudInvite';
import { CLOUD_COLLAB_HOST, COLLAB_TRANSPORT } from './config';
import type { CollabUser } from './types';
import '../i18n/locales/en-surfaces/collab';

/**
 * The app's own collaboration socket closes with these when it refuses a
 * participant. A change of their role closes it with 4411, which is not one of
 * them: the provider connects again, and the role is asked at that connection.
 */
const AUTH_CLOSE_CODES = new Set([4401, 4403]);
/** ... and with this one when the host of the room ended the session. */
const SESSION_ENDED_CLOSE_CODE = 4410;

/** A room token is renewed this long before it expires. */
export const TOKEN_RENEW_BEFORE_MS = 5 * 60_000;
/** How long a connection waits to hear which role this person has before the first sync goes on with the role known so far. */
export const ROLE_WAIT_MS = 3000;

/** A token minted less than this ago is not why a connection failed. */
const TOKEN_FRESH_MS = 60_000;
/** How soon a renewal that could not reach the website is tried again. */
const RENEW_RETRY_MS = 30_000;
/** Refused renewals in a row, with the room unreachable, before the session is called over. */
export const MAX_REFUSED_RENEWALS = 3;

export interface CollabRoomState {
  /** The room's document and the workflow it belongs to, or null while no room is open. */
  room: { doc: Y.Doc; workflowId: string } | null;
  localSessionId: string;
  connected: boolean;
  connecting: boolean;
  /** The room's content has arrived over the open connection. */
  synced: boolean;
  offline: boolean;
  error: string | null;
  reconnectAttempt: number;
  /** The host of the room ended the session: nothing reconnects. */
  endedByHost: boolean;
}

/** What the backend says about the role of this person at a connection. */
export interface RoomRoleNow {
  canWrite: boolean;
  /** They could change the room until now, and no longer can. */
  lowered: boolean;
}

/**
 * Asks which role this person has in a room as a connection to it opens; null
 * where there is nothing to ask. `stillOpen` says whether that connection is
 * the open one: an answer that comes later counts for nothing (null).
 */
export type AskRole = (workflowId: string, stillOpen: () => boolean) => Promise<RoomRoleNow | null> | null;

interface RoomAccess {
  wsUrl: string;
  room: string;
  params: Record<string, string>;
  /** When the token stops opening connections (ms), where the transport says. */
  expiresAt: number | null;
}

function wsServerUrl(host: CollabHost | null): string {
  if (host) {
    const url = new URL(host.base);
    const wsProto = url.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${wsProto}//${url.host}/ws/collab`;
  }
  return appWebSocketUrl('/ws/collab');
}

function newSessionId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `session-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/** The share-link guest session that gives access to this workflow's room, if there is one. */
function guestSessionFor(workflowId: string): CloudInviteSession | null {
  const session = getDefaultStore().get(cloudInviteSessionAtom);
  return session && !session.member && session.workflowId === workflowId && session.room ? session : null;
}

/** The website refused: this identity may not have the token. Anything else is the network or the server. */
function isRefusal(err: unknown): boolean {
  return err instanceof WebsiteApiError && (err.status === 401 || err.status === 403 || err.status === 404);
}

/**
 * `room`: the room the new token opens. It can differ from the one the open
 * connection is in - the website was rolled back to a build from before room
 * protocols while pages were open, or forward again - and a token opens only
 * the room it names.
 */
type Renewal = { token: string; expiresAt: number | null; room: string };

/**
 * A fresh room token for the cloud transport. A guest renews with the session
 * its invitation gave and keeps the credential the answer carries for the
 * renewal after this one; a team member asks the website for a new token.
 */
async function renewRoomToken(workflowId: string): Promise<Renewal> {
  const guest = guestSessionFor(workflowId);
  if (guest) {
    if (!guest.renewalToken) throw new WebsiteApiError('This invitation cannot be renewed', 401);
    const renewed = await renewGuestRoom(guest);
    const expiresAt = roomExpiryMs(renewed.expiresAt);
    const store = getDefaultStore();
    // Only while that session is still the one in use: the person may have left meanwhile.
    if (store.get(cloudInviteSessionAtom) === guest) {
      store.set(cloudInviteSessionAtom, {
        ...guest,
        room: renewed.room,
        roomToken: renewed.token,
        roomHost: renewed.host,
        roomExpiresAt: expiresAt,
        renewalToken: renewed.renewalToken ?? guest.renewalToken,
      });
    }
    return { token: renewed.token, expiresAt, room: renewed.room };
  }
  const minted = await getCollabClientToken(workflowId);
  return { token: minted.token, expiresAt: roomExpiryMs(minted.expiresAt), room: minted.room };
}

async function cloudRoomAccess(workflowId: string, sessionId: string): Promise<RoomAccess> {
  const guest = guestSessionFor(workflowId);
  if (guest?.roomToken && guest.room && guest.roomExpiresAt && guest.roomExpiresAt > Date.now() + 30_000) {
    return {
      wsUrl: `wss://${guest.roomHost || CLOUD_COLLAB_HOST}/editor`,
      room: guest.room,
      params: { token: guest.roomToken, session_id: sessionId },
      expiresAt: guest.roomExpiresAt,
    };
  }
  if (guest) {
    const renewed = await renewRoomToken(workflowId);
    const current = guestSessionFor(workflowId) ?? guest;
    return {
      wsUrl: `wss://${current.roomHost || CLOUD_COLLAB_HOST}/editor`,
      room: current.room!,
      params: { token: renewed.token, session_id: sessionId },
      expiresAt: renewed.expiresAt,
    };
  }
  const minted = await getCollabClientToken(workflowId);
  return {
    wsUrl: `wss://${minted.host || CLOUD_COLLAB_HOST}/editor`,
    room: minted.room,
    params: { token: minted.token, session_id: sessionId },
    expiresAt: roomExpiryMs(minted.expiresAt),
  };
}

/**
 * Opens the room of `workflowId` (null: no room) for `user`.
 *
 * Yjs, its socket provider and the awareness protocol are imported when the
 * first room opens. One connection is open at a time, for the workflow on
 * screen; it and its awareness live until the workflow or the person changes,
 * and reconnects reuse them. The document belongs to `docs`: a workflow whose
 * room was open before gets the connection attached to the document it had,
 * so what that document holds and the room does not is sent, and the other
 * way round. A room that refuses the person has its document dropped, and
 * every document is dropped when `person` changes: whoever is signed in, as an
 * account or as a share link's guest.
 *
 * `askRole`: a host can change a guest's role at any time, and the guest's
 * socket is closed for it only when it is open. So the role is asked at every
 * connection, and the room counts as synced once it is known: what the first
 * sync does with the tab depends on it.
 */
export function useCollab(
  workflowId: string | null, user: CollabUser, docs: RoomDocs, person: string = user.id, askRole?: AskRole,
): CollabRoomState {
  const { t } = useTranslation();
  const tRef = useRef(t);
  const [room, setRoom] = useState<CollabRoomState['room']>(null);
  const [connected, setConnected] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [synced, setSynced] = useState(false);
  const [offline, setOffline] = useState(() => !navigator.onLine);
  const [error, setError] = useState<string | null>(null);
  const [reconnectAttempt, setReconnectAttempt] = useState(0);
  const [endedByHost, setEndedByHost] = useState(false);
  // Counted up to open the same room once more, with a document of its own.
  const [opening, openAgain] = useReducer((count: number) => count + 1, 0);
  const localSessionIdRef = useRef<string>(newSessionId());

  const awarenessUser = useMemo<CollabUser>(() => ({
    id: user.id,
    name: user.name,
    color: user.color,
    role: user.role,
    sessionId: localSessionIdRef.current,
    workflowId: workflowId || undefined,
  }), [user.id, user.name, user.color, user.role, workflowId]);
  const awarenessUserRef = useRef(awarenessUser);
  awarenessUserRef.current = awarenessUser;
  const askRoleRef = useRef(askRole);
  askRoleRef.current = askRole;

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  useEffect(() => {
    setLocalUser(awarenessUser);
  }, [awarenessUser]);

  useEffect(() => {
    const handleOnline = () => setOffline(false);
    const handleOffline = () => setOffline(true);
    setOffline(!navigator.onLine);
    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  const hasIdentity = COLLAB_TRANSPORT === 'cloud' || Boolean(workflowId && collabToken());

  useEffect(() => {
    docs.setOwner(person);
    setRoom(null);
    setConnected(false);
    setSynced(false);
    setError(null);
    setReconnectAttempt(0);
    setEndedByHost(false);
    // Locally the socket is opened with the stored sign-in token, or the one
    // the host of a room behind a tunnel issued; without one there is nothing
    // to connect with. The cloud transport fetches its own.
    if (!workflowId || !hasIdentity) {
      setConnecting(false);
      return;
    }
    setConnecting(true);

    const sessionId = localSessionIdRef.current;
    let cancelled = false;
    let provider: WebsocketProvider | null = null;
    let detachAwareness: (() => void) | null = null;
    let destroyAwareness: (() => void) | null = null;
    let confirming: ReturnType<typeof confirmDelivery> | null = null;
    // The open connection: whether its role is waited for, and what it has brought.
    let connection = 0;
    let roleTimer: ReturnType<typeof setTimeout> | undefined;
    let arrived = false;
    let saidSynced = false;
    let renewTimer: ReturnType<typeof setTimeout> | undefined;
    let renewing = false;
    let renewedAt = 0;
    let expiresAt: number | null = null;
    // The room the open connection is in, and what it counts as delivered.
    let roomName: string | null = null;
    let delivery: RoomDelivery | null = null;
    let refusedRenewals = 0;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let retryWhenOnline: (() => void) | null = null;

    const endSession = (message: string) => {
      if (!provider) return;
      provider.shouldConnect = false;
      provider.disconnect();
      setConnected(false);
      setConnecting(false);
      setError(message);
      // The room is no longer this person's: nothing kept for it may go out
      // later, and no answer about it counts.
      docs.get(workflowId)?.sync?.closeQuestion();
      docs.drop(workflowId);
      setRoom(null);
    };

    // Opens this workflow's room once more, with a document of its own: the
    // tab meets it with a first sync, and nothing the tab holds is lost.
    const meetAgain = () => {
      if (!provider) return;
      provider.disconnect();
      docs.get(workflowId)?.sync?.closeQuestion();
      docs.drop(workflowId);
      setRoom(null);
      setConnecting(true);
      openAgain();
    };

    // The room as it was opened may go on showing what the person wrote as an
    // editor and the backend refuses for good. It is met anew with the role
    // they have: the tab takes the room, and what was theirs stays as a copy.
    const meetAsViewer = meetAgain;

    const saySynced = () => {
      if (!arrived || roleTimer !== undefined) return;
      saidSynced = true;
      setSynced(true);
    };
    const stopWaitingForRole = () => {
      clearTimeout(roleTimer);
      roleTimer = undefined;
    };
    /** A connection opened or closed: what is known of the one before no longer holds. */
    const nextConnection = () => {
      connection += 1;
      stopWaitingForRole();
      arrived = false;
      saidSynced = false;
    };
    const askRoleNow = (delivery: RoomDelivery) => {
      const asked = connection;
      const stillOpen = () => !cancelled && connection === asked;
      const answer = askRoleRef.current?.(workflowId, stillOpen);
      if (!answer) return;
      // Until it is known, nothing says that the room takes what is written here.
      delivery.accepted = false;
      const goOn = () => {
        stopWaitingForRole();
        saySynced();
      };
      roleTimer = setTimeout(goOn, ROLE_WAIT_MS);
      answer.then(role => {
        if (!stillOpen()) return;
        if (role) {
          delivery.accepted = role.canWrite;
          if (role.lowered && (saidSynced || !delivery.settled)) {
            meetAsViewer();
            return;
          }
          if (role.canWrite) confirming?.ask();
        }
        goOn();
      }, (err: unknown) => {
        logError('collab.room.role', err);
        if (stillOpen()) goOn();
      });
    };

    const scheduleRenewal = (delay?: number) => {
      if (renewTimer !== undefined) clearTimeout(renewTimer);
      renewTimer = undefined;
      if (cancelled || expiresAt === null) return;
      renewTimer = setTimeout(() => { void renew(); }, delay ?? Math.max(1000, expiresAt - TOKEN_RENEW_BEFORE_MS - Date.now()));
    };

    // Every connection attempt reads provider.params, so a renewed token is
    // used by the next one; an open connection is not touched.
    const renew = async (): Promise<void> => {
      if (cancelled || renewing || !provider) return;
      renewing = true;
      try {
        const renewed = await renewRoomToken(workflowId);
        if (cancelled || !provider) return;
        // The website now names another room for this workflow: a token for it
        // would not open the room this provider is in, and renewals would go
        // on asking for tokens that never fit. The other room is met afresh.
        if (roomName !== null && renewed.room && renewed.room !== roomName) {
          meetAgain();
          return;
        }
        provider.params = { ...provider.params, token: renewed.token };
        expiresAt = renewed.expiresAt;
        renewedAt = Date.now();
        refusedRenewals = 0;
        scheduleRenewal();
      } catch (err) {
        if (cancelled || !provider) return;
        logError('collab.token.renew', err);
        if (!isRefusal(err)) {
          scheduleRenewal(RENEW_RETRY_MS);
          return;
        }
        refusedRenewals += 1;
        // A refusal ends the session only once the room cannot be reached with
        // the token in hand either; until then that token is still good.
        if (refusedRenewals >= MAX_REFUSED_RENEWALS && !provider.wsconnected) {
          endSession(tRef.current(guestSessionFor(workflowId) ? 'collab.connectionSessionEnded' : 'collab.connectionUnauthorized'));
        }
      } finally {
        renewing = false;
      }
    };

    // The website did not answer for the room's access (the network is down,
    // or the website): asked again once the browser is back online, or after
    // a while when it says it is online.
    const startAgainLater = () => {
      const again = () => {
        if (retryWhenOnline) window.removeEventListener('online', retryWhenOnline);
        retryWhenOnline = null;
        retryTimer = undefined;
        if (!cancelled) void start();
      };
      if (navigator.onLine) {
        retryTimer = setTimeout(again, RENEW_RETRY_MS);
        return;
      }
      retryWhenOnline = again;
      window.addEventListener('online', again);
    };

    const start = async (): Promise<void> => {
      let access: RoomAccess;
      if (COLLAB_TRANSPORT === 'cloud') {
        try {
          access = await cloudRoomAccess(workflowId, sessionId);
        } catch (err) {
          logError('collab.token', err);
          if (cancelled) return;
          if (!isRefusal(err)) {
            setError(tRef.current('collab.connectionError'));
            startAgainLater();
            return;
          }
          docs.drop(workflowId);
          setConnecting(false);
          setError(tRef.current(guestSessionFor(workflowId) ? 'collab.connectionSessionEnded' : 'collab.connectionUnauthorized'));
          return;
        }
      } else {
        const host = getCollabHost();
        const token = collabToken(host);
        if (!token) { setConnecting(false); return; }
        access = {
          wsUrl: wsServerUrl(host),
          room: workflowId,
          params: { client: 'y-websocket', token, session_id: sessionId },
          expiresAt: null,
        };
      }
      // The room's code is fetched now, and that can fail: a page opened before
      // an update asks for files the update removed, or the connection dropped.
      // Nothing retries it, so the room is shown as not open, with the reason.
      let modules: [typeof import('yjs'), typeof import('y-websocket'), typeof import('y-protocols/awareness')];
      try {
        modules = await Promise.all([import('yjs'), import('y-websocket'), import('y-protocols/awareness')]);
      } catch (err) {
        logError('collab.load', err);
        if (cancelled) return;
        setConnecting(false);
        setError(tRef.current(isChunkLoadError(err) ? 'errorBoundary.loadFailedHint' : 'collab.connectionError'));
        return;
      }
      if (cancelled) return;
      const [yjs, { WebsocketProvider: Provider }, { Awareness }] = modules;

      const { doc: ydoc, delivery: counted } = docs.entry(workflowId, () => createWorkflowDoc(yjs.Doc));
      delivery = counted;
      roomName = access.room;
      const awareness = new Awareness(ydoc);
      detachAwareness = attachAwareness(awareness, awarenessUserRef.current);
      destroyAwareness = () => awareness.destroy();

      const p = new Provider(access.wsUrl, access.room, ydoc, {
        awareness,
        disableBc: true,
        maxBackoffTime: 30000,
        // The room's state is asked for now and then. On the app's own backend
        // the editor does that itself (confirmDelivery): that backend answers
        // only the one who asked, so an answer shows which edits of this person
        // the room holds. A cloud room may send every answer to every socket in
        // it: the room worker did until it answered only the one who asked, and
        // it is deployed apart from this editor. So an answer shows nothing
        // there, and nothing in the cloud asks what the room is known to hold: a
        // team member's tab is judged by its saved row, a guest's by what the
        // invitation handed over.
        ...(COLLAB_TRANSPORT === 'cloud' ? { resyncInterval: 10000 } : {}),
        params: access.params,
      });
      provider = p;
      if (COLLAB_TRANSPORT === 'local') confirming = confirmDelivery(p, counted, yjs.encodeStateVector);
      expiresAt = access.expiresAt;
      renewedAt = Date.now();
      setRoom({ doc: ydoc, workflowId });
      scheduleRenewal();

      p.on('status', ({ status }: { status: 'connected' | 'disconnected' | 'connecting' }) => {
        if (provider !== p) return;
        setConnected(status === 'connected');
        setConnecting(status === 'connecting');
        setReconnectAttempt(p.wsUnsuccessfulReconnects);
        if (status === 'connected') {
          refusedRenewals = 0;
          setError(null);
          setReconnectAttempt(0);
          // Who is here goes out before the state request the provider sends
          // next. Of two people who open an empty room at the same moment, at
          // least one then sees the other before the room's answer, so they
          // cannot both take themselves for alone and fill it. Setting the state
          // again also gives it a newer clock: the room ignores a person it has
          // seen leave until theirs has moved on, up to 15 seconds later.
          awareness.setLocalState(awareness.getLocalState());
          nextConnection();
          askRoleNow(counted);
        }
      });
      onRoomArrived(p, yjs, () => {
        if (provider !== p) return;
        // The room's content is here, which carried out everything that was
        // written while no connection had it.
        counted.arrived();
        arrived = true;
        saySynced();
      }, () => counted.heard());
      p.on('connection-close', (event: CloseEvent | null) => {
        if (provider !== p) return;
        counted.closed();
        nextConnection();
        setConnected(false);
        setSynced(false);
        setConnecting(p.shouldConnect);
        setReconnectAttempt(p.wsUnsuccessfulReconnects);
        if (COLLAB_TRANSPORT === 'local' && event?.code === SESSION_ENDED_CLOSE_CODE) {
          p.shouldConnect = false;
          setConnecting(false);
          setEndedByHost(true);
          return;
        }
        if (COLLAB_TRANSPORT === 'local' && event && AUTH_CLOSE_CODES.has(event.code)) {
          endSession(event.reason || tRef.current(event.code === 4403 ? 'collab.connectionForbidden' : 'collab.connectionUnauthorized'));
        }
      });
      p.on('connection-error', () => {
        if (provider !== p) return;
        setError(tRef.current('collab.connectionError'));
        setReconnectAttempt(p.wsUnsuccessfulReconnects);
        // The cloud room refuses an expired token before the socket opens, which
        // the browser reports only as a failed connection: get a new token
        // unless the one in hand was minted a moment ago.
        if (COLLAB_TRANSPORT !== 'cloud') return;
        const nearExpiry = expiresAt !== null && expiresAt - Date.now() < TOKEN_RENEW_BEFORE_MS;
        if (nearExpiry || Date.now() - renewedAt > TOKEN_FRESH_MS) void renew();
      });
    };

    void start();

    return () => {
      cancelled = true;
      if (renewTimer !== undefined) clearTimeout(renewTimer);
      if (retryTimer !== undefined) clearTimeout(retryTimer);
      if (retryWhenOnline) window.removeEventListener('online', retryWhenOnline);
      stopWaitingForRole();
      confirming?.stop();
      // Before the provider goes: its close event is not listened to by then
      // (provider is null), so a tab that leaves the screen or a session that
      // is stopped would go on counting what it wrote as delivered.
      delivery?.closed();
      const closing = provider;
      provider = null;
      if (closing) {
        closing.shouldConnect = false;
        closing.disconnect();
        closing.destroy();
      }
      detachAwareness?.();
      destroyAwareness?.();
    };
  }, [workflowId, person, hasIdentity, docs, opening]);

  return {
    room: room && room.workflowId === workflowId ? room : null,
    localSessionId: localSessionIdRef.current,
    connected,
    connecting,
    synced,
    offline,
    error,
    reconnectAttempt,
    endedByHost,
  };
}
