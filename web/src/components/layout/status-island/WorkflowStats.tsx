import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { Workflow, WorkflowNode } from '../../../types';
import { nodeCategoryDisplayLabel } from '../../../utils/nodeCategories';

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
  return node.type !== 'note' && node.type !== 'reroute' && node.type !== 'group';
}

function summarise(workflow: Workflow, t: TFunction, categoryFallback: string): WorkflowSummary {
  const nodes = workflow.nodes || [];
  const edges = workflow.edges || [];
  // Frames are nodes of type group; a workflow of an older build may still list groups of its own.
  const frames = nodes.filter(n => n.type === 'group').length;
  const groups = (workflow.groups || []).length + frames;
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

/** The open workflow's shape: node, edge and group counts and its biggest categories. */
export function useWorkflowSummary(workflow: Workflow): WorkflowSummary {
  const { t } = useTranslation();
  return useMemo(() => summarise(workflow, t, t('workflowStats.categoryFallback')), [workflow, t]);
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
