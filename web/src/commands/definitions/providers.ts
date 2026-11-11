import { COMMAND_GROUP_LABELS, COMMAND_GROUPS } from '../../state/commandPalette';
import type { ObjectInfo } from '../../types';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { createNodeSearchIndex, searchNodes, type NodeSearchIndex } from '../../utils/nodeSearch';
import type { PaletteProvider, PaletteRow } from '../paletteProviders';

const MAX_NODE_ROWS = 100;
const MAX_RECENT_ROWS = 12;

let indexedCatalog: ObjectInfo | null = null;
let nodeIndex: NodeSearchIndex | null = null;

// Indexing walks every node type, so the index is kept until the catalog changes.
function nodeSearchIndex(catalog: ObjectInfo): NodeSearchIndex {
  if (!nodeIndex || catalog !== indexedCatalog) {
    nodeIndex = createNodeSearchIndex(catalog);
    indexedCatalog = catalog;
  }
  return nodeIndex;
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
    return searchNodes(nodeSearchIndex(ctx.services.nodeCatalog()), query)
      .slice(0, MAX_NODE_ROWS)
      .map(({ meta }) => ({
        id: `addNode.${meta.id}`,
        label: t('nodePalette.addNodeTitle', { name: meta.display_name }),
        description: meta.description || nodeCategoryDisplayLabel(meta.category, t, otherCategory),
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
