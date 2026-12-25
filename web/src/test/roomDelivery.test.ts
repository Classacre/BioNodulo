// Which of a person's writes a room is known to hold: only what was written
// before a state request that the room has answered.

import { describe, expect, it } from 'vitest';
import * as Y from 'yjs';
import { WebsocketProvider } from 'y-websocket';
import { isStateAnswer, RoomDelivery, stateRequest } from '../collab/roomDelivery';

function room() {
  const doc = new Y.Doc();
  let count = 0;
  /** An edit made here. */
  const write = () => { doc.getMap('nodes').set(`n${count += 1}`, { x: count }); };
  return { doc, write, delivery: new RoomDelivery(doc) };
}

describe('what a room is known to hold', () => {
  it('is everything while nothing was written', () => {
    const { delivery } = room();
    expect(delivery.settled).toBe(true);
    // Also for somebody the room takes nothing from.
    delivery.accepted = false;
    expect(delivery.settled).toBe(true);
  });

  it('does not include an edit just made', () => {
    const { delivery, write } = room();
    write();
    expect(delivery.settled).toBe(false);
  });

  it('includes an edit once a state request sent after it is answered', () => {
    const { delivery, write } = room();
    write();
    delivery.requested();
    expect(delivery.settled).toBe(false);
    delivery.answered();
    expect(delivery.settled).toBe(true);
  });

  it('does not include what the room refuses, however often it answers, and still includes what it had confirmed before', () => {
    const { delivery, write } = room();
    write();
    delivery.requested();
    delivery.answered();
    delivery.accepted = false;
    expect(delivery.settled).toBe(true);
    write();
    delivery.requested();
    delivery.answered();
    delivery.answered();
    expect(delivery.settled).toBe(false);

    // Those answers have used up their requests: once the room takes writes, only a new request counts.
    delivery.accepted = true;
    delivery.answered();
    expect(delivery.settled).toBe(false);
    delivery.requested();
    delivery.answered();
    expect(delivery.settled).toBe(true);
  });

  it('does not include an edit made between a request and its answer until the next answer', () => {
    const { delivery, write } = room();
    write();
    delivery.requested();
    write();
    delivery.answered();
    expect(delivery.settled).toBe(false);
    delivery.requested();
    delivery.answered();
    expect(delivery.settled).toBe(true);
  });

  it('gets nothing from the first answer of a connection: that answers the provider\'s own request, sent before what was written offline', () => {
    const { delivery, write } = room();
    write();
    delivery.opened();
    delivery.requested();
    delivery.answered();
    expect(delivery.settled).toBe(false);
    delivery.answered();
    expect(delivery.settled).toBe(true);
  });

  it('gets nothing from a request the connection before took with it', () => {
    const { delivery, write } = room();
    write();
    delivery.requested();
    // That connection closed without an answer, and the next one opened.
    delivery.opened();
    delivery.answered();
    expect(delivery.settled).toBe(false);
  });

  it('does not count what the room sent', () => {
    const { doc, delivery } = room();
    const other = new Y.Doc();
    other.getMap('nodes').set('theirs', { x: 1 });
    Y.applyUpdate(doc, Y.encodeStateAsUpdate(other), 'provider');
    expect(doc.getMap('nodes').has('theirs')).toBe(true);
    expect(delivery.settled).toBe(true);
    delivery.accepted = false;
    expect(delivery.settled).toBe(true);
  });

  it('is not changed by an answer nobody asked for', () => {
    const { delivery, write } = room();
    write();
    delivery.answered();
    expect(delivery.settled).toBe(false);
    delivery.requested();
    delivery.answered();
    expect(delivery.settled).toBe(true);
    delivery.answered();
    expect(delivery.settled).toBe(true);
  });

  it('counts less, never more, when the room dropped a request', () => {
    const { delivery, write } = room();
    write();
    delivery.requested();
    // Dropped by the room: only the request after the next edit is answered.
    write();
    delivery.requested();
    delivery.answered();
    expect(delivery.settled).toBe(false);
    delivery.requested();
    delivery.answered();
    expect(delivery.settled).toBe(true);
  });
});

// What a cloud room can say: it answers every socket in it, so an answer shows
// nothing about one person's writes. Only two things are known there: the
// room's content arrived after the last thing written here, and the room has
// said something since.
describe('what the room cannot be taken to hold', () => {
  it('is nothing while nothing was written', () => {
    const { delivery } = room();
    expect(delivery.unsent).toBe(false);
    expect(delivery.carried).toBe(true);
  });

  it('is what was written while no connection had the room\'s content', () => {
    const { delivery, write } = room();
    write();
    expect(delivery.unsent).toBe(true);
    expect(delivery.carried).toBe(false);
  });

  it('is nothing once the room\'s content arrived and the room has spoken since', () => {
    const { delivery, write } = room();
    write();
    delivery.arrived();
    // The reconnect carried it out, but nothing has been heard about it yet.
    expect(delivery.unsent).toBe(false);
    expect(delivery.carried).toBe(false);
    delivery.heard();
    expect(delivery.carried).toBe(true);
  });

  it('is what was written and not heard of again when the connection closed', () => {
    const { delivery, write } = room();
    delivery.arrived();
    delivery.heard();
    write();
    delivery.closed();
    expect(delivery.unsent).toBe(true);
    expect(delivery.carried).toBe(false);
  });

  it('is nothing when the room spoke after the last write and the connection then closed', () => {
    const { delivery, write } = room();
    delivery.arrived();
    write();
    delivery.heard();
    delivery.closed();
    expect(delivery.unsent).toBe(false);
    expect(delivery.carried).toBe(true);
  });

  // A line that dies right after a reconnect must not count what was only just sent.
  it('is what was waiting when a connection closes straight after the room arrived', () => {
    const { delivery, write } = room();
    write();
    delivery.arrived();
    delivery.closed();
    expect(delivery.unsent).toBe(true);
    expect(delivery.carried).toBe(false);
  });

  it('does not count what the room sent', () => {
    const { doc, delivery } = room();
    const other = new Y.Doc();
    other.getMap('nodes').set('theirs', { x: 1 });
    Y.applyUpdate(doc, Y.encodeStateAsUpdate(other), 'provider');
    expect(delivery.unsent).toBe(false);
  });

  it('is told whenever it changes, and not when it stays the same', () => {
    const { delivery, write } = room();
    const told: boolean[] = [];
    delivery.onChange = () => told.push(delivery.unsent);
    write();
    write();
    expect(told).toEqual([true]);
    delivery.arrived();
    delivery.heard();
    expect(told).toEqual([true, false]);
    delivery.closed();
    expect(told).toEqual([true, false]);
    write();
    delivery.closed();
    expect(told).toEqual([true, false, true]);
  });
});

describe('the messages', () => {
  /** What y-websocket itself sends for this document when its socket opens: a state request first. */
  function providersOwnRequest(doc: Y.Doc): Uint8Array {
    const sent: Uint8Array[] = [];
    class Socket {
      static OPEN = 1;
      static last: Socket;
      readyState = 1;
      OPEN = 1;
      onopen: (() => void) | null = null;
      constructor() { Socket.last = this; }
      send(message: Uint8Array) { sent.push(message); }
      close() { this.readyState = 3; }
    }
    const provider = new WebsocketProvider('ws://room.example', 'room', doc, {
      WebSocketPolyfill: Socket as unknown as typeof WebSocket, disableBc: true,
    });
    Socket.last.onopen?.();
    provider.destroy();
    return sent[0];
  }

  it.each([['nobody', 0], ['one person', 1], ['many people', 300]])(
    'a state request is the one y-websocket sends (a document written by %s)',
    (_case, people) => {
      const doc = new Y.Doc();
      for (let person = 0; person < people; person += 1) {
        const other = new Y.Doc();
        other.getMap('nodes').set(`n${person}`, { x: person });
        Y.applyUpdate(doc, Y.encodeStateAsUpdate(other));
      }
      const vector = Y.encodeStateVector(doc);
      // The length in front of the vector takes one byte up to 127, two after that.
      if (people === 300) expect(vector.byteLength).toBeGreaterThan(127);
      expect(Array.from(stateRequest(vector))).toEqual(Array.from(providersOwnRequest(doc)));
    },
  );

  it('an answer is the second step of a sync, and nothing else the room sends is', () => {
    const message = (...bytes: number[]) => Uint8Array.from(bytes).buffer;
    expect(isStateAnswer(message(0, 1, 2, 0, 0))).toBe(true);
    // The room's own state request, an edit of someone, a pointer that moved.
    expect(isStateAnswer(message(0, 0, 1, 0))).toBe(false);
    expect(isStateAnswer(message(0, 2, 2, 0, 0))).toBe(false);
    expect(isStateAnswer(message(1, 1, 0))).toBe(false);
    expect(isStateAnswer(message(0))).toBe(false);
    expect(isStateAnswer(message())).toBe(false);
    expect(isStateAnswer('01')).toBe(false);
  });
});
