import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { nodeMeta } from '../../components/canvas/model/toGraphNode';
import { toast } from '../../state/notifications';
import type { ObjectInfo, WorkflowNode } from '../../types';
import { withParams } from '../../utils/ownFile';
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
  objectInfo: ObjectInfo,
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
      const given = Object.fromEntries(changes.flatMap(({ key, values }) => (values.has(node.id) ? [[key, values.get(node.id)]] : [])));
      return { ...node, params: withParams(nodeMeta(node, objectInfo), node.params, given) };
    }));
    toast.success(t('paramBulk.appliedTitle'), {
      message: t('paramBulk.appliedMessage', {
        params: t('paramBulk.appliedParamCount', { count: changes.length }),
        nodes: t('paramBulk.appliedNodeCount', { count: changed.size }),
      }),
    });
  }, [commit, levelNodes, nodeIds, objectInfo, t]);

  return { nodes, apply };
}
