import { nodeSearches } from '../../features/nodeSearch/searchesOnFirstUse';
import { COMMAND_GROUP_LABELS, COMMAND_GROUPS } from '../../state/commandPalette';
import type { PaletteProvider, PaletteRow } from '../paletteProviders';

const MAX_RECENT_ROWS = 12;

/**
 * "Add <node>" rows. There are far more node types than commands, so they are
 * searched (with the node library's ranking) instead of listed: nothing until
 * the user types, then the best matches only. The search comes in one part
 * with the palette's body, so it is there whenever the palette asks.
 */
export const ADD_NODE_PROVIDER: PaletteProvider = {
  id: 'addNode',
  groupKey: 'nodePalette.addNode',
  search: (query, ctx, t) => nodeSearches()?.addNodeRows(query, ctx, t) ?? [],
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
