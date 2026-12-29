// Desktop / locally-run app sign-in via OAuth 2.0 Authorization Code + PKCE.
//
// The local app runs on http://127.0.0.1:PORT where Clerk's SDK won't load
// (domain-locked). So it authenticates as a public OAuth client (RFC 8252):
// open the system browser to Clerk's /oauth/authorize with a PKCE challenge;
// after sign-in + consent Clerk redirects to the app's loopback callback with an
// authorization code; the local backend captures it; we poll for it, then
// exchange it (with the PKCE verifier) for access + refresh tokens via the
// backend proxy. Tokens are stored + auto-refreshed by desktopOAuth.ts.
//
// One sign-in at a time, for the whole page: it outlives the Account panel
// that started it (the person signs in in another window), and a new one
// replaces it, so a code is never exchanged with another sign-in's verifier.
import { useSyncExternalStore } from 'react';
import { useAtomValue } from 'jotai';
import { cloudConfigAtom } from '../../state/appAtoms';
import { apiGet } from '../../api/client';
import { logError } from '../../state/logging';
import { openExternal } from '../../utils/links';
import { applyTokens, type OAuthConfig } from './desktopOAuth';
import { genState, genVerifier, challengeFor, redirectUri, exchangeCode, OAUTH_SCOPES } from './desktopSignInCode';

const POLL_MS = 1500;
const TIMEOUT_MS = 5 * 60_000;

interface SignIn {
  timer: ReturnType<typeof setInterval> | null;
  deadline: number;
  /** A poll is waiting for its answer; the interval skips its turn. */
  polling: boolean;
}

let current: SignIn | null = null;
const listeners = new Set<() => void>();

function setCurrent(next: SignIn | null): void {
  if (current?.timer) clearInterval(current.timer);
  current = next;
  listeners.forEach(listener => listener());
}

/** Stops the sign-in under way, if any. */
export function cancelBrowserSignIn(): void {
  if (current) setCurrent(null);
}

/** Opens the system browser on the sign-in page and waits for its code; replaces a sign-in under way. */
export async function startBrowserSignIn(cfg: OAuthConfig): Promise<void> {
  const signIn: SignIn = { timer: null, deadline: Date.now() + TIMEOUT_MS, polling: false };
  setCurrent(signIn);
  const state = genState();
  const verifier = genVerifier();
  let challenge: string;
  try {
    challenge = await challengeFor(verifier);
  } catch (err) {
    if (current === signIn) cancelBrowserSignIn();
    throw err;
  }
  if (current !== signIn) return;
  const authorize = new URL(cfg.authorizeUrl);
  authorize.searchParams.set('response_type', 'code');
  authorize.searchParams.set('client_id', cfg.clientId);
  authorize.searchParams.set('redirect_uri', redirectUri());
  authorize.searchParams.set('scope', OAUTH_SCOPES);
  authorize.searchParams.set('state', state);
  authorize.searchParams.set('code_challenge', challenge);
  authorize.searchParams.set('code_challenge_method', 'S256');
  // Clerk's own pages, where its SDK works.
  openExternal(authorize.toString());

  signIn.timer = setInterval(async () => {
    if (current !== signIn || signIn.polling) return;
    if (Date.now() > signIn.deadline) { cancelBrowserSignIn(); return; }
    signIn.polling = true;
    try {
      const res = await apiGet<{ code: string | null; error: string | null }>(
        `/desktop/session?state=${state}`, { anonymous: true });
      if (current !== signIn) return;
      if (res.error) { logError('desktop.oauth', new Error(res.error)); cancelBrowserSignIn(); return; }
      if (res.code) {
        cancelBrowserSignIn();
        const tokens = await exchangeCode(cfg, res.code, verifier);
        if (!applyTokens(cfg, tokens)) {
          logError('desktop.oauth.exchange', new Error(tokens.error || 'no access_token'));
        }
      }
    } catch (err) {
      logError('desktop.oauth.poll', err);
    } finally {
      signIn.polling = false;
    }
  }, POLL_MS);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const isPending = () => current !== null;

export interface UseDesktopAuthResult {
  pending: boolean;
  /** Whether the local instance is configured for OAuth sign-in. */
  available: boolean;
  signInViaBrowser: () => void;
  cancel: () => void;
}

export function useDesktopAuth(): UseDesktopAuthResult {
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const oauth = cloudConfig?.oauth ?? null;
  const pending = useSyncExternalStore(subscribe, isPending, isPending);
  const signInViaBrowser = () => {
    if (!oauth?.clientId || !oauth.authorizeUrl || !oauth.tokenUrl) return;
    startBrowserSignIn(oauth).catch(err => logError('desktop.oauth', err));
  };
  return { pending, available: Boolean(oauth?.clientId), signInViaBrowser, cancel: cancelBrowserSignIn };
}
