// The backend event socket (/ws): run, node, log and install events.
//
// It lives outside React. A frame goes from here to the stores that the
// handlers write, so it never renders a component that does not select the
// data it changed.

import { getDefaultStore } from 'jotai';
import { refreshToken } from '../collab/authStorage';
import { connectionStatusAtom, type ConnectionStatus } from '../state/runs';

export interface EventStatusChange {
  status: ConnectionStatus;
  /** True when the socket opened again after a drop; events may have been missed. */
  reconnected: boolean;
}

type EventHandler = (data: unknown) => void;
type StatusHandler = (change: EventStatusChange) => void;

const MIN_RETRY_MS = 1_000;
const MAX_RETRY_MS = 30_000;
const UNAUTHORIZED = 4401;
const FORBIDDEN = 4403;
const SOCKET_CONNECTING = 0;
const SOCKET_OPEN = 1;

const eventHandlers = new Set<EventHandler>();
const statusHandlers = new Set<StatusHandler>();
const store = getDefaultStore();

let buildUrl: (() => string | null) | null = null;
let socket: WebSocket | null = null;
// Every connect and close starts a new generation; callbacks of an older
// socket or timer see a different number and do nothing.
let generation = 0;
let status: ConnectionStatus = 'closed';
let retryDelay = MIN_RETRY_MS;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let authRetried = false;
let streamed = false;

function publishStatus(next: ConnectionStatus, reconnected = false): void {
  if (next === status && !reconnected) return;
  status = next;
  store.set(connectionStatusAtom, next);
  for (const handler of [...statusHandlers]) handler({ status: next, reconnected });
}

function scheduleRetry(current: number): void {
  publishStatus('reconnecting');
  const delay = retryDelay;
  retryDelay = Math.min(retryDelay * 2, MAX_RETRY_MS);
  retryTimer = setTimeout(() => {
    retryTimer = null;
    open(current);
  }, delay);
}

function open(current: number): void {
  if (current !== generation || !buildUrl) return;
  // The URL carries the auth token, so it is rebuilt for every attempt.
  const url = buildUrl();
  if (!url) {
    publishStatus('closed');
    return;
  }
  let ws: WebSocket;
  try {
    ws = new WebSocket(url);
  } catch {
    scheduleRetry(current);
    return;
  }
  socket = ws;
  publishStatus('reconnecting');
  let received = false;
  ws.onopen = () => {
    if (current !== generation) return;
    publishStatus('open', streamed);
  };
  ws.onmessage = event => {
    if (current !== generation) return;
    if (!received) {
      // The server accepts before it checks the token and then closes with
      // 4401, so only a delivered frame proves the stream is authorised.
      received = true;
      streamed = true;
      retryDelay = MIN_RETRY_MS;
      authRetried = false;
    }
    let data: unknown;
    try {
      data = JSON.parse(String(event.data));
    } catch {
      return;
    }
    for (const handler of [...eventHandlers]) handler(data);
  };
  ws.onclose = event => {
    if (current !== generation) return;
    socket = null;
    if (event.code === FORBIDDEN) {
      publishStatus('closed');
      return;
    }
    if (event.code === UNAUTHORIZED) {
      if (authRetried) {
        publishStatus('closed');
        return;
      }
      authRetried = true;
      publishStatus('reconnecting');
      void refreshToken().finally(() => open(current));
      return;
    }
    scheduleRetry(current);
  };
}

/** Open the socket and keep it open; `getUrl` is called for every attempt. */
export function connectEvents(getUrl: () => string | null): void {
  closeEvents();
  buildUrl = getUrl;
  retryDelay = MIN_RETRY_MS;
  authRetried = false;
  streamed = false;
  open(generation);
}

export function closeEvents(): void {
  generation += 1;
  buildUrl = null;
  if (retryTimer !== null) {
    clearTimeout(retryTimer);
    retryTimer = null;
  }
  const previous = socket;
  socket = null;
  if (previous) {
    previous.onmessage = null;
    previous.onclose = null;
    // Closing a socket that is still connecting makes the browser report a
    // failed connection; let it finish opening and close it then.
    if (previous.readyState === SOCKET_CONNECTING) previous.onopen = () => previous.close(1000);
    else if (previous.readyState === SOCKET_OPEN) previous.close(1000);
  }
  publishStatus('closed');
}

/** Receive every parsed frame. Returns the unsubscribe. */
export function onEvent(handler: EventHandler): () => void {
  eventHandlers.add(handler);
  return () => { eventHandlers.delete(handler); };
}

export function onStatus(handler: StatusHandler): () => void {
  statusHandlers.add(handler);
  return () => { statusHandlers.delete(handler); };
}
