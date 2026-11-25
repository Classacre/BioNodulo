import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { navStackFor, subgraphNavAtom } from '../../../state/subgraphNav';
import type { Workflow, WorkflowNode } from '../../../types';
import { isDrawingOnly } from '../../../utils/drawingOnly';
import { nodeCategoryDisplayLabel } from '../../../utils/nodeCategories';
import { resolveLevel } from '../../../utils/subgraphView';

interface CategoryBucket { label: string; count: number }

export interface WorkflowSummary {
  nodes: number;
  edges: number;
  groups: number;
  /** The four biggest categories, biggest first. */
  categories: CategoryBucket[];
}

// Notes, reroutes and frames are visual-only — exclude them from the headline
// count so adding a sticky note or a frame doesn't bump the "node" number the user reads.
function isCountedNode(node: WorkflowNode): boolean {
  return !isDrawingOnly(node);
}

function summarise(workflow: Workflow, path: string[], t: TFunction, categoryFallback: string): WorkflowSummary {
  // The level the canvas shows: inside a subgraph, its own nodes and links (a
  // path that no longer resolves falls back to its deepest level that does, as
  // the canvas does).
  let level = null;
  for (let depth = path.length; depth > 0 && !level; depth -= 1) {
    level = resolveLevel(workflow.nodes || [], workflow.edges || [], path.slice(0, depth));
  }
  const nodes = level?.nodes ?? workflow.nodes ?? [];
  const edges = level?.edges ?? workflow.edges ?? [];
  // Frames are nodes of type group; a workflow of an older build may still list groups of its own.
  const frames = nodes.filter(n => n.type === 'group').length;
  const groups = (level ? 0 : (workflow.groups || []).length) + frames;
  const byCategory = new Map<string, number>();
  for (const node of nodes) {
    if (!isCountedNode(node)) continue;
    const label = nodeCategoryDisplayLabel(node.node_info?.category, t, categoryFallback);
    byCategory.set(label, (byCategory.get(label) ?? 0) + 1);
  }
  const categories = Array.from(byCategory.entries())
    .map(([label, count]) => ({ label, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 4);
  const realNodeCount = nodes.filter(isCountedNode).length;
  return { nodes: realNodeCount, edges: edges.length, groups, categories };
}

/**
 * The shape of the level of the open workflow the canvas shows (inside a
 * subgraph, that subgraph): node, edge and group counts and its biggest
 * categories. The pill and the panel both read it, so they agree.
 */
export function useWorkflowSummary(workflow: Workflow): WorkflowSummary {
  const { t } = useTranslation();
  const nav = useAtomValue(subgraphNavAtom);
  const path = useMemo(() => navStackFor(nav, workflow.id ?? null).map(level => level.nodeId), [nav, workflow.id]);
  return useMemo(() => summarise(workflow, path, t, t('workflowStats.categoryFallback')), [workflow, path, t]);
}

export function WorkflowStats({ stats }: { stats: WorkflowSummary }) {
  const { t } = useTranslation();
  if (stats.nodes === 0) return null;
  return (
    <>
      <div className="workflow-stats-row">
        <span className="workflow-stats-count">{stats.nodes}</span>
        <span className="workflow-stats-label">{t('workflowStats.nodesLabel')}</span>
        <span className="workflow-stats-count">{stats.edges}</span>
        <span className="workflow-stats-label">{t('workflowStats.edgesLabel')}</span>
        {stats.groups > 0 && (
          <>
            <span className="workflow-stats-count">{stats.groups}</span>
            <span className="workflow-stats-label">{t('workflowStats.groupsLabel')}</span>
          </>
        )}
      </div>
      {stats.categories.length > 0 && (
        <div className="workflow-stats-categories">
          {stats.categories.map(bucket => (
            <span key={bucket.label} className="workflow-stats-cat">
              <span className="workflow-stats-cat-label">{bucket.label}</span>
              <span className="workflow-stats-cat-count">{bucket.count}</span>
            </span>
          ))}
        </div>
      )}
    </>
  );
}
