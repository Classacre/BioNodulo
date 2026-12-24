// Desktop OAuth 2.0 (Authorization Code + PKCE) token machinery for the
// locally-run app. Clerk is the OAuth provider; the app is a public client. The
// browser sign-in yields an authorization code (captured by the local backend
// loopback callback); we exchange it — and later refresh it — through the local
// backend's /api/desktop/token proxy (avoids browser↔Clerk CORS). Access tokens
// are short-lived; the refresh token (persisted locally) keeps the session alive
// without re-opening the browser. This is the correct native-app pattern, and it
// replaces the earlier short-lived-JWT hand-off.
import { apiPost } from '../../api/client';
import { getUserColor } from '../../auth/userColor';
import {
  setToken, setAuthUser, setAuthSession, clearToken, getToken, getAuthUser, cloudAccount, ownSession, type AuthUser,
} from '../../auth/authStorage';
import { getDefaultStore } from 'jotai';
import { authUserAtom } from '../../state/appAtoms';
import { collabSessionAtom } from '../../state/collabSession';

export interface OAuthConfig { clientId: string; authorizeUrl: string; tokenUrl: string; }
export const OAUTH_SCOPES = 'openid profile email offline_access user:org:read';

const REFRESH_KEY = 'bionodulo_oauth_refresh';
const EXP_KEY = 'bionodulo_oauth_exp';       // access-token expiry (ms epoch)
const REFRESH_SKEW_MS = 60_000;               // refresh a minute before expiry
const REFRESH_RETRY_MS = 30_000;

const store = getDefaultStore();
let refreshTimer: ReturnType<typeof setTimeout> | null = null;
let sessionGeneration = 0;

interface TokenResponse {
  access_token?: string;
  refresh_token?: string;
  id_token?: string;
  expires_in?: number;
  error?: string;
  error_description?: string;
}

// --- PKCE helpers ------------------------------------------------------------
function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = '';
  for (const b of arr) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
export function genState(): string {
  return b64url(crypto.getRandomValues(new Uint8Array(16)));
}
export function genVerifier(): string {
  return b64url(crypto.getRandomValues(new Uint8Array(32)));
}
export async function challengeFor(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  return b64url(digest);
}

/** The loopback redirect URI. Always 127.0.0.1 (RFC 8252 §7.3 port-flexible). */
export function redirectUri(): string {
  const port = window.location.port || (window.location.protocol === 'https:' ? '443' : '80');
  return `http://127.0.0.1:${port}/api/desktop/callback`;
}

function decodeJwt(token: string): { sub?: string; name?: string; email?: string } {
  try {
    const json = atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'));
    return JSON.parse(json);
  } catch {
    return {};
  }
}

/** Puts the stored account on screen; the object already shown for it stays. */
function showAccount(account: AuthUser): void {
  store.set(authUserAtom, shown => (shown?.id === account.id ? shown : account));
}

/** What the last sign-in left here to renew itself with, and until when its token holds. */
function storedRenewal(): { refresh: string | null; expMs: number } {
  try {
    return { refresh: localStorage.getItem(REFRESH_KEY), expMs: Number(localStorage.getItem(EXP_KEY) || 0) };
  } catch {
    return { refresh: null, expMs: 0 };
  }
}

/**
 * Shows the cloud account a sign-in of this app left here, while its token
 * holds: after a start nothing else does until the next renewal. Only the
 * account: a guest's name, and the one the app's own backend gave beside the
 * account, stay out. A token that has run out shows nobody; its renewal says
 * who is there.
 */
export function showStoredAccount(): void {
  const { refresh, expMs } = storedRenewal();
  if (!refresh || expMs <= Date.now()) return;
  const account = getToken() ? cloudAccount() : null;
  if (account) showAccount(account);
}

/** Persist tokens, publish the bearer + identity, and schedule the next refresh. */
export function applyTokens(oauth: OAuthConfig, tokens: TokenResponse): boolean {
  if (!tokens.access_token) return false;
  // Who was here before. A guest's token is one the app's own backend issued,
  // and what a session on it goes on with.
  const before = getAuthUser();
  const guestToken = before?.kind === 'guest' ? getToken() : null;
  setToken(tokens.access_token);
  const expMs = Date.now() + Math.max(30, tokens.expires_in ?? 3600) * 1000;
  try {
    localStorage.setItem(EXP_KEY, String(expMs));
    if (tokens.refresh_token) localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  } catch { /* ignore */ }

  // Identity for display comes from the id_token (openid scope). The opaque
  // access token can't be decoded. A renewal may come without one: the stored
  // account stays, but a guest's name must not stand beside the account's token.
  if (tokens.id_token || before?.kind !== 'account') {
    const claims = decodeJwt(tokens.id_token ?? '');
    const id = claims.sub || 'me';
    const user = { id, name: claims.name || claims.email || id, color: getUserColor(id), kind: 'account' as const };
    setAuthUser(user);
    if (before && guestToken) setAuthSession({ token: guestToken, user: before });
    store.set(authUserAtom, user);
  } else {
    // After a start the page may not have shown it yet.
    showAccount(before);
  }
  scheduleRefresh(oauth);
  return true;
}

/** Exchange an authorization code for tokens via the local backend proxy. */
export async function exchangeCode(oauth: OAuthConfig, code: string, verifier: string): Promise<TokenResponse> {
  return apiPost<TokenResponse>('/desktop/token', {
    token_url: oauth.tokenUrl,
    client_id: oauth.clientId,
    grant_type: 'authorization_code',
    code,
    redirect_uri: redirectUri(),
    code_verifier: verifier,
  });
}

async function refreshOnce(oauth: OAuthConfig): Promise<boolean> {
  const generation = sessionGeneration;
  let refresh: string | null = null;
  try { refresh = localStorage.getItem(REFRESH_KEY); } catch { /* ignore */ }
  if (!refresh) return false;
  try {
    const tokens = await apiPost<TokenResponse>('/desktop/token', {
      token_url: oauth.tokenUrl,
      client_id: oauth.clientId,
      grant_type: 'refresh_token',
      refresh_token: refresh,
    });
    // Signing out must win over a response already in flight.
    if (generation !== sessionGeneration) return false;
    if (tokens.error || !tokens.access_token) { signOutOAuth(); return false; }
    return applyTokens(oauth, tokens);
  } catch {
    // A temporary outage must not permanently stop session renewal.
    if (generation === sessionGeneration) queueRefresh(oauth, REFRESH_RETRY_MS);
    return false;
  }
}

function queueRefresh(oauth: OAuthConfig, delay: number): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    refreshTimer = null;
    void refreshOnce(oauth);
  }, delay);
}

/** Schedule a refresh shortly before the access token expires. */
function scheduleRefresh(oauth: OAuthConfig): void {
  let expMs = 0;
  try { expMs = Number(localStorage.getItem(EXP_KEY) || 0); } catch { /* ignore */ }
  const delay = Math.max(5_000, expMs - Date.now() - REFRESH_SKEW_MS);
  queueRefresh(oauth, delay);
}

/** On boot: if we hold a refresh token, restore the session (refresh if stale). */
export async function initDesktopOAuth(oauth: OAuthConfig): Promise<void> {
  const { refresh, expMs } = storedRenewal();
  if (!refresh) return;
  showStoredAccount();
  if (expMs - Date.now() < REFRESH_SKEW_MS) {
    await refreshOnce(oauth);
  } else {
    scheduleRefresh(oauth);
  }
}

/**
 * Clear the OAuth session (bearer + refresh token + timer). A person in a
 * session on the app's own backend goes on there as the guest they are to it.
 */
export function signOutOAuth(): void {
  sessionGeneration += 1;
  if (refreshTimer) { clearTimeout(refreshTimer); refreshTimer = null; }
  try {
    localStorage.removeItem(REFRESH_KEY);
    localStorage.removeItem(EXP_KEY);
  } catch { /* ignore */ }
  const { status, host } = store.get(collabSessionAtom);
  const own = status !== 'idle' && !host ? ownSession() : null;
  clearToken();
  if (own) setAuthSession(own);
  store.set(authUserAtom, getAuthUser());
}
