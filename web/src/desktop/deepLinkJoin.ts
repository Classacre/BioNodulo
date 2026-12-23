// Joining the room of a bionodulo://open?h=<host>&w=<workflow>&i=<invite> link,
// which the website's join page hands to the desktop app.
import type { CollabLinkTarget } from '../collab/shareLinks';
import i18n from '../i18n';
import { requestCollab } from '../state/collabSession';
import { toast } from '../state/notifications';
import { onDeepLink } from './host';
import '../i18n/locales/en-surfaces/deepLink';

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
  // The website makes a link only for a room behind a quick tunnel. A link
  // without one names no machine, and any web page can offer it: it is never
  // tried on the app's own backend, which would answer a cloud account's token
  // with a 401 and so sign the person out.
  if (!remoteBase || !isValidRemoteBase(remoteBase)) {
    toast.error(i18n.t('deepLink.invalidTitle'), { id: 'deep-link-invalid', message: i18n.t('deepLink.invalidMessage') });
    return;
  }
  // The check proves the address IS a quick tunnel, not whose: anyone can have
  // one. So the join starts as a guest without a name there: the person is
  // asked for one before anything is sent, and nothing they are signed in with
  // ever goes to that host (api/remoteBase).
  requestCollab({ type: 'join', target: { ...target, host: { base: new URL(remoteBase).origin, guest: null } } });
}

/** Joins the room of every bionodulo://open link the desktop app is opened with. Returns the stop. */
export function startDeepLinkJoin(): () => void {
  return onDeepLink(joinFromDeepLink);
}
