// The connection of a room, driven by the test instead of a socket. A test
// file puts it in the place of collab/useCollab:
//   vi.mock('../collab/useCollab', async () => ({
//     useCollab: (await import('./helpers/roomConnection')).useRoomConnection,
//   }));
// It stands apart from helpers/liveRoom.tsx, which renders the unit that
// imports useCollab.

import { useSyncExternalStore } from 'react';
import type { RoomDocs } from '../../collab/roomDocs';
import type { CollabRoomState } from '../../collab/useCollab';

const CLOSED: CollabRoomState = {
  room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
  offline: false, error: null, reconnectAttempt: 0, endedByHost: false,
};

let state = CLOSED;
let docs: RoomDocs | null = null;
const listeners = new Set<() => void>();

/** What the connection reports from here on. */
export function reportConnection(next: Partial<CollabRoomState>): void {
  state = { ...state, ...next };
  listeners.forEach(listener => listener());
}

export function resetConnection(): void {
  state = CLOSED;
  docs = null;
}

/** The room documents of the session that asked for a connection. */
export function sessionDocs(): RoomDocs {
  if (!docs) throw new Error('No session has asked for a room yet.');
  return docs;
}

export function useRoomConnection(_workflowId: string | null, _user: unknown, sessionRooms: RoomDocs): CollabRoomState {
  docs = sessionRooms;
  return useSyncExternalStore(
    listener => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => state,
  );
}
