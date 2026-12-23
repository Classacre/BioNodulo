// Where the open collaboration room lives when that is not the app's own
// backend: a host on another machine, reached through its tunnel, and who this
// person is there.
//
// A tunnel is a stranger's machine: anybody can have an address on it. What is
// stored in this browser (the account's access token, the token of the app's
// own backend) is never sent there. A host knows this person by the guest
// token it issued itself, which is held here in memory only, in the same
// object as the address it is for, and goes when that address goes.
import { getToken, type AuthSession } from '../auth/authStorage';

export interface CollabHost {
  /** The address of the tunnel, without a path. */
  readonly base: string;
  /** Who this person is at that host, with the token it issued; null until it has. */
  readonly guest: AuthSession | null;
}

let openHost: CollabHost | null = null;

/** The host of the open room; null for the app's own backend, or no room. */
export function setCollabHost(host: CollabHost | null): void {
  openHost = host;
}

export function getCollabHost(): CollabHost | null {
  return openHost;
}

/** The token collaboration requests and sockets to `host` carry (null: the app's own backend). */
export function collabToken(host: CollabHost | null = openHost): string | null {
  return host ? host.guest?.token ?? null : getToken();
}
