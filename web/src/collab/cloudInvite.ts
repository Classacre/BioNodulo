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

/** Create a share link (team members only — the website enforces ownership). */
export async function createCloudInvite(
  workflowId: string,
  role: 'viewer' | 'editor',
): Promise<{ link: string; token: string }> {
  return call<{ link: string; token: string }>('/collab/invites', {
    method: 'POST',
    body: JSON.stringify({ workflowId, role }),
  });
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
