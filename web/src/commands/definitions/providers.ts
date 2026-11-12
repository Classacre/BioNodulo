import type { TFunction } from 'i18next';
import { COMMAND_GROUP_LABELS, COMMAND_GROUPS } from '../../state/commandPalette';
import { getNodeIndex, type NodeIndex } from '../../features/nodeSearch/nodeIndex';
import { searchNodes, type NodeMatch } from '../../features/nodeSearch/searchNodes';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { readNodeUsageCounts } from '../../utils/nodeSearch';
import type { PaletteProvider, PaletteRow } from '../paletteProviders';

// Enough to scroll through, few enough that commands below stay in reach.
const MAX_NODE_ROWS = 20;
const MAX_RECENT_ROWS = 12;

type NodeRow = Pick<NodeMatch, 'meta'> & Partial<Pick<NodeMatch, 'stage'>>;

/**
 * The node matches for a palette query. A row reads "Add Sleep" ("Agregar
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

/**
 * "Add <node>" rows. There are far more node types than commands, so they are
 * searched (with the node library's ranking) instead of listed: nothing until
 * the user types, then the best matches only.
 */
export const ADD_NODE_PROVIDER: PaletteProvider = {
  id: 'addNode',
  groupKey: 'nodePalette.addNode',
  search(query, ctx, t) {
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
  },
};

/** "Open recent" rows, listed with the workflow commands. */
export const RECENT_WORKFLOWS_PROVIDER: PaletteProvider = {
  id: 'recentWorkflows',
  groupKey: COMMAND_GROUP_LABELS.Workflow,
  search(query, ctx, t) {
    const needle = query.toLowerCase();
    const group = `${COMMAND_GROUPS.Workflow} ${t(COMMAND_GROUP_LABELS.Workflow)}`;
    const rows: PaletteRow[] = [];
    for (const entry of ctx.services.recentWorkflows().slice(0, MAX_RECENT_ROWS)) {
      const label = t('commandPalette.openRecentWorkflow', { name: entry.name });
      const description = entry.filename || t('commandPalette.recentWorkflowFallback');
      if (needle && !`${label} ${description} ${group}`.toLowerCase().includes(needle)) continue;
      rows.push({
        id: `recent.${entry.id}`,
        label,
        description,
        run: () => ctx.services.openRecentWorkflow(entry),
      });
    }
    return rows;
  },
};
