// Whether a room holds what was written into its document here.
//
// A socket that reads connected proves nothing about that: on a line that died
// silently y-websocket goes on "sending" for up to 30 seconds. What proves it
// is an answer. One connection is ordered and its server handles one message
// after the other, so the answer to a state request that was sent after an
// edit shows that the room had handled the edit.

import type * as Y from 'yjs';
import type { WebsocketProvider } from 'y-websocket';

/** How often an open connection asks the room for its state. */
export const STATE_REQUEST_INTERVAL_MS = 10_000;
/**
 * How soon after an edit it is asked. The edits of this time share one
 * request, so a person who edits without a pause sends four a second: well
 * under what the app's backend answers (`sync` in
 * bionodulo/collab/rate_limiter.py).
 */
export const CONFIRM_EDIT_AFTER_MS = 250;

/**
 * Counts what was written into one room document here, and how much of it the
 * room is known to hold. It lives as long as the document: through reconnects,
 * and while another tab is on screen.
 *
 * Two answers, because the two rooms can say different things. `settled` is the
 * exact one, for the app's own backend, which answers only the one who asked.
 * `carried` is what can be told of a cloud room, which answers every socket in
 * it: the room's content arrived after the last thing written here, and the
 * room has spoken since.
 */
export class RoomDelivery {
  /** Local transactions so far, and how many of them, from the first, the room is known to hold. */
  private written = 0;
  private held = 0;
  /** How many of them each state request that has no answer yet was sent after, oldest request first. */
  private asked: number[] = [];
  /**
   * Whether the room takes what is written here. It refuses what a viewer
   * writes and answers their state requests all the same, so while this is
   * false an answer confirms nothing. What was confirmed before stays so.
   */
  accepted = true;
  /**
   * Something was written here while no connection had the room's content, or
   * was written on a connection that then closed without another word from the
   * room: the room cannot be taken to hold it. It stays true until a
   * connection brings the room's content again, which carries everything
   * written here out with it.
   */
  unsent = false;
  /** A connection has the room's content now. */
  private up = false;
  /** Local transactions since the room was last heard from on this connection. */
  private sinceHeard = 0;
  /** Told whenever `unsent` changes. */
  onChange: (() => void) | null = null;

  constructor(doc: Y.Doc) {
    // What the room sent is applied by a transaction that is not local.
    doc.on('update', (_update, _origin, _doc, transaction) => {
      if (!transaction.local) return;
      this.written += 1;
      if (this.up) this.sinceHeard += 1;
      else this.note(() => { this.unsent = true; });
    });
  }

  /** The room is known to hold everything written here. */
  get settled(): boolean {
    return this.held === this.written;
  }

  /**
   * Nothing written here is known to be only here: the room's content arrived
   * after the last of it, and the room has said something since. Not a proof
   * that the room holds it - no cloud room confirms anything - but the only
   * thing that can be told there.
   */
  get carried(): boolean {
    return !this.unsent && this.sinceHeard === 0;
  }

  /**
   * The room's content arrived over a connection: the provider answered the
   * room's own state request with everything written here before sending it,
   * so what was waiting has gone out. The 1 is for what was waiting: a line
   * that dies right after a reconnect must not count it as carried, and the
   * room's next word clears it.
   */
  arrived(): void {
    this.up = true;
    this.sinceHeard = this.unsent ? 1 : 0;
    this.note(() => { this.unsent = false; });
  }

  /** A message came from the room over the open connection. */
  heard(): void {
    this.sinceHeard = 0;
  }

  /**
   * The connection closed, or the document is being put away. What was written
   * since the room was last heard from went out over a socket nothing answered
   * for: on a line that died silently it never arrived.
   */
  closed(): void {
    this.note(() => {
      if (this.sinceHeard > 0) this.unsent = true;
    });
    this.up = false;
  }

  /** Runs a change and says so when it moved `unsent`. */
  private note(change: () => void): void {
    const before = this.unsent;
    change();
    if (this.unsent !== before) this.onChange?.();
  }

  /**
   * A connection opened. What was asked over the one before gets no answer any
   * more. The provider sends a state request of its own at once, before what
   * was written while the connection was down goes out (that is its reply to
   * the room's own request), so the answer to it confirms nothing new.
   */
  opened(): void {
    this.asked = [this.held];
  }

  /** This editor sent a state request over the open connection. */
  requested(): void {
    this.asked.push(this.written);
  }

  /**
   * The room answered: that is the oldest request without an answer. A request
   * the room dropped (it answers only so many a second) makes the answers lag
   * behind by one, so less counts as held than is, never more.
   */
  answered(): void {
    const held = this.asked.shift();
    if (this.accepted && held !== undefined) this.held = held;
  }
}

/** The message that asks a room for its state: sync, step 1, then the document's state vector with its length in front. */
export function stateRequest(stateVector: Uint8Array): Uint8Array<ArrayBuffer> {
  const length: number[] = [];
  let rest = stateVector.byteLength;
  for (; rest > 127; rest = Math.floor(rest / 128)) length.push((rest % 128) | 128);
  length.push(rest);
  return Uint8Array.from([0, 0, ...length, ...stateVector]);
}

/** Whether a message from the room answers a state request: sync, step 2. */
export function isStateAnswer(data: unknown): boolean {
  if (!(data instanceof ArrayBuffer)) return false;
  const [type, step] = new Uint8Array(data, 0, Math.min(2, data.byteLength));
  return type === 0 && step === 1;
}

/**
 * Asks the room of a connection for its state (soon after an edit, when the
 * room has synced, and every now and then) and notes in `delivery` what its
 * answers confirm, until `stop` is called. `ask` asks at once. For a room that
 * answers only the one who asked, and a provider that sends no periodic
 * requests of its own. `encodeStateVector` is the one of yjs, which the caller
 * loads when the first room opens.
 */
export function confirmDelivery(
  provider: WebsocketProvider, delivery: RoomDelivery, encodeStateVector: (doc: Y.Doc) => Uint8Array,
): { ask: () => void; stop: () => void } {
  const { doc } = provider;
  let afterEdit: ReturnType<typeof setTimeout> | undefined;

  // Not before the room has synced on this connection: what was written while
  // the connection was down goes out as the provider's reply to the room's own
  // request, and a request sent ahead of that reply would count it as held.
  const ask = () => {
    const socket = provider.ws;
    if (!provider.wsconnected || !provider.synced || socket?.readyState !== WebSocket.OPEN) return;
    socket.send(stateRequest(encodeStateVector(doc)));
    delivery.requested();
  };
  const askSoon = (_update: Uint8Array, _origin: unknown, _doc: Y.Doc, transaction: Y.Transaction) => {
    if (!transaction.local || afterEdit !== undefined) return;
    afterEdit = setTimeout(() => {
      afterEdit = undefined;
      ask();
    }, CONFIRM_EDIT_AFTER_MS);
  };
  const listen = () => {
    const socket = provider.ws;
    socket?.addEventListener('message', event => {
      if (provider.ws === socket && isStateAnswer(event.data)) delivery.answered();
    });
  };

  // The provider made its first socket, and said so, before anyone could listen.
  listen();
  provider.on('status', ({ status }) => {
    if (status === 'connecting') listen();
    else if (status === 'connected') delivery.opened();
  });
  provider.on('sync', synced => {
    if (synced) ask();
  });
  doc.on('update', askSoon);
  const periodic = setInterval(ask, STATE_REQUEST_INTERVAL_MS);

  return {
    ask,
    stop: () => {
      clearInterval(periodic);
      clearTimeout(afterEdit);
      doc.off('update', askSoon);
    },
  };
}
