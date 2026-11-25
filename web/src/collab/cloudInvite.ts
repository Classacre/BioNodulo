/**
 * Cloud share-link invites (editor SPA side).
 *
 * A link like /build?workflow=<id>&invite=bni_<token> redeems through the
 * website's PUBLIC /api/collab/join. Guests receive the workflow definition,
 * a pre-minted collab room token (injected into useCollab instead of the
 * team mint), a display-name identity and an opaque redeemed-session
 * runToken. Guests cannot submit runs; the website accepts runToken only as
 * the credential that renews the guest's room token (renewGuestRoom).
 *
 * Logged-in members of the owning team get member:true and the SPA uses its
 * normal team path instead.
 */
import { call } from '../api/website';
import { storeGuestName, type CloudInviteSession } from '../auth/inviteSession';

/**
 * When a room token stops opening connections, in milliseconds. The website
 * states it in Unix seconds.
 */
export function roomExpiryMs(expiresAt: number): number {
  return expiresAt < 1e11 ? expiresAt * 1000 : expiresAt;
}

interface JoinResponse {
  member: boolean;
  role: 'viewer' | 'editor';
  identity?: { name: string; kind: 'guest' | 'member' };
  workflow: { id: string; name: string; definition: unknown };
  room: string;
  token: string;
  host: string;
  expiresAt: number;
  runToken?: string | null;
}

/** Redeem an invite. Throws on invalid/expired/revoked tokens (404). */
export async function joinCloudInvite(
  inviteToken: string,
  name?: string | null,
): Promise<{ session: CloudInviteSession; workflow: JoinResponse['workflow'] }> {
  const data = await call<JoinResponse>('/collab/join', {
    method: 'POST',
    body: JSON.stringify({ invite: inviteToken, ...(name ? { name } : {}) }),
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
      runToken: data.runToken ?? null,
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

/** A guest's renewed room access, with the credential for the renewal after it. */
export interface GuestRoomRenewal {
  room: string;
  token: string;
  host: string;
  expiresAt: number;
  /** Replaces the session's runToken: each one is good for one room-token lifetime. */
  runToken?: string | null;
}

/**
 * Renews a guest's room token with the session the invitation gave. The
 * website checks the invitation again, so a revoked one is refused (404); a
 * website without the route answers 401.
 */
export function renewGuestRoom(session: CloudInviteSession): Promise<GuestRoomRenewal> {
  return call<GuestRoomRenewal>('/collab/token', {
    method: 'POST',
    headers: { Authorization: `Bearer ${session.runToken}` },
    body: JSON.stringify({ workflowId: session.workflowId }),
  });
}
