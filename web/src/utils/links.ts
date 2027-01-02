/**
 * External site links. Centralised so product copy and deep links stay in
 * sync with the docs site structure.
 */
import { getMcpRuntime } from '../mcp/runtime';
import { toast } from '../components/ui';
import { isDesktop, openExternal as openInSystemBrowser } from '../desktop/host';
import i18n from '../i18n';
export const DOCS_URL = 'https://docs.bionodulo.com';
/** The newcomer's guide on the docs site. */
export const DOCS_GETTING_STARTED_PATH = '/getting-started/introduction';
/** The website's changelog, which lists the GitHub releases. */
export const RELEASE_NOTES_URL = 'https://bionodulo.com/changelog';
/** Where the hosted assistant sends what it is given, on the free plan and on a paid one: a part of the website's privacy page. */
export const AI_PRIVACY_URL = 'https://bionodulo.com/legal/privacy#ai-services';
export const REPORT_ISSUE_URL = 'https://github.com/Classacre/BioNodulo/issues/new';

const openTab = (url: string) => window.open(url, '_blank', 'noopener,noreferrer');

// Inside an MCP host the page cannot open windows itself; the host opens the
// link. The desktop app opens it in the system browser; where the shell does
// not answer this page, a new window is the next best thing: the shell sends
// an http or https one to the system browser too.
function openInBrowser(url: string, failedTitle: () => string): void {
  const runtime = getMcpRuntime();
  if (runtime) void runtime.openLink(url).catch(error => toast.error(failedTitle(), { message: String(error) }));
  else if (isDesktop()) {
    openInSystemBrowser(url)
      .then(opened => { if (!opened) toast.error(failedTitle()); })
      .catch(() => openTab(url));
  } else openTab(url);
}

/** Open a page of another site in the browser. */
export function openExternal(url: string): void {
  openInBrowser(url, () => i18n.t('mcpHost.openLinkFailed'));
}

/** Open a docs.bionodulo.com page (site-relative `path`) in a new tab. */
export function openDocs(path = '/'): void {
  openInBrowser(`${DOCS_URL}${path}`, () => i18n.t('mcpHost.openDocsFailed'));
}
