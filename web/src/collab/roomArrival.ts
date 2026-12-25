// Whether the content of a room is in the document here.
//
// The room opens every connection by saying what it holds: a state request
// (sync, step 1) with its own state vector. What it holds comes in answers to
// state requests (step 2), and an answer holds what the one who asked was
// missing. A cloud room worker may send every answer to every socket, so the
// first one a newcomer sees may be for somebody who had everything already. So
// the document itself is looked at: the content has arrived once it covers what
// the room announced. That alone is not enough either, since a deletion does
// not show in a state vector. Every answer carries all of them, whoever it is
// for, so there must have been one on this connection.

import type { WebsocketProvider } from 'y-websocket';
import { isStateAnswer } from './roomDelivery';

/** The functions of yjs this needs, handed in by the caller, which loads yjs when the first room opens. */
type StateVectors = Pick<typeof import('yjs'), 'encodeStateVector' | 'decodeStateVector'>;

/** How much of each writer's work the room says it holds, from the message that says so; null for any other message. */
function announcedState(data: unknown, yjs: StateVectors): Map<number, number> | null {
  if (!(data instanceof ArrayBuffer)) return null;
  const message = new Uint8Array(data);
  if (message[0] !== 0 || message[1] !== 0) return null;
  // The state vector has its length in front, seven bits to a byte, of which all but the last are above 127.
  let last = 2;
  while (message[last] > 127) last += 1;
  return yjs.decodeStateVector(message.subarray(last + 1));
}

/**
 * Calls `arrived` once for every connection of `provider`, when what the room
 * held as it opened is in the document, and `heard` for every message of the
 * open connection: a room that has said something has not gone silent.
 */
export function onRoomArrived(
  provider: WebsocketProvider, yjs: StateVectors, arrived: () => void, heard?: () => void,
): void {
  const listen = () => {
    const socket = provider.ws;
    let announced: Map<number, number> | null = null;
    let answered = false;
    let done = false;
    // The provider's own handler ran before this one: the document has what the message brought.
    socket?.addEventListener('message', event => {
      if (provider.ws !== socket) return;
      heard?.();
      if (done) return;
      announced ??= announcedState(event.data, yjs);
      answered ||= isStateAnswer(event.data);
      if (!announced || !answered) return;
      const held = yjs.decodeStateVector(yjs.encodeStateVector(provider.doc));
      for (const [writer, clock] of announced) {
        if ((held.get(writer) ?? 0) < clock) return;
      }
      done = true;
      arrived();
    });
  };

  // The provider made its first socket, and said so, before anyone could listen.
  listen();
  provider.on('status', ({ status }) => {
    if (status === 'connecting') listen();
  });
}
