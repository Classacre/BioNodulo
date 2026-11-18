import { useCallback, type RefObject } from 'react';
import type { WorkflowYjsBridge } from '../../collab';
import type { Workflow, WorkflowNode } from '../../types';
import { valuesFromUnknownRecord } from '../../utils';

/**
 * Restoring a saved version of the shared workflow: its nodes, edges and
 * groups replace the open workflow's, go to the other participants through
 * the collaboration bridge, and the result is published as the new snapshot.
 */
export function useRestoreVersion({
  workflowRef,
  workflowId,
  bridgeRef,
  updateWorkflow,
  publishSnapshot,
}: {
  workflowRef: RefObject<Workflow>;
  workflowId: string;
  bridgeRef: RefObject<WorkflowYjsBridge | null>;
  updateWorkflow: (next: Workflow) => void;
  publishSnapshot: (workflow: Workflow) => Promise<void>;
}): (versionJson: unknown) => void {
  return useCallback((versionJson: unknown) => {
    if (!versionJson || typeof versionJson !== 'object') return;
    const version = versionJson as Record<string, unknown>;
    const next: Workflow = {
      ...workflowRef.current,
      id: workflowId,
      nodes: valuesFromUnknownRecord<WorkflowNode>(version.nodes),
      edges: valuesFromUnknownRecord<Workflow['edges'][number]>(version.edges),
      groups: valuesFromUnknownRecord<Workflow['groups'][number]>(version.groups),
    };
    const bridge = bridgeRef.current;
    if (bridge) {
      bridge.onNodesChanged(next.nodes);
      bridge.onEdgesChanged(next.edges);
      bridge.onGroupsChanged(next.groups);
    }
    updateWorkflow(next);
    void publishSnapshot(next);
  }, [bridgeRef, publishSnapshot, updateWorkflow, workflowId, workflowRef]);
}
