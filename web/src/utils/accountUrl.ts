/**
 * Where the account/dashboard site lives.
 *
 * Every deep link in the account menu is built from this. The configuration
 * names the website only where the editor asks it for the account: in the
 * desktop app and one opened on its own computer (bionodulo.com, or the one
 * `BIONODULO_ACCOUNT_URL` names). The hosted editor, and an app opened under
 * another name, are told none. The links are there all the same, so without a
 * configured address one is derived.
 */

/** Where the dashboard actually is when nothing better can be worked out. */
const PRODUCTION_SITE = 'https://bionodulo.com';

/** The editor is served from `cloud.<domain>`; the dashboard is on the apex. */
const EDITOR_HOST_LABEL = 'cloud.';

export function resolveAccountUrl(
  configured: string | null | undefined,
  origin: string,
): string {
  const explicit = (configured ?? '').trim().replace(/\/+$/, '');
  if (explicit) return explicit;

  try {
    const url = new URL(origin);
    if (url.hostname.startsWith(EDITOR_HOST_LABEL)) {
      url.hostname = url.hostname.slice(EDITOR_HOST_LABEL.length);
      // Keeps the scheme and port, so a non-production split still resolves.
      return url.origin;
    }
  } catch {
    // Not a URL (the desktop app's origin, mainly). Fall through.
  }

  // Desktop, local dev and preview deployments all host no dashboard of their
  // own, so production is the only address that answers.
  return PRODUCTION_SITE;
}

/** Convenience for components: resolves against the current browser origin. */
export function accountUrlFrom(configured: string | null | undefined): string {
  const origin =
    typeof window !== 'undefined' && window.location ? window.location.origin : '';
  return resolveAccountUrl(configured, origin);
}
