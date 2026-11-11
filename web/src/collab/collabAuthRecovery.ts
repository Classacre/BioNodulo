import { ApiError } from '../api/client';
import type { CollabLinkTarget } from './shareLinks';

export type CollabAuthAction = { type: 'create' } | { type: 'join'; target: CollabLinkTarget };

export function isAuthRejection(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 401 || err.status === 403);
}

// A refused join (403) is the host's answer for this identity: removed from the
// room, or an invite that no longer works. Signing in again would only mint a
// new identity and sidestep the removal, so a join asks again only when the
// token itself is rejected (401).
function asksForNewIdentity(err: unknown, action: CollabAuthAction): boolean {
  if (action.type === 'join') return err instanceof ApiError && err.status === 401;
  return isAuthRejection(err);
}

export function recoverAndReprompt(
  err: unknown,
  deps: {
    clearToken: () => void;
    setAuthUser: (u: null) => void;
    requestCollabAuth: (action: CollabAuthAction) => void;
    action: CollabAuthAction;
  },
): boolean {
  if (!asksForNewIdentity(err, deps.action)) return false;
  deps.clearToken();
  deps.setAuthUser(null);
  deps.requestCollabAuth(deps.action);
  return true;
}

/** The server's reason for a refused collaboration request, for an error toast. */
export function collabErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const detail = (err.body as { detail?: unknown } | null)?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  return err instanceof Error ? err.message : String(err);
}
