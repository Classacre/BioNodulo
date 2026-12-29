// When a room's content counts as arrived: real documents and messages, and a
// socket that only hands them over.

import { describe, expect, it, vi } from 'vitest';
import type { WebsocketProvider } from 'y-websocket';
import * as Y from 'yjs';
import { onRoomArrived } from '../collab/roomArrival';
import { stateRequest } from '../collab/roomDelivery';

type Listener = (event: { data: ArrayBuffer }) => void;

/** A connection of `doc` as far as onRoomArrived looks at it; `reconnect` gives it a new socket, as the provider does. */
function connection(doc: Y.Doc) {
  let listeners: Listener[] = [];
  const status: Array<(event: { status: string }) => void> = [];
  const newSocket = () => ({ addEventListener: (_type: string, listener: Listener) => { listeners.push(listener); } });
  const provider = {
    doc, ws: newSocket(), on: (_event: string, handler: (event: { status: string }) => void) => { status.push(handler); },
  };
  const arrived = vi.fn();
  onRoomArrived(provider as unknown as WebsocketProvider, Y, arrived);

  /** A sync message: a state request (step 0), an answer (1) or an edit (2). They differ in that number and what follows it. */
  const message = (step: 0 | 1 | 2, content: Uint8Array): ArrayBuffer => {
    const bytes = stateRequest(content);
    bytes[1] = step;
    return bytes.buffer;
  };
  const deliver = (update: Uint8Array | null, data: ArrayBuffer, to = listeners) => {
    // The provider applies a message before anyone else hears of it.
    if (update) Y.applyUpdate(doc, update, provider);
    to.forEach(listener => listener({ data }));
  };
  return {
    arrived,
    /** The room says what it holds. */
    announces: (room: Y.Doc) => deliver(null, message(0, Y.encodeStateVector(room))),
    /** The room answers a participant whose document is `asking`. */
    answers: (room: Y.Doc, asking: Y.Doc, to?: Listener[]) => {
      const missing = Y.encodeStateAsUpdate(room, Y.encodeStateVector(asking));
      deliver(missing, message(1, missing), to);
    },
    /** An edit of somebody in the room. */
    update: (update: Uint8Array) => deliver(update, message(2, update)),
    sockets: () => listeners,
    reconnect: () => {
      listeners = [];
      provider.ws = newSocket();
      status.forEach(handler => handler({ status: 'connecting' }));
    },
  };
}

function roomWith(...ids: string[]): Y.Doc {
  const room = new Y.Doc();
  for (const id of ids) room.getMap('nodes').set(id, { id });
  return room;
}
const copyOf = (source: Y.Doc): Y.Doc => {
  const copy = new Y.Doc();
  Y.applyUpdate(copy, Y.encodeStateAsUpdate(source));
  return copy;
};

describe('the content of a room has arrived', () => {
  it('with the answer to one\'s own request, not with an answer to somebody who had it already', () => {
    const room = roomWith('a', 'b');
    const doc = new Y.Doc();
    const { arrived, announces, answers } = connection(doc);
    announces(room);
    // Somebody who has been there for a while asks every ten seconds; the room sends their answer to everyone.
    answers(room, copyOf(room));
    expect(doc.getMap('nodes').size).toBe(0);
    expect(arrived).not.toHaveBeenCalled();

    answers(room, doc);
    expect(doc.getMap('nodes').size).toBe(2);
    expect(arrived).toHaveBeenCalledTimes(1);
    // Later answers and edits are no arrival.
    answers(room, doc);
    expect(arrived).toHaveBeenCalledTimes(1);
  });

  it('with an answer to somebody else, when that brought everything', () => {
    const room = roomWith('a');
    const { arrived, announces, answers } = connection(new Y.Doc());
    announces(room);
    answers(room, new Y.Doc());
    expect(arrived).toHaveBeenCalledTimes(1);
  });

  it('with the first answer of an empty room', () => {
    const doc = new Y.Doc();
    const { arrived, announces, answers } = connection(doc);
    announces(new Y.Doc());
    expect(arrived).not.toHaveBeenCalled();
    answers(new Y.Doc(), doc);
    expect(arrived).toHaveBeenCalledTimes(1);
  });

  it('not with an edit that comes before the answer, also when the document then holds everything announced', () => {
    const room = roomWith('a');
    const doc = new Y.Doc();
    const { arrived, announces, answers, update } = connection(doc);
    announces(room);
    update(Y.encodeStateAsUpdate(room));
    expect(doc.getMap('nodes').size).toBe(1);
    expect(arrived).not.toHaveBeenCalled();
    answers(room, doc);
    expect(arrived).toHaveBeenCalledTimes(1);
  });

  it('not while only the state vector is covered: what was deleted while the connection was down shows in an answer alone', () => {
    const room = roomWith('a', 'b');
    const doc = copyOf(room);
    room.getMap('nodes').delete('b');
    const { arrived, announces, answers } = connection(doc);
    announces(room);
    expect(arrived).not.toHaveBeenCalled();
    expect([...doc.getMap('nodes').keys()]).toEqual(['a', 'b']);
    // Any answer brings the deletion, also one meant for somebody else.
    answers(room, copyOf(room));
    expect([...doc.getMap('nodes').keys()]).toEqual(['a']);
    expect(arrived).toHaveBeenCalledTimes(1);
  });

  it('not before the room has said what it holds', () => {
    const room = roomWith('a');
    const { arrived, answers } = connection(new Y.Doc());
    answers(room, copyOf(room));
    expect(arrived).not.toHaveBeenCalled();
  });

  it('reads a long announcement', () => {
    const room = new Y.Doc();
    // Enough writers that the length of the state vector takes two bytes.
    for (let client = 1; client <= 60; client += 1) {
      const writer = new Y.Doc();
      writer.clientID = client * 100_000;
      writer.getMap('nodes').set(`n${client}`, { id: `n${client}` });
      Y.applyUpdate(room, Y.encodeStateAsUpdate(writer));
    }
    expect(Y.encodeStateVector(room).byteLength).toBeGreaterThan(127);
    const doc = new Y.Doc();
    const { arrived, announces, answers } = connection(doc);
    announces(room);
    answers(room, copyOf(room));
    expect(arrived).not.toHaveBeenCalled();
    answers(room, doc);
    expect(arrived).toHaveBeenCalledTimes(1);
  });

  it('anew on the next connection, and nothing on the one before counts for it', () => {
    const room = roomWith('a');
    const doc = new Y.Doc();
    const { arrived, announces, answers, sockets, reconnect } = connection(doc);
    announces(room);
    answers(room, doc);
    expect(arrived).toHaveBeenCalledTimes(1);

    const before = sockets();
    reconnect();
    room.getMap('nodes').set('b', { id: 'b' });
    announces(room);
    answers(room, doc, before);
    // The late message of the old socket was applied; the new connection has not been answered.
    expect(arrived).toHaveBeenCalledTimes(1);
    answers(room, doc);
    expect(arrived).toHaveBeenCalledTimes(2);
  });
});
