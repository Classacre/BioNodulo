// Joining the room of a bionodulo://open?h=<host>&w=<workflow>&i=<invite> link,
// which the website's join page hands to the desktop app.
import type { CollabLinkTarget } from '../collab/shareLinks';
import { requestCollab } from '../state/collabSession';
import { onDeepLink } from './host';

export function deepLinkToJoin(link: string): { remoteBase: string | null; target: CollabLinkTarget } | null {
  let url: URL;
  try {
    url = new URL(link);
  } catch {
    return null;
  }
  if (url.protocol !== 'bionodulo:') return null;
  // An engine that does not give a non-special URL a host (older Chromium)
  // leaves it at the head of the path: "//open".
  const host = url.hostname || url.pathname.replace(/^\/\//, '').split('/')[0];
  if (host !== 'open') return null;
  const workflowId = url.searchParams.get('w');
  if (!workflowId) return null;
  return {
    remoteBase: url.searchParams.get('h'),
    target: { workflowId, inviteToken: url.searchParams.get('i') },
  };
}

export function isValidRemoteBase(base: string | null): boolean {
  if (!base) return false;
  try {
    const url = new URL(base);
    return url.protocol === 'https:' && url.hostname.endsWith('.trycloudflare.com');
  } catch {
    return false;
  }
}

export function joinFromDeepLink(link: string): void {
  const result = deepLinkToJoin(link);
  if (!result) return;
  const { remoteBase, target } = result;
  // The room is looked for on the host the link names only when that is an
  // https *.trycloudflare.com address; a link with any other base joins on the
  // app's own backend. This proves the base IS a quick tunnel, not whose:
  // anyone can have one. So the join starts as a guest without a name there:
  // the person is asked for one before anything is sent, and nothing they are
  // signed in with ever goes to that host (api/remoteBase).
  const host = remoteBase && isValidRemoteBase(remoteBase) ? { base: new URL(remoteBase).origin, guest: null } : undefined;
  requestCollab({ type: 'join', target: host ? { ...target, host } : target });
}

/** Joins the room of every bionodulo://open link the desktop app is opened with. Returns the stop. */
export function startDeepLinkJoin(): () => void {
  return onDeepLink(joinFromDeepLink);
}
