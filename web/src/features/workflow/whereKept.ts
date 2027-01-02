// Where the versions and the audit log of a workflow are kept, and whose work
// this computer's app writes them for. Loaded with the first of them.

import { getDefaultStore } from 'jotai';
import { collabHostOf } from '../../api/remoteBase';
import { ownSession } from '../../auth/authStorage';
import { isTunnelGuest } from '../../auth/identity';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { getCommandContext } from '../../commands/context';
import { authUserAtom, cloudConfigAtom } from '../../state/appAtoms';
import { collabSessionAtom } from '../../state/collabSession';

/**
 * As things stand now: at the website, for a workflow saved in the cloud; here,
 * in the app's own backend; at the host of a shared session, for a workflow this
 * person joined there. Or why there is nothing to show.
 */
export function whereKept(id: string): 'cloud' | 'here' | 'host' | 'unsaved' | 'guest' | 'ended' {
  const store = getDefaultStore();
  if (store.get(cloudConfigAtom)?.editorMode) {
    if (getCommandContext()?.services.cloudRows()?.queue.isServerBacked(id)) return 'cloud';
    const invite = store.get(cloudInviteSessionAtom);
    return invite && !invite.member && invite.workflowId === id ? 'guest' : 'unsaved';
  }
  if (collabHostOf(id)) return 'host';
  if (!isTunnelGuest()) return 'here';
  // A page that came through the host's tunnel is still there after the session.
  return store.get(collabSessionAtom).status === 'active' ? 'host' : 'ended';
}

/** Whose work it is, as far as the app knows: the name given in a session, or that of the account. */
export function personName(): string {
  const store = getDefaultStore();
  const inSession = store.get(collabSessionAtom).status === 'active' ? ownSession()?.user.name : undefined;
  return inSession ?? store.get(authUserAtom)?.name ?? '';
}
