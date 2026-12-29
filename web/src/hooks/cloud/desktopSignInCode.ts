// The parts of the browser sign-in that only a sign-in needs (PKCE, the
// redirect address, the exchange of the code), apart from desktopOAuth.ts,
// which every start of the editor loads.
import { apiPost } from '../../api/client';
import type { OAuthConfig, TokenResponse } from './desktopOAuth';

export const OAUTH_SCOPES = 'openid profile email offline_access user:org:read';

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
