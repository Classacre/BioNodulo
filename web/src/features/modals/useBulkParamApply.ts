import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { toast } from '../../state/notifications';
import type { Workflow, WorkflowNode } from '../../types';
import '../../i18n/locales/en-surfaces/paramBulk';

export interface BulkParamChange {
  key: string;
  value: unknown;
}

/**
 * The nodes the bulk parameter dialog edits, and how its changes land: each
 * changed parameter is set on every one of those nodes that has it, in one
 * workflow update.
 */
export function useBulkParamApply(
  workflow: Workflow,
  nodeIds: readonly string[],
  updateWorkflow: (next: Workflow) => void,
): { nodes: WorkflowNode[]; apply: (changes: BulkParamChange[]) => void } {
  const { t } = useTranslation();
  const nodes = useMemo(() => {
    const ids = new Set(nodeIds);
    return workflow.nodes.filter(node => ids.has(node.id));
  }, [workflow.nodes, nodeIds]);

  const apply = useCallback((changes: BulkParamChange[]) => {
    if (changes.length === 0) return;
    const ids = new Set(nodeIds);
    const nextNodes = workflow.nodes.map(node => {
      if (!ids.has(node.id)) return node;
      const nextParams = { ...node.params };
      for (const { key, value } of changes) {
        if (!Object.prototype.hasOwnProperty.call(nextParams, key)) continue;
        nextParams[key] = value;
      }
      return { ...node, params: nextParams };
    });
    updateWorkflow({ ...workflow, nodes: nextNodes });
    toast.success(t('paramBulk.appliedTitle'), {
      message: t('paramBulk.appliedMessage', {
        params: t('paramBulk.appliedParamCount', { count: changes.length }),
        nodes: t('paramBulk.appliedNodeCount', { count: nodes.length }),
      }),
    });
  }, [nodeIds, nodes.length, t, updateWorkflow, workflow]);

  return { nodes, apply };
}
