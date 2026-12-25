import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { toast } from '../../state/notifications';
import type { WorkflowNode } from '../../types';
import '../../i18n/locales/en-surfaces/paramBulk';

/** The new value of one parameter for each node that gets one, by node id; undefined leaves it unset there. */
export interface BulkParamChange {
  key: string;
  values: ReadonlyMap<string, unknown>;
}

/**
 * The nodes the bulk parameter dialog edits, among those of the open level,
 * and how its changes land: each changed parameter is set on the nodes the
 * change has a value for, and the level's nodes are handed back in one update.
 */
export function useBulkParamApply(
  levelNodes: readonly WorkflowNode[],
  nodeIds: readonly string[],
  commit: (nodes: WorkflowNode[]) => void,
): { nodes: WorkflowNode[]; apply: (changes: BulkParamChange[]) => void } {
  const { t } = useTranslation();
  const nodes = useMemo(() => {
    const ids = new Set(nodeIds);
    return levelNodes.filter(node => ids.has(node.id));
  }, [levelNodes, nodeIds]);

  const apply = useCallback((changes: BulkParamChange[]) => {
    if (changes.length === 0) return;
    const selected = new Set(nodeIds);
    const changed = new Set(changes.flatMap(({ values }) => [...values.keys()]).filter(id => selected.has(id)));
    commit(levelNodes.map(node => {
      if (!changed.has(node.id)) return node;
      const nextParams = { ...node.params };
      for (const { key, values } of changes) {
        if (values.has(node.id)) nextParams[key] = values.get(node.id);
      }
      return { ...node, params: nextParams };
    }));
    toast.success(t('paramBulk.appliedTitle'), {
      message: t('paramBulk.appliedMessage', {
        params: t('paramBulk.appliedParamCount', { count: changes.length }),
        nodes: t('paramBulk.appliedNodeCount', { count: changed.size }),
      }),
    });
  }, [commit, levelNodes, nodeIds, t]);

  return { nodes, apply };
}
