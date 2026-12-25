/**
 * The identity a share link gave this browser in the cloud editor: who the
 * person is in the shared workflow, and (for a guest) the room access and the
 * renewal credential that came with the invitation.
 */
import { atom } from 'jotai';

export interface CloudInviteSession {
  workflowId: string;
  member: boolean;
  role: 'viewer' | 'editor';
  identity: { name: string; kind: 'guest' | 'member' };
  /** Pre-minted room access (guests). Null for members. */
  room: string | null;
  roomToken: string | null;
  roomHost: string | null;
  /** When the room token stops opening connections, in milliseconds. */
  roomExpiresAt: number | null;
  /** Opaque redeemed-invite session: the credential a guest renews the room token with. */
  renewalToken: string | null;
  /**
   * The revision of the saved workflow the invitation handed over, as the
   * website named it. Null from a website that does not say: the guest's tab
   * then has no age to compare a room's stamp with, and takes every room that
   * holds something.
   */
  rowRevision: string | null;
  name: string;
}

/** The active guest/member session redeemed from a share link (null = none). */
export const cloudInviteSessionAtom = atom<CloudInviteSession | null>(null);

/** Last guest display name used, so a returning guest keeps their identity. */
const GUEST_NAME_KEY = 'bionodulo.collab.guestName';

export function storedGuestName(): string | null {
  try {
    return localStorage.getItem(GUEST_NAME_KEY);
  } catch {
    return null;
  }
}

export function storeGuestName(name: string): void {
  try {
    localStorage.setItem(GUEST_NAME_KEY, name);
  } catch {
    /* ignore */
  }
}
