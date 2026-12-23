import { useMemo } from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { collabSessionAtom } from '../state/collabSession';
import { cloudInviteSessionAtom } from './inviteSession';
import { getUserColor } from './userColor';
import { onQuickTunnel, readCollabLinkTarget } from '../collab/shareLinks';

/** Who the person is to the others in a workflow: on cursors, comments and the people list. */
export interface EditorIdentity {
  id: string;
  name: string;
  color: string;
}

/**
 * The identity shown for this person in `workflowId`: the guest name a share
 * link gave for that workflow or the host of its room knows them by, else the
 * signed-in user, else an unnamed "You".
 * Every person has a colour of their own, derived from their id.
 */
export function useEditorIdentity(workflowId: string | null | undefined): EditorIdentity {
  const { t } = useTranslation();
  const authUser = useAtomValue(authUserAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const guestName = invite && invite.workflowId === workflowId ? invite.name : null;
  const session = useAtomValue(collabSessionAtom);
  const hostGuest = session.joined?.workflowId === workflowId ? session.host?.guest?.user : undefined;
  const anonymousName = t('collab.anonymousUserName');
  return useMemo(() => {
    if (guestName) {
      const id = `guest:${guestName}`;
      return { id, name: guestName, color: getUserColor(id) };
    }
    if (hostGuest) return { id: hostGuest.id, name: hostGuest.name, color: hostGuest.color };
    if (authUser) return { id: authUser.id, name: authUser.name, color: authUser.color || getUserColor(authUser.id) };
    return { id: 'anonymous', name: anonymousName, color: getUserColor('anonymous') };
  }, [anonymousName, authUser, guestName, hostGuest]);
}

/**
 * Whether this page was served to a guest through a host's collaboration
 * tunnel. Through that tunnel a host's backend serves the editor, the node
 * catalogue and the room, and nothing else: no files, settings, runs or
 * assistant. The host says so in its config, also to a page reloaded without
 * its invitation; until the config has come (or from a host too old to say),
 * the address tells: a quick tunnel opened with an invitation. (A quick tunnel
 * alone says nothing: people also publish their own BioNodulo through one,
 * and they are its host.)
 */
export function isTunnelGuest(config: Pick<CloudConfig, 'tunnelGuest'> | null = getDefaultStore().get(cloudConfigAtom)): boolean {
  if (typeof config?.tunnelGuest === 'boolean') return config.tunnelGuest;
  return onQuickTunnel() && Boolean(readCollabLinkTarget()?.inviteToken);
}
