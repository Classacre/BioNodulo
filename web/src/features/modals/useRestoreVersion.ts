import { useCallback, useRef } from 'react';
import i18n from '../../i18n';
import { noteForeignContent } from '../runs/foreignContent';
import { framesFromLegacyGroups } from '../workflow/legacyGroups';
import { noteDroppedLinks } from '../workflow/openWorkflow';
import { collabRoom } from '../../state/collabSession';
import { toast } from '../../state/notifications';
import type { Workflow, WorkflowNode } from '../../types';
import { valuesFromUnknownRecord } from '../../utils';
import { withReadableLinks } from '../../utils/workflowEdges';
import '../../i18n/locales/en-surfaces/collab';

/**
 * Restoring a saved version of the shared workflow: its nodes and edges (and
 * the frames of a version an older editor kept as groups) replace the open
 * workflow's and go to the other participants through the open room, which
 * also stores the result as what a later participant starts from. Anyone in
 * the room may have made the version, so a queue mode does not run it before
 * this person presses Run. A viewer, who may not change the room, cannot
 * restore one. Links the editor cannot use are left out of it, and the person
 * is told how many.
 */
export function useRestoreVersion(workflow: Workflow, updateWorkflow: (next: Workflow) => void): (versionJson: unknown) => void {
  const latest = useRef({ workflow, updateWorkflow });
  latest.current = { workflow, updateWorkflow };
  return useCallback((versionJson: unknown) => {
    if (!versionJson || typeof versionJson !== 'object') return;
    if (collabRoom.current && !collabRoom.current.canWrite()) {
      toast.warning(i18n.t('collab.versionHistoryRestoreViewer'));
      return;
    }
    const version = versionJson as Record<string, unknown>;
    const { nodes, edges } = framesFromLegacyGroups({
      ...version,
      nodes: valuesFromUnknownRecord<WorkflowNode>(version.nodes),
      edges: valuesFromUnknownRecord<Workflow['edges'][number]>(version.edges),
    });
    const { workflow: next, dropped } = withReadableLinks({ ...latest.current.workflow, nodes, edges });
    noteForeignContent(latest.current.workflow, next);
    collabRoom.current?.replaceWorkflow(next);
    latest.current.updateWorkflow(next);
    noteDroppedLinks(next.id ?? '', next.name, dropped);
  }, []);
}
