// What the editor does inside the desktop app, and only there: this module is
// loaded once the shell is known to be there, so the browser editor never
// fetches it.
import type { TFunction } from 'i18next';
import { offerUpdateOnStartup } from '../utils/appUpdate';
import { openExternal } from '../utils/links';
import { startDeepLinkJoin } from './deepLinkJoin';

const EXTERNAL_SCHEMES = new Set(['http:', 'https:', 'mailto:']);

/**
 * The shell keeps its window on the editor: it drops a plain link to another
 * site, and hands the system browser only http and https links that ask for a
 * new window. So every link to another site goes to the system browser
 * through the shell. A handler that already took the click (preventDefault)
 * keeps it.
 */
export function routeExternalLinks(): () => void {
  const onClick = (event: MouseEvent) => {
    if (event.defaultPrevented || event.button !== 0) return;
    const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null;
    if (!(anchor instanceof HTMLAnchorElement) || anchor.hasAttribute('download')) return;
    let url: URL;
    try {
      url = new URL(anchor.href, window.location.href);
    } catch {
      return;
    }
    if (!EXTERNAL_SCHEMES.has(url.protocol) || url.origin === window.location.origin) return;
    event.preventDefault();
    openExternal(url.href);
  };
  // Bubbling, so React's handlers on the root run first and can take the click.
  document.addEventListener('click', onClick);
  return () => document.removeEventListener('click', onClick);
}

/** Starts the desktop app's part of the editor. Returns the stop. */
export function startDesktopSession(t: TFunction): () => void {
  void offerUpdateOnStartup(t);
  const stopJoin = startDeepLinkJoin();
  const stopLinks = routeExternalLinks();
  return () => {
    stopJoin();
    stopLinks();
  };
}
