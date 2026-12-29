// Where the open collaboration room lives when that is not the app's own
// backend: a host on another machine, reached through its tunnel, and who this
// person is there.
//
// A tunnel is a stranger's machine: anybody can have an address on it. What is
// stored in this browser (the account's access token, the token of the app's
// own backend) is never sent there. A host knows this person by the guest
// token it issued itself, which is held here in memory only, together with the
// address it is for, and goes to no other address. It is kept after the room
// is left, for as long as the app runs: to the host a new token is a new
// person, and what it decided about this one (a viewer from now on, removed)
// would not hold when they open the same link again.
import { getToken, ownSession, tokenExpired, type AuthSession } from '../auth/authStorage';

export interface CollabHost {
  /** The address of the tunnel, without a path. */
  readonly base: string;
  /** Who this person is at that host, with the token it issued; null until it has. */
  readonly guest: AuthSession | null;
}

/** The guest sign-ins hosts issued since the app was started, by address and workflow. */
const keptGuests = new Map<string, AuthSession>();
const keptUnder = (base: string, workflowId: string) => `${base}\n${workflowId}`;

/** Remembers who this person is at a host they joined a workflow of; `null` forgets it, when the host refused it. */
export function keepGuest(base: string, workflowId: string, guest: AuthSession | null): void {
  if (guest) keptGuests.set(keptUnder(base, workflowId), guest);
  else keptGuests.delete(keptUnder(base, workflowId));
}

/** Who this person already is at that address for that workflow, unless its time is over. */
export function keptGuest(base: string, workflowId: string): AuthSession | null {
  const guest = keptGuests.get(keptUnder(base, workflowId));
  return guest && !tokenExpired(guest.token) ? guest : null;
}

let openHost: CollabHost | null = null;
let openWorkflowId: string | undefined;

/** The host of the open room, and the workflow joined there; null for the app's own backend, or no room. */
export function setCollabHost(host: CollabHost | null, workflowId?: string): void {
  openHost = host;
  openWorkflowId = workflowId;
}

export function getCollabHost(): CollabHost | null {
  return openHost;
}

/**
 * The host to ask about one workflow: that of the open room for the workflow
 * joined there, and null, the app's own backend, for every other one. Another
 * machine is told nothing of this person's other tabs.
 */
export function collabHostOf(workflowId: string | null): CollabHost | null {
  return workflowId === openWorkflowId ? openHost : null;
}

/**
 * The token requests and sockets to `host` carry. For the app's own backend
 * (null) that is the token of every request it answers itself, runs and the
 * event socket included: it asks for one it can check while
 * bionodulo.collab.enabled is on.
 * What it issued itself comes first; the account's token is what a self-hosted
 * app that accepts the account goes by.
 */
export function collabToken(host: CollabHost | null = openHost): string | null {
  return host ? host.guest?.token ?? null : ownSession()?.token ?? getToken();
}
