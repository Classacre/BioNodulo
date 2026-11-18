/**
 * External site links. Centralised so product copy and deep links stay in
 * sync with the docs site structure.
 */
import { getMcpRuntime } from '../mcp/runtime';
import { toast } from '../components/ui';
import i18n from '../i18n';
export const DOCS_URL = 'https://docs.bionodulo.com';
/** The newcomer's guide on the docs site. */
export const DOCS_GETTING_STARTED_PATH = '/getting-started/introduction';
/** The website's changelog, which lists the GitHub releases. */
export const RELEASE_NOTES_URL = 'https://bionodulo.com/changelog';
export const REPORT_ISSUE_URL = 'https://github.com/Classacre/BioNodulo/issues/new';

// Inside an MCP host the page cannot open windows itself; the host opens the link.
function openInBrowser(url: string, failedTitle: () => string): void {
  const runtime = getMcpRuntime();
  if (runtime) void runtime.openLink(url).catch(error => toast.error(failedTitle(), { message: String(error) }));
  else window.open(url, '_blank', 'noopener,noreferrer');
}

/** Open a page of another site in the browser. */
export function openExternal(url: string): void {
  openInBrowser(url, () => i18n.t('mcpHost.openLinkFailed'));
}

/** Open a docs.bionodulo.com page (site-relative `path`) in a new tab. */
export function openDocs(path = '/'): void {
  openInBrowser(`${DOCS_URL}${path}`, () => i18n.t('mcpHost.openDocsFailed'));
}
