import { useCallback, useRef } from 'react';
import { collabRoom } from '../../state/collabSession';
import type { Workflow, WorkflowNode } from '../../types';
import { valuesFromUnknownRecord } from '../../utils';

/**
 * Restoring a saved version of the shared workflow: its nodes, edges and
 * groups replace the open workflow's and go to the other participants through
 * the open room, which also stores the result as what a later participant
 * starts from.
 */
export function useRestoreVersion(workflow: Workflow, updateWorkflow: (next: Workflow) => void): (versionJson: unknown) => void {
  const latest = useRef({ workflow, updateWorkflow });
  latest.current = { workflow, updateWorkflow };
  return useCallback((versionJson: unknown) => {
    if (!versionJson || typeof versionJson !== 'object') return;
    const version = versionJson as Record<string, unknown>;
    const next: Workflow = {
      ...latest.current.workflow,
      nodes: valuesFromUnknownRecord<WorkflowNode>(version.nodes),
      edges: valuesFromUnknownRecord<Workflow['edges'][number]>(version.edges),
      groups: valuesFromUnknownRecord<Workflow['groups'][number]>(version.groups),
    };
    collabRoom.current?.replaceWorkflow(next);
    latest.current.updateWorkflow(next);
  }, []);
}
