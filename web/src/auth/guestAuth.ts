import { ApiError, apiGet, apiPost } from '../api/client';
import i18n from '../i18n';
import { clearToken, getAuthUser, getToken, setAuthUser, tokenExpired, type AuthSession } from './authStorage';
import { readCollabLinkTarget, type CollabLinkTarget } from '../collab/shareLinks';
import { getUserColor } from './userColor';
import '../i18n/locales/en-surfaces/collab';

interface AuthTokenResponse {
  token?: string;
  user_id?: string;
  name?: string;
}

interface AuthMeResponse {
  user_id?: string;
  name?: string;
}

export type AuthTokenError =
  | { code: 'api_failed'; status: number; statusText: string; body: string }
  | { code: 'missing_token' };

export function isAuthTokenError(err: unknown): err is AuthTokenError {
  if (!err || typeof err !== 'object' || !('code' in err)) return false;
  const code = (err as { code?: unknown }).code;
  return code === 'api_failed' || code === 'missing_token';
}

// Read once at load: the app strips the invite from the address bar after
// joining. A host only issues a token through its collaboration link to a guest
// who presents a live invite.
const landingInviteToken = readCollabLinkTarget()?.inviteToken ?? null;

/**
 * Fetch a new JWT token from the auth endpoint. With `room`, from the host of
 * that room, for the invitation the link to it carries.
 */
export async function fetchToken(name: string, room?: CollabLinkTarget): Promise<AuthSession> {
  let data: AuthTokenResponse;
  try {
    const inviteToken = room ? room.inviteToken : landingInviteToken;
    const body = inviteToken ? { name, invite_token: inviteToken } : { name };
    data = await apiPost<AuthTokenResponse>('/auth/token', body, { anonymous: true, collabHost: room?.host });
  } catch (err) {
    if (err instanceof ApiError) {
      // The backend's own reason, in words: an invitation that no longer works is the usual one.
      const detail = (err.body as { detail?: unknown } | null)?.detail;
      const reason = typeof detail === 'string' ? detail : err.body;
      const body = typeof reason === 'string' ? reason : JSON.stringify(reason ?? null);
      throw { code: 'api_failed', status: err.status, statusText: err.statusText, body } satisfies AuthTokenError;
    }
    throw err;
  }
  if (!data.token || !data.user_id) {
    throw { code: 'missing_token' } satisfies AuthTokenError;
  }
  return {
    token: data.token,
    user: {
      id: data.user_id,
      name: data.name || name,
      color: getUserColor(data.user_id),
      kind: 'guest',
    },
  };
}

/** Validate the existing token by calling /api/auth/me */
export async function initAuth(): Promise<boolean> {
  const token = getToken();
  if (!token) return false;
  if (tokenExpired(token)) {
    clearToken();
    return false;
  }

  try {
    const data = await apiGet<AuthMeResponse>('/auth/me', {
      headers: { Authorization: `Bearer ${token}` },
      anonymous: true,
    });
    if (!data.user_id) {
      clearToken();
      return false;
    }
    setAuthUser({
      id: data.user_id,
      name: data.name || i18n.t('collab.authAnonymousName'),
      color: getUserColor(data.user_id),
    });
    return true;
  } catch (err) {
    if (err instanceof ApiError) {
      // Token is invalid — clear it
      clearToken();
      return false;
    }
    // Network error — keep token for retry later
    return getAuthUser() !== null;
  }
}

/** Generate a random guest user name */
export function generateGuestName(): string {
  const adjectiveKeys = ['azure', 'crimson', 'emerald', 'golden', 'violet', 'silver', 'ruby', 'sapphire', 'amber', 'coral'];
  const nounKeys = ['phoenix', 'falcon', 'tiger', 'wolf', 'dragon', 'bear', 'eagle', 'shark', 'lion', 'hawk'];
  const adjective = i18n.t(`collab.guestAdjectives.${adjectiveKeys[Math.floor(Math.random() * adjectiveKeys.length)]}`);
  const noun = i18n.t(`collab.guestNouns.${nounKeys[Math.floor(Math.random() * nounKeys.length)]}`);
  const number = Math.floor(Math.random() * 9000) + 1000;
  return i18n.t('collab.guestName', { adjective, noun, number });
}
