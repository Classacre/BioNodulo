import { getUserColor } from './userColor';

export interface AuthUser {
  id: string;
  name: string;
  color: string;
  kind?: 'guest' | 'account';
}

const TOKEN_KEY = 'bionodulo_auth_token';
const USER_KEY = 'bionodulo_auth_user';
const OWN_KEY = 'bionodulo_own_session';
/** What the desktop app's sign-in renews itself with (hooks/cloud/desktopOAuth.ts). */
export const OAUTH_REFRESH_KEY = 'bionodulo_oauth_refresh';

export interface AuthSession {
  token: string;
  user: AuthUser;
}

function decodeJwtPayload(token: string): Record<string, unknown> | null {
  try {
    const parts = token.split('.');
    if (parts.length < 2) return null;
    const normalized = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=');
    const json = decodeURIComponent(
      atob(padded).split('').map(char => `%${char.charCodeAt(0).toString(16).padStart(2, '0')}`).join(''),
    );
    return JSON.parse(json) as Record<string, unknown>;
  } catch {
    return null;
  }
}

export function tokenExpired(token: string): boolean {
  const payload = decodeJwtPayload(token);
  const exp = typeof payload?.exp === 'number' ? payload.exp : null;
  return exp !== null && exp * 1000 <= Date.now();
}

/**
 * Get the stored JWT token from localStorage. One that has run out is
 * forgotten, and the person with it, except for an account that can renew its
 * sign-in: who it is stays known until the renewal.
 */
export function getToken(): string | null {
  try {
    const token = localStorage.getItem(TOKEN_KEY);
    if (token && tokenExpired(token)) {
      if (cloudAccount() && localStorage.getItem(OAUTH_REFRESH_KEY)) localStorage.removeItem(TOKEN_KEY);
      else clearToken();
      return null;
    }
    return token;
  } catch {
    return null;
  }
}

/** Store a JWT token in localStorage */
export function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // Storage may be disabled or full
  }
}

/** Store authenticated user details returned by the backend */
export function setAuthUser(user: AuthUser): void {
  try {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  } catch {
    // Storage may be disabled or full
  }
}

/** The cloud account that is signed in here, or null: also when the stored user is a guest. */
export function cloudAccount(): AuthUser | null {
  const user = getAuthUser();
  return user?.kind === 'account' ? user : null;
}

/** The token of the cloud account; null for a guest, whose token the website did not issue. */
export function accountToken(): string | null {
  const token = getToken();
  return token && cloudAccount() ? token : null;
}

/**
 * The sign-in the app's own backend issued to the person while the cloud
 * account of now was signed in. That backend cannot check the account's
 * token, and the website cannot check this one, so the two are kept apart:
 * neither party ends or replaces the other's. It counts only for the account
 * it was issued beside, and no longer than its token does.
 */
export function ownSession(): AuthSession | null {
  try {
    const own = JSON.parse(localStorage.getItem(OWN_KEY) ?? 'null') as (AuthSession & { account: string }) | null;
    return own?.token && own.account === cloudAccount()?.id && !tokenExpired(own.token) ? { token: own.token, user: own.user } : null;
  } catch {
    return null;
  }
}

/** Forgets what the app's own backend issued beside the account; the account stays signed in. */
export function clearOwnSession(): void {
  try {
    localStorage.removeItem(OWN_KEY);
  } catch {
    // Storage may be disabled
  }
}

/**
 * Stores a sign-in the app's own backend issued: beside the cloud account when
 * one is signed in, else as the sign-in of this browser.
 */
export function setAuthSession(session: AuthSession): void {
  const account = cloudAccount();
  if (account) {
    try {
      localStorage.setItem(OWN_KEY, JSON.stringify({ ...session, account: account.id }));
    } catch {
      // Storage may be disabled or full
    }
    return;
  }
  setToken(session.token);
  setAuthUser(session.user);
}

/** Remove the stored JWT token */
export function clearToken(): void {
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  } catch {
    // Storage may be disabled
  }
}

/** Get stored auth user info returned by the server */
export function getAuthUser(): AuthUser | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<AuthUser>;
    if (!parsed.id || !parsed.name) return null;
    return {
      id: String(parsed.id),
      name: String(parsed.name),
      color: String(parsed.color || getUserColor(String(parsed.id))),
      kind: parsed.kind === 'account' ? 'account' : 'guest',
    };
  } catch {
    return null;
  }
}

export function isGuestUser(user: { kind?: 'guest' | 'account' } | null): boolean {
  return !!user && user.kind !== 'account';
}


// --- token refresh hook -------------------------------------------------
//
// getToken() deliberately clears an expired token and returns null, so a request
// made a second past the TTL goes out with NO Authorization header and is
// rejected as Unauthorized. Clerk's session token lives ~60s and is re-pulled on
// a 45s interval, but browsers throttle timers in background tabs, so that
// window is missed routinely -- the user sees "Unauthorized" for a run that is
// actually fine.
//
// The auth layer registers a refresher here; the API client calls it once
// before retrying a 401 rather than surfacing a transient failure.
type TokenRefresher = () => Promise<string | null>;

let tokenRefresher: TokenRefresher | null = null;

export function registerTokenRefresher(refresher: TokenRefresher | null): void {
  tokenRefresher = refresher;
}

/** Force a fresh token. Returns null when no refresher is registered. */
export async function refreshToken(): Promise<string | null> {
  if (!tokenRefresher) return null;
  try {
    return await tokenRefresher();
  } catch {
    return null;
  }
}

// --- renewal of the cloud account's sign-in -------------------------------
//
// For requests to the website only. The app's own backend answers 401 to an
// account it cannot check, which says nothing about the account, so the desktop
// app's renewal must not be the refresher above.

/** How asking for a new token went: 'unreachable' says nothing about the sign-in. */
export type AccountRenewal = 'renewed' | 'refused' | 'unreachable';

const RENEWAL_PAUSE_MS = 10 * 60_000;
let accountRenewal: (() => Promise<AccountRenewal>) | null = null;
let pausedUntil = 0;

/** The desktop app's renewal while somebody is signed in; null when that ends. */
export function registerAccountRenewal(renewal: typeof accountRenewal): void {
  accountRenewal = renewal;
  if (!renewal) pausedUntil = 0;
}

/**
 * The website refused a token that had just been renewed. It may not know this
 * app and refuse every one, so for a while its refusals ask for none.
 */
export function pauseAccountRenewal(): void {
  if (accountRenewal) pausedUntil = Date.now() + RENEWAL_PAUSE_MS;
}

/** Renews the account's token; `afterRefusal` when the website refused the present one. */
export async function renewAccountToken(afterRefusal = false): Promise<AccountRenewal> {
  if (!accountRenewal) return await refreshToken() ? 'renewed' : 'refused';
  return afterRefusal && Date.now() < pausedUntil ? 'refused' : accountRenewal();
}
