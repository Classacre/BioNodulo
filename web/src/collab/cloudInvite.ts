/**
 * Cloud share-link invites (editor SPA side).
 *
 * A link like /build?workflow=<id>&invite=bni_<token> redeems through the
 * website's PUBLIC /api/collab/join. Guests receive the workflow definition,
 * a pre-minted collab room token (injected into useCollab instead of the
 * team mint), a display-name identity and an opaque redeemed-session
 * renewalToken. Guests cannot submit runs; the website accepts it only as
 * the credential that renews the guest's room token (renewGuestRoom).
 *
 * Logged-in members of the owning team get member:true and the SPA uses its
 * normal team path instead.
 */
import type { CollabJoin, CollabToken } from '@bionodulo/contract';
import { call } from '../api/website';
import { storeGuestName, type CloudInviteSession } from '../auth/inviteSession';
import i18n from '../i18n';
import { ROOM_PROTOCOL } from './config';

/**
 * When a room token stops opening connections, in milliseconds. The website
 * states it in Unix seconds.
 */
export function roomExpiryMs(expiresAt: number): number {
  return expiresAt < 1e11 ? expiresAt * 1000 : expiresAt;
}

/**
 * The credential a guest renews its room token with. A website from before the
 * field was renamed sends it as runToken only.
 */
function renewalTokenOf(answer: Pick<CollabToken, 'renewalToken' | 'runToken'>): string | null {
  return answer.renewalToken ?? answer.runToken ?? null;
}

/** Redeem an invite. Throws on invalid/expired/revoked tokens (404). */
export async function joinCloudInvite(
  inviteToken: string,
  name?: string | null,
): Promise<{ session: CloudInviteSession; workflow: CollabJoin['workflow'] }> {
  const data = await call<CollabJoin>('/collab/join', {
    method: 'POST',
    body: JSON.stringify({ invite: inviteToken, protocol: ROOM_PROTOCOL, ...(name ? { name } : {}) }),
  });
  const guestName = data.identity?.name ?? name ?? 'Guest';
  if (!data.member && data.identity?.name) storeGuestName(data.identity.name);
  return {
    session: {
      workflowId: data.workflow.id,
      member: data.member,
      role: data.role,
      identity: data.identity ?? { name: guestName, kind: data.member ? 'member' : 'guest' },
      room: data.member ? null : data.room,
      roomToken: data.member ? null : data.token,
      roomHost: data.member ? null : data.host,
      roomExpiresAt: data.member ? null : roomExpiryMs(data.expiresAt),
      renewalToken: renewalTokenOf(data),
      rowRevision: data.workflow.updatedAt ?? null,
      name: guestName,
    },
    workflow: data.workflow,
  };
}

/** A share link just made. A website from before links always ended leaves `expiresAt` out. */
export interface CloudInviteMade {
  id: string;
  link: string;
  expiresAt?: string;
}

/** Create a share link (team members only — the website enforces ownership). */
export function createCloudInvite(workflowId: string, role: 'viewer' | 'editor'): Promise<CloudInviteMade> {
  return call<CloudInviteMade>('/collab/invites', {
    method: 'POST',
    body: JSON.stringify({ workflowId, role }),
  });
}

/** A share link as the website lists it for the team: everything but the link itself. */
export interface CloudInviteListed {
  id: string;
  role: 'viewer' | 'editor';
  useCount: number;
  maxUses: number | null;
  /** Null for a link from before links always ended. */
  expiresAt: string | null;
  revokedAt: string | null;
  /**
   * Who made it, and whether they are still in the team. Null when nobody
   * knows (their account was deleted); a website from before the field leaves
   * it out.
   */
  madeBy?: { name: string | null; inTeam: boolean } | null;
}

/**
 * The links of a workflow that are neither cancelled nor past their end,
 * newest first. One whose uses are used up is among them: the guests who came
 * by it are still let in again.
 */
export async function openCloudInvites(workflowId: string): Promise<CloudInviteListed[]> {
  const { invites } = await call<{ invites: CloudInviteListed[] }>(`/collab/invites?workflowId=${encodeURIComponent(workflowId)}`);
  return invites.filter(({ revokedAt, expiresAt }) => !revokedAt && (!expiresAt || Date.parse(expiresAt) > Date.now()));
}

/** The day a link ends, in the language on screen. */
export function linkEndDay(expiresAt: string): string {
  return new Intl.DateTimeFormat(i18n.language, { dateStyle: 'long' }).format(new Date(expiresAt));
}

/** Cancels a link, whoever of the team made it. */
export async function cancelCloudInvite(id: string): Promise<void> {
  await call(`/collab/invites?id=${encodeURIComponent(id)}`, { method: 'DELETE' });
}

/**
 * A guest's renewed room access, with the credential for the renewal after it.
 * The credential is good for one hour and fetches a new room token, which
 * lasts 15 minutes, about every 10 minutes.
 */
export interface GuestRoomRenewal extends Pick<CollabToken, 'room' | 'token' | 'host' | 'expiresAt'> {
  renewalToken: string | null;
}

/**
 * Renews a guest's room token with the session the invitation gave. The
 * website checks the invitation again, so a revoked one is refused (404); a
 * website without the route answers 401. The protocol goes with it: a renewal
 * has to name the room the guest sits in, or the renewed token would not open it.
 */
export async function renewGuestRoom(session: CloudInviteSession): Promise<GuestRoomRenewal> {
  const renewed = await call<CollabToken>('/collab/token', {
    method: 'POST',
    headers: { Authorization: `Bearer ${session.renewalToken}` },
    body: JSON.stringify({ workflowId: session.workflowId, protocol: ROOM_PROTOCOL }),
  });
  return { ...renewed, renewalToken: renewalTokenOf(renewed) };
}
