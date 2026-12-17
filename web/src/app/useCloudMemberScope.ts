// Whom this page acts for in the cloud. Someone who opened a teammate's
// invite without being a member of that team is its guest: nothing of the
// team's is kept in this browser for them (no recent list, snippets, closed
// tabs or cloud run logs of that team). Anyone else acts for the account and
// team of the configuration.
import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import type { CloudConfig } from '../state/appAtoms';

export interface CloudMemberScope {
  /** The invite this page was opened with, member or not. */
  invite: CloudInviteSession | null;
  /** That invite when it makes the person a guest, else null. */
  guestInvite: CloudInviteSession | null;
  /** The account and team browser storage is kept for; null for a guest. */
  member: { userId: string | undefined; teamId: string | undefined } | null;
}

export function useCloudMemberScope(cloudConfig: CloudConfig | null): CloudMemberScope {
  const invite = useAtomValue(cloudInviteSessionAtom);
  const userId = cloudConfig?.user?.id;
  const teamId = cloudConfig?.team?.id;
  return useMemo(() => {
    const guestInvite = invite && !invite.member ? invite : null;
    return { invite, guestInvite, member: guestInvite ? null : { userId, teamId } };
  }, [invite, userId, teamId]);
}
