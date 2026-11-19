import type { PaletteProvider } from './paletteProviders';

export const SNIPPET_PROVIDER_ID = 'snippets';

/**
 * The saved snippets as palette rows under "Snippets". Insert snippet opens
 * the palette with these rows only; choosing one inserts it at the pointer.
 */
export const SNIPPET_PROVIDER: PaletteProvider = {
  id: SNIPPET_PROVIDER_ID,
  groupKey: 'snippets.group',
  placeholderKey: 'snippets.searchPlaceholder',
  emptyKey: 'snippets.noMatch',
  search(query, ctx, t) {
    const needle = query.trim().toLowerCase();
    const group = t('snippets.group').toLowerCase();
    return ctx.services.listSnippets()
      .filter(snippet => !needle || `${snippet.name} ${snippet.description ?? ''} ${group}`.toLowerCase().includes(needle))
      .map(snippet => ({
        id: snippet.id,
        label: snippet.name,
        description: snippet.description || t('snippets.nodeCount', { count: snippet.nodes.length }),
        run: () => ctx.services.insertSnippet(snippet.id),
      }));
  },
};
