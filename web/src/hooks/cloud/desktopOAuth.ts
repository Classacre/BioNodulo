// The stored sign-in of the locally-run app: OAuth 2.0 tokens (Authorization
// Code + PKCE) and their renewal. Clerk is the OAuth provider; the app is a
// public client. The browser sign-in (useDesktopAuth.ts, desktopSignInCode.ts)
// yields the tokens; they are renewed here through the local backend's
// /api/desktop/token proxy (avoids browser↔Clerk CORS). Access tokens are
// short-lived; the refresh token (persisted locally) keeps the session alive
// without re-opening the browser, until the provider refuses it. This is the
// correct native-app pattern, and it replaces the earlier short-lived-JWT
// hand-off.
import { apiPost } from '../../api/client';
import { getUserColor } from '../../auth/userColor';
import {
  OAUTH_REFRESH_KEY, setToken, setAuthUser, setAuthSession, clearToken, getToken, getAuthUser, cloudAccount, ownSession,
  registerAccountRenewal, type AccountRenewal, type AuthUser,
} from '../../auth/authStorage';
import { getDefaultStore } from 'jotai';
import { authUserAtom } from '../../state/appAtoms';
import { collabSessionAtom } from '../../state/collabSession';
import { logError } from '../../state/logging';
import { dismissNotification } from '../../state/notifications';

export interface OAuthConfig { clientId: string; authorizeUrl: string; tokenUrl: string; }

const EXP_KEY = 'bionodulo_oauth_exp';       // access-token expiry (ms epoch)
const REFRESH_SKEW_MS = 60_000;               // refresh a minute before expiry
const REFRESH_RETRY_MS = 30_000;
/** The provider's words for a sign-in that is over (RFC 6749, 5.2). Any other failure says nothing about it. */
const REFUSALS = ['invalid_grant', 'invalid_client', 'unauthorized_client'];
export const SIGNED_OUT_NOTICE_ID = 'cloud:signed-out';

const store = getDefaultStore();
let refreshTimer: ReturnType<typeof setTimeout> | null = null;
let sessionGeneration = 0;
/** The renewal under way, shared by everybody who asks for one meanwhile. */
let renewing: Promise<AccountRenewal> | null = null;

export interface TokenResponse {
  access_token?: string;
  refresh_token?: string;
  id_token?: string;
  expires_in?: number;
  error?: string;
  error_description?: string;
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

interface StoredRenewal { refresh: string | null; expMs: number }

/** What the last sign-in left here to renew itself with, and until when its token holds. */
function storedRenewal(): StoredRenewal {
  try {
    return { refresh: localStorage.getItem(OAUTH_REFRESH_KEY), expMs: Number(localStorage.getItem(EXP_KEY) || 0) };
  } catch {
    return { refresh: null, expMs: 0 };
  }
}

/**
 * Shows the cloud account a sign-in of this app left here, while its token
 * holds: after a start nothing else does until the next renewal. Only the
 * account: a guest's name, and the one the app's own backend gave beside the
 * account, stay out. A token that has run out shows nobody; its renewal says
 * who is there, or that nobody could be asked.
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
    if (tokens.refresh_token) localStorage.setItem(OAUTH_REFRESH_KEY, tokens.refresh_token);
  } catch { /* ignore */ }

  // Identity for display comes from the id_token (openid scope). The opaque
  // access token can't be decoded. A renewal may come without one: the stored
  // account stays, but a guest's name must not stand beside the account's token.
  if (tokens.id_token || before?.kind !== 'account') {
    const claims = decodeJwt(tokens.id_token ?? '');
    const id = claims.sub || 'me';
    const user = { id, name: claims.name || claims.email || id, color: getUserColor(id), kind: 'account' as const };
    setAuthUser(user);
    // Without an id_token the account has no identity of its own and is stored
    // under "me", which two such accounts in one browser would share: the
    // sign-in the app's own backend issued to the guest before must not be
    // carried over to it, or they would share that too.
    if (before && guestToken && claims.sub) setAuthSession({ token: guestToken, user: before });
    store.set(authUserAtom, user);
  } else {
    // After a start the page may not have shown it yet.
    showAccount(before);
  }
  followSignIn(oauth);
  dismissNotification(SIGNED_OUT_NOTICE_ID);
  return true;
}

/** Renews the stored sign-in from here on: before its token runs out, and when a request asks for it. */
function followSignIn(oauth: OAuthConfig): void {
  registerAccountRenewal(() => renew(oauth));
  scheduleRefresh(oauth);
}

/** Runs `work` in one window at a time, where the browser can say so. */
function oneWindowAtATime<T>(work: () => Promise<T>): Promise<T> {
  // An older system webview, and a page that is not a secure context, has no locks.
  const locks = navigator.locks as LockManager | undefined;
  return locks ? locks.request('bionodulo-oauth', work) as Promise<T> : work();
}

/**
 * Renews the token, once for everybody who asks meanwhile. `known` is the
 * sign-in the caller found to need it: one that is newer by the time it is
 * this window's turn was renewed by another window, and is taken over.
 */
function renew(oauth: OAuthConfig, known = storedRenewal()): Promise<AccountRenewal> {
  if (renewing) return renewing;
  const generation = sessionGeneration;
  const mine = oneWindowAtATime(() => renewOnce(oauth, known, generation)).finally(() => {
    if (renewing === mine) renewing = null;
  });
  renewing = mine;
  return mine;
}

async function renewOnce(oauth: OAuthConfig, known: StoredRenewal, generation: number): Promise<AccountRenewal> {
  if (generation !== sessionGeneration) return 'refused';
  const { refresh, expMs } = storedRenewal();
  if (!refresh || refresh !== known.refresh || expMs > known.expMs) return takeOver(oauth);
  let tokens: TokenResponse | null | undefined;
  try {
    tokens = await apiPost<TokenResponse>('/desktop/token', {
      token_url: oauth.tokenUrl,
      client_id: oauth.clientId,
      grant_type: 'refresh_token',
      refresh_token: refresh,
    });
  } catch (error) {
    // The backend passes the provider's refusal on with its status, 400 or 401.
    tokens = (error as { body?: TokenResponse | null } | null)?.body;
  }
  // Signing out must win over a response already in flight, in this window
  // and in another one, and so must what another window renewed meanwhile.
  if (generation !== sessionGeneration) return 'refused';
  if (storedRenewal().refresh !== refresh) return takeOver(oauth);
  if (tokens?.access_token && !tokens.error) {
    applyTokens(oauth, tokens);
    return 'renewed';
  }
  if (REFUSALS.includes(tokens?.error ?? '')) {
    signOutOAuth();
    import('../../features/cloudRuns/accountNotices').then(
      notices => notices.signedOutNotice(), error => logError('desktop.oauth.notice', error),
    );
    return 'refused';
  }
  // Nobody could be asked: the person stays signed in, and is asked for again.
  const account = cloudAccount();
  if (account) showAccount(account);
  queueRefresh(oauth, REFRESH_RETRY_MS);
  return 'unreachable';
}

/** Goes on with the sign-in another window has stored since, or shows that it signed out. */
function takeOver(oauth: OAuthConfig): AccountRenewal {
  if (!storedRenewal().refresh) {
    stopRenewing();
    store.set(authUserAtom, getAuthUser());
    return 'refused';
  }
  const account = cloudAccount();
  if (account) showAccount(account);
  scheduleRefresh(oauth);
  return 'renewed';
}

function queueRefresh(oauth: OAuthConfig, delay: number): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  const known = storedRenewal();
  refreshTimer = setTimeout(() => {
    refreshTimer = null;
    void renew(oauth, known);
  }, delay);
}

/** Schedule a refresh shortly before the access token expires. */
function scheduleRefresh(oauth: OAuthConfig): void {
  queueRefresh(oauth, Math.max(5_000, storedRenewal().expMs - Date.now() - REFRESH_SKEW_MS));
}

/** On boot: if we hold a refresh token, restore the session (refresh if stale). */
export async function initDesktopOAuth(oauth: OAuthConfig): Promise<void> {
  const { refresh, expMs } = storedRenewal();
  if (!refresh) return;
  showStoredAccount();
  followSignIn(oauth);
  // The token can name an earlier end than the provider's answer did.
  if (expMs - Date.now() < REFRESH_SKEW_MS || !getToken()) await renew(oauth);
}

/** Ends the renewals of this window; one on its way comes too late. */
function stopRenewing(): void {
  sessionGeneration += 1;
  renewing = null;
  if (refreshTimer) { clearTimeout(refreshTimer); refreshTimer = null; }
  registerAccountRenewal(null);
}

/**
 * Clear the OAuth session (bearer + refresh token + timer). A person in a
 * session on the app's own backend goes on there as the guest they are to it.
 */
export function signOutOAuth(): void {
  stopRenewing();
  try {
    localStorage.removeItem(OAUTH_REFRESH_KEY);
    localStorage.removeItem(EXP_KEY);
  } catch { /* ignore */ }
  const { status, host } = store.get(collabSessionAtom);
  const own = status !== 'idle' && !host ? ownSession() : null;
  clearToken();
  if (own) setAuthSession(own);
  store.set(authUserAtom, getAuthUser());
}
