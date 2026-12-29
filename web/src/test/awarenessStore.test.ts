import { afterEach, describe, expect, it, vi } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate, removeAwarenessStates } from 'y-protocols/awareness';
import * as Y from 'yjs';
import {
  attachAwareness, getPeers, getRoster, setLocalCursor, setLocalSelection, setLocalUser, subscribePeers, subscribeRoster,
} from '../collab/awarenessStore';
import type { CollabUser } from '../collab/types';

const me: CollabUser = { id: 'me', name: 'Me', color: '#111', sessionId: 's-me', workflowId: 'wf' };

/** Another participant's presence, delivered into `local` as the server relays it. */
function peer(local: Awareness, user: CollabUser) {
  const remote = new Awareness(new Y.Doc());
  const send = () => applyAwarenessUpdate(local, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote');
  remote.setLocalState({ user, cursor: null, selection: { nodeIds: [] } });
  send();
  return {
    move(x: number, y: number) {
      remote.setLocalStateField('cursor', { x, y, visible: true, worldX: x, worldY: y });
      send();
    },
    select(nodeIds: string[]) {
      remote.setLocalStateField('selection', { nodeIds });
      send();
    },
    rename(name: string) {
      remote.setLocalStateField('user', { ...user, name });
      send();
    },
    leave() {
      removeAwarenessStates(local, [remote.clientID], 'remote');
    },
  };
}

let detach: (() => void) | null = null;
function room() {
  const awareness = new Awareness(new Y.Doc());
  detach = attachAwareness(awareness, me);
  const cursors = vi.fn();
  const people = vi.fn();
  const stop = [subscribePeers(cursors), subscribeRoster(people)];
  return { awareness, cursors, people, stop: () => stop.forEach(off => off()) };
}

afterEach(() => {
  detach?.();
  detach = null;
});

describe('presence in the open room', () => {
  it('announces the local participant when the room opens', () => {
    const { awareness } = room();
    expect(awareness.getLocalState()).toEqual({ user: me, cursor: null, selection: { nodeIds: [] } });
    expect(getPeers()).toEqual([]);
    expect(getRoster()).toEqual([]);
  });

  it('tells only the cursor subscribers when a participant moves the pointer or selects', () => {
    const { awareness, cursors, people } = room();
    const ada = peer(awareness, { id: 'ada', name: 'Ada', color: '#a0a', sessionId: 's-ada', workflowId: 'wf' });
    expect(people).toHaveBeenCalledTimes(1);
    const roster = getRoster();
    cursors.mockClear();

    ada.move(10, 20);
    ada.move(11, 21);
    ada.select(['n1']);
    expect(cursors).toHaveBeenCalledTimes(3);
    expect(people).toHaveBeenCalledTimes(1);
    // The people list is the same array, so nothing that shows it renders again.
    expect(getRoster()).toBe(roster);
    expect(getPeers()[0]).toMatchObject({ cursor: { worldX: 11, worldY: 21 }, selection: { nodeIds: ['n1'] } });
  });

  it('tells the people list when someone joins, changes identity or leaves', () => {
    const { awareness, people } = room();
    const ada = peer(awareness, { id: 'ada', name: 'Ada', color: '#a0a', sessionId: 's-ada', workflowId: 'wf', role: 'viewer' });
    expect(getRoster()).toEqual([{ sessionId: 's-ada', userId: 'ada', name: 'Ada', color: '#a0a', role: 'viewer', workflowId: 'wf' }]);

    ada.rename('Ada L.');
    expect(getRoster()[0].name).toBe('Ada L.');
    ada.leave();
    expect(getRoster()).toEqual([]);
    expect(people).toHaveBeenCalledTimes(3);
  });

  it('lists the same person in two windows twice and leaves out a pointer without an identity', () => {
    const { awareness } = room();
    peer(awareness, { id: 'ada', name: 'Ada', color: '#a0a', sessionId: 's-1' });
    peer(awareness, { id: 'ada', name: 'Ada', color: '#a0a', sessionId: 's-2' });
    const nameless = new Awareness(new Y.Doc());
    nameless.setLocalState({ cursor: { x: 1, y: 1, visible: true } });
    applyAwarenessUpdate(awareness, encodeAwarenessUpdate(nameless, [nameless.clientID]), 'remote');

    expect(getRoster().map(person => person.sessionId)).toEqual(['s-1', 's-2']);
    expect(getPeers()).toHaveLength(2);
  });

  it('writes the local pointer, selection and identity straight into the room', () => {
    const { awareness, cursors, people } = room();
    cursors.mockClear();
    setLocalCursor({ x: 1, y: 2, visible: true, worldX: 3, worldY: 4 });
    setLocalSelection({ nodeIds: ['a'], box: null });
    setLocalUser({ ...me, name: 'Renamed' });
    expect(awareness.getLocalState()).toEqual({
      user: { ...me, name: 'Renamed' },
      cursor: { x: 1, y: 2, visible: true, worldX: 3, worldY: 4 },
      selection: { nodeIds: ['a'], box: null },
    });
    // The local participant is nobody's peer: the people list never hears of it.
    expect(people).not.toHaveBeenCalled();
    expect(getPeers()).toEqual([]);
  });

  it('is seen again at once by those who saw this person leave, when the same room is opened again', () => {
    const doc = new Y.Doc();
    const first = new Awareness(doc);
    detach = attachAwareness(first, me);
    for (let x = 0; x < 40; x += 1) setLocalCursor({ x, y: 0, visible: true });
    // Somebody else in the room, who saw them come, move and leave.
    const other = new Awareness(new Y.Doc());
    const hears = (from: Awareness) => applyAwarenessUpdate(other, encodeAwarenessUpdate(from, [doc.clientID]), 'remote');
    hears(first);
    expect(other.getStates().get(doc.clientID)).toMatchObject({ user: me, cursor: { x: 39 } });
    removeAwarenessStates(other, [doc.clientID], 'remote');
    detach();
    first.destroy();

    // The tab is back on screen: the document is the same, the presence starts anew.
    const second = new Awareness(doc);
    detach = attachAwareness(second, me);
    hears(second);
    expect(other.getStates().get(doc.clientID)).toEqual({ user: me, cursor: null, selection: { nodeIds: [] } });
    second.destroy();
    other.destroy();
  });

  it('forgets everyone when the room closes, and ignores writes without a room', () => {
    const { awareness, people } = room();
    peer(awareness, { id: 'ada', name: 'Ada', color: '#a0a', sessionId: 's-ada' });
    expect(getRoster()).toHaveLength(1);
    detach?.();
    detach = null;
    expect(getRoster()).toEqual([]);
    expect(getPeers()).toEqual([]);
    expect(people).toHaveBeenCalledTimes(2);
    expect(() => setLocalCursor({ x: 0, y: 0, visible: false })).not.toThrow();
  });
});
