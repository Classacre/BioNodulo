import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { authUserAtom } from '../state/appAtoms';
import { cloudInviteSessionAtom } from './inviteSession';
import { getUserColor } from './userColor';
import { readCollabLinkTarget } from '../collab/shareLinks';

/** Who the person is to the others in a workflow: on cursors, comments and the people list. */
export interface EditorIdentity {
  id: string;
  name: string;
  color: string;
}

/**
 * The identity shown for this person in `workflowId`: the guest name a share
 * link gave for that workflow, else the signed-in user, else an unnamed "You".
 * Every person has a colour of their own, derived from their id.
 */
export function useEditorIdentity(workflowId: string | null | undefined): EditorIdentity {
  const { t } = useTranslation();
  const authUser = useAtomValue(authUserAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const guestName = invite && invite.workflowId === workflowId ? invite.name : null;
  const anonymousName = t('collab.anonymousUserName');
  return useMemo(() => {
    if (guestName) {
      const id = `guest:${guestName}`;
      return { id, name: guestName, color: getUserColor(id) };
    }
    if (authUser) return { id: authUser.id, name: authUser.name, color: authUser.color || getUserColor(authUser.id) };
    return { id: 'anonymous', name: anonymousName, color: getUserColor('anonymous') };
  }, [anonymousName, authUser, guestName]);
}

/**
 * Whether this page was served to a guest through a host's collaboration
 * tunnel: its address is a quick tunnel and it was opened with an invitation.
 * (A quick tunnel alone says nothing: people also publish their own BioNodulo
 * through one, and they are its host.) Through its collaboration tunnel a
 * host's backend serves the editor, the node catalogue and the room, and
 * nothing else: no files, settings, runs or assistant.
 */
export function isTunnelGuest(): boolean {
  return window.location.hostname.endsWith('.trycloudflare.com') && Boolean(readCollabLinkTarget()?.inviteToken);
}
