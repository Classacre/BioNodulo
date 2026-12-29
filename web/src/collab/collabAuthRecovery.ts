import { ApiError } from '../api/client';
import type { CollabAuthAction } from '../state/collabSession';

/**
 * The app's own backend rejected the sign-in token itself (401): the person gives a name again
 * and the action is retried. A refusal for this identity (403: not the owner,
 * removed from the room, an invite that no longer works) is the host's answer.
 * A new identity would only sidestep it, so the token is kept and the reason
 * is shown instead.
 */
export function asksForNewIdentity(err: unknown): boolean {
  return err instanceof ApiError && err.status === 401;
}

export function recoverAndReprompt(
  err: unknown,
  deps: {
    /** Forgets the sign-in that was refused, and no other one. */
    dropSignIn: () => void;
    requestCollabAuth: (action: CollabAuthAction) => void;
    action: CollabAuthAction;
  },
): boolean {
  if (!asksForNewIdentity(err)) return false;
  deps.dropSignIn();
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
