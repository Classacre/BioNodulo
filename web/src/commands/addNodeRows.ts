// The palette's "Add <node>" rows. They come with the node search
// (features/nodeSearch/nodeSearches.ts), which loads on first use; the provider
// that lists them is registered at start (definitions/providers.ts).
import type { TFunction } from 'i18next';
import '../i18n/locales/en-surfaces/nodePalette';
import { getNodeIndex, type NodeIndex } from '../features/nodeSearch/nodeIndex';
import { searchNodes, type NodeMatch } from '../features/nodeSearch/searchNodes';
import { nodeCategoryDisplayLabel } from '../utils/nodeCategories';
import { readNodeUsageCounts } from '../utils/nodeSearch';
import type { CommandContext } from './context';
import type { PaletteRow } from './paletteProviders';

// Enough to scroll through, few enough that commands below stay in reach.
const MAX_NODE_ROWS = 20;

type NodeRow = Pick<NodeMatch, 'meta'> & Partial<Pick<NodeMatch, 'stage'>>;

/**
 * The node matches for a palette query. A row reads "Add Sleep" ("Añadir
 * Sleep"), so a query that starts with that verb is also searched without it;
 * a node whose own name starts with the verb is still found by the whole
 * query. The verb alone, or the group name, goes on to list the catalogue.
 */
function nodeMatches(index: NodeIndex, query: string, t: TFunction): NodeRow[] {
  const needle = query.trim().toLowerCase();
  const verb = t('nodePalette.addNodeTitle', { name: '' }).trim().toLowerCase();
  const options = { limit: MAX_NODE_ROWS, usage: readNodeUsageCounts() };
  const whole = searchNodes(index, query, options);
  const withoutListed = <T extends NodeRow>(rows: T[], listed: readonly NodeRow[]): T[] => {
    const ids = new Set(listed.map(row => row.meta.id));
    return rows.filter(row => !ids.has(row.meta.id));
  };
  if (needle === verb || needle === t('nodePalette.addNode').trim().toLowerCase()) {
    const catalogue = index.nodes.slice(0, MAX_NODE_ROWS).map(({ meta }): NodeRow => ({ meta }));
    return [...whole, ...withoutListed(catalogue, whole)].slice(0, MAX_NODE_ROWS);
  }
  const rest = verb && needle.startsWith(`${verb} `) ? needle.slice(verb.length + 1).trim() : '';
  if (!rest) return whole;
  const byVerb = searchNodes(index, rest, options);
  // Both lists are in rank order; a stable sort by stage interleaves them.
  return [...byVerb, ...withoutListed(whole, byVerb)]
    .sort((a, b) => a.stage - b.stage).slice(0, MAX_NODE_ROWS);
}

/** The rows for a query, best match first. */
export function addNodeRows(query: string, ctx: CommandContext, t: TFunction): PaletteRow[] {
  if (!query) return [];
  const otherCategory = t('nodePalette.otherCategory');
  const index = getNodeIndex(ctx.services.nodeCatalog());
  return nodeMatches(index, query, t)
    .map(({ meta, stage }) => ({
      id: `addNode.${meta.id}`,
      label: t('nodePalette.addNodeTitle', { name: meta.display_name }),
      description: meta.description || nodeCategoryDisplayLabel(meta.category, t, otherCategory),
      stage,
      run: () => ctx.services.addNode(meta),
    }));
}
