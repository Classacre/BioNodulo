/**
 * External site links. Centralised so product copy and deep links stay in
 * sync with the docs site structure.
 */
import { getMcpRuntime } from '../mcp/runtime';
import { toast } from '../components/ui';
import i18n from '../i18n';
export const DOCS_URL = 'https://docs.bionodulo.com';

/** Open a docs.bionodulo.com page (site-relative `path`) in a new tab. */
export function openDocs(path = '/'): void {
  const runtime = getMcpRuntime();
  if (runtime) void runtime.openLink(`${DOCS_URL}${path}`).catch(error => toast.error(i18n.t('mcpHost.openDocsFailed'), { message: String(error) }));
  else window.open(`${DOCS_URL}${path}`, '_blank', 'noopener,noreferrer');
}
