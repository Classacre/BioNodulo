import { COMMAND_GROUP_LABELS, COMMAND_GROUPS } from '../../state/commandPalette';
import { getNodeIndex } from '../../features/nodeSearch/nodeIndex';
import { searchNodes } from '../../features/nodeSearch/searchNodes';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { readNodeUsageCounts } from '../../utils/nodeSearch';
import type { PaletteProvider, PaletteRow } from '../paletteProviders';

// Enough to scroll through, few enough that commands below stay in reach.
const MAX_NODE_ROWS = 20;
const MAX_RECENT_ROWS = 12;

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
    return searchNodes(index, query, { limit: MAX_NODE_ROWS, usage: readNodeUsageCounts() })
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
