// Joining the room of a bionodulo://open?h=<host>&w=<workflow>&i=<invite> link,
// which the website's join page hands to the desktop app.
import { setCollabRemoteBase } from '../api/remoteBase';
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
  // Only adopt the tunnel host as the collab transport when it passes the
  // https + *.trycloudflare.com allowlist; a link with any other base joins
  // same-origin instead, also after a link that named a tunnel. Note this proves the base IS a trycloudflare quick
  // tunnel, not that it's the *legitimate* host — trycloudflare tunnels are
  // open to anyone, so opening an untrusted bionodulo://open link is a trust
  // decision (matching trycloudflare's ephemeral-tunnel model). The join is asked
  // for regardless; the workflow id is re-validated server-side against the invite.
  setCollabRemoteBase(isValidRemoteBase(remoteBase) ? remoteBase : null);
  requestCollab({ type: 'join', target });
}

/** Joins the room of every bionodulo://open link the desktop app is opened with. Returns the stop. */
export function startDeepLinkJoin(): () => void {
  return onDeepLink(joinFromDeepLink);
}
