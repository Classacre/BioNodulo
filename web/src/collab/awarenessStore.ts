// Who else is in the room and where they point. The y-protocols Awareness
// instance of the open room is the only copy: this store reads it, writes the
// local fields straight into it and tells subscribers what changed, so a
// pointer moving sixty times a second re-renders the cursors and nothing else.
//
// y-protocols renews the local state every 15 s and drops a participant that
// has been silent for 30 s, so there is no heartbeat or expiry of our own.

import { useSyncExternalStore } from 'react';
import type { Awareness } from 'y-protocols/awareness';
import type * as Y from 'yjs';
import type { AwarenessState, CollabUser } from './types';

/** A participant as the people list shows them. */
export interface RosterEntry {
  /** One per open editor: the same person in two windows is two entries. */
  sessionId: string;
  userId: string;
  name: string;
  color: string;
  role: CollabUser['role'];
  workflowId: string;
}

const NO_PEERS: AwarenessState[] = [];
const NO_ROSTER: RosterEntry[] = [];

// How far this person's clock had got in each room document that was left. The
// room remembers that clock, and a tab that comes back on screen has a new
// Awareness for the same document: starting at zero again, it would say nothing
// the room listens to until its clock had passed the old one.
const lastClocks = new WeakMap<Y.Doc, number>();

let awareness: Awareness | null = null;
let peers: AwarenessState[] = NO_PEERS;
let roster: RosterEntry[] = NO_ROSTER;
let rosterKey = '';
const peerListeners = new Set<() => void>();
const rosterListeners = new Set<() => void>();

function readPeers(source: Awareness): AwarenessState[] {
  const list: AwarenessState[] = [];
  source.getStates().forEach((state, clientId) => {
    if (clientId === source.clientID) return;
    // A participant's pointer can arrive before their identity has.
    const candidate = state as Partial<AwarenessState>;
    if (!candidate.user?.id) return;
    list.push({
      user: candidate.user,
      cursor: candidate.cursor ?? null,
      selection: candidate.selection ?? { nodeIds: [] },
    });
  });
  return list;
}

function toRoster(list: AwarenessState[]): RosterEntry[] {
  return list.map(({ user }) => ({
    sessionId: user.sessionId || user.id,
    userId: user.id,
    name: user.name,
    color: user.color,
    role: user.role,
    workflowId: user.workflowId || '',
  })).sort((a, b) => a.name.localeCompare(b.name) || a.sessionId.localeCompare(b.sessionId));
}

function refresh(): void {
  peers = awareness ? readPeers(awareness) : NO_PEERS;
  peerListeners.forEach(listener => listener());
  const nextRoster = peers.length ? toRoster(peers) : NO_ROSTER;
  const nextKey = JSON.stringify(nextRoster);
  if (nextKey === rosterKey) return;
  roster = nextRoster;
  rosterKey = nextKey;
  rosterListeners.forEach(listener => listener());
}

/** Makes `source` the room on screen and announces `user` in it. Returns the detach function. */
export function attachAwareness(source: Awareness, user: CollabUser): () => void {
  awareness = source;
  const lastClock = lastClocks.get(source.doc);
  if (lastClock !== undefined) source.meta.set(source.clientID, { clock: lastClock, lastUpdated: Date.now() });
  source.setLocalState({ user, cursor: null, selection: { nodeIds: [] } } satisfies AwarenessState);
  source.on('change', refresh);
  refresh();
  return () => {
    source.off('change', refresh);
    lastClocks.set(source.doc, source.meta.get(source.clientID)?.clock ?? 0);
    if (awareness !== source) return;
    awareness = null;
    refresh();
  };
}

/** Whether a room is open on screen, so that there is anyone to tell where this person points. */
export function hasAwareness(): boolean {
  return awareness !== null;
}

/** The local participant's name, colour or role changed. */
export function setLocalUser(user: CollabUser): void {
  awareness?.setLocalStateField('user', user);
}

export function setLocalCursor(cursor: AwarenessState['cursor']): void {
  awareness?.setLocalStateField('cursor', cursor);
}

export function setLocalSelection(selection: AwarenessState['selection']): void {
  awareness?.setLocalStateField('selection', selection);
}

function subscribePeers(listener: () => void): () => void {
  peerListeners.add(listener);
  return () => { peerListeners.delete(listener); };
}

function subscribeRoster(listener: () => void): () => void {
  rosterListeners.add(listener);
  return () => { rosterListeners.delete(listener); };
}

export const getPeers = (): AwarenessState[] => peers;
export const getRoster = (): RosterEntry[] => roster;

/** Every other participant with pointer and selection: changes on every pointer move. */
export function usePeers(): AwarenessState[] {
  return useSyncExternalStore(subscribePeers, getPeers);
}

/** The other participants: changes only when someone joins, leaves or changes identity. */
export function useRoster(): RosterEntry[] {
  return useSyncExternalStore(subscribeRoster, getRoster);
}

export { subscribePeers, subscribeRoster };
