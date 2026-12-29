// How a request to the website's API says who sends it. There is one answer for
// the whole page, decided by where the editor runs:
//   - cookie: the hosted editor, which the website serves itself. The browser
//     sends the website's session cookie; the page adds nothing.
//   - bearer: the desktop app, on another origin. The page sends the account's
//     short-lived token (a Clerk session token or an OAuth access token, both
//     kept by auth/authStorage) and no cookie, and asks for a new token once
//     when the website answers 401. Only an account has one: for a guest, or
//     with nobody signed in, no request leaves (api/website.ts).
//   - none: inside an MCP host, which relays every request and signs it
//     itself. The page holds no account credential.
import { accountToken } from '../auth/authStorage';
import { getMcpRuntime } from '../mcp/runtime';

export type CloudSessionKind = 'cookie' | 'bearer' | 'none';

export interface CloudSession {
  kind: CloudSessionKind;
  /** The headers that carry the credential the page sends; empty when it sends none. */
  authHeader(): Promise<Record<string, string>>;
}

const SAME_ORIGIN_API_BASE = '/api';

let accountApiBase: string | null = null;

/**
 * The website API of the account the desktop app is signed in to, or null for
 * the hosted editor, which the website serves on its own origin.
 */
export function configureWebsiteApi(baseUrl: string | null): void {
  accountApiBase = baseUrl ? baseUrl.replace(/\/+$/, '') : null;
}

/** Where website API requests go. */
export function websiteApiBase(): string {
  return accountApiBase ?? SAME_ORIGIN_API_BASE;
}

const noCredential = async (): Promise<Record<string, string>> => ({});

const COOKIE_SESSION: CloudSession = { kind: 'cookie', authHeader: noCredential };
const HOST_SESSION: CloudSession = { kind: 'none', authHeader: noCredential };
const BEARER_SESSION: CloudSession = {
  kind: 'bearer',
  async authHeader(): Promise<Record<string, string>> {
    const token = accountToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  },
};

export function getCloudSession(): CloudSession {
  if (getMcpRuntime()) return HOST_SESSION;
  return accountApiBase ? BEARER_SESSION : COOKIE_SESSION;
}
