import { useEffect, useRef, type MutableRefObject } from 'react';
import type * as Y from 'yjs';
import { WorkflowYjsBridge, docToWorkflow, workflowToDoc } from '../../collab';
import type { Workflow } from '../../types';
import { createRemoteFillFit } from '../../utils/cameraPolicy';

export interface UseCollabDocSyncArgs {
  /** The room's document, or null when no room is connected. */
  doc: Y.Doc | null;
  connecting: boolean;
  workflowId: string;
  tabIndex: number;
  /** The open tab's workflow as last rendered. */
  workflowRef: MutableRefObject<Workflow>;
  updateWorkflowRef: MutableRefObject<(index: number, partial: Partial<Workflow>) => void>;
  /** A workflow id whose local content must not seed an empty room (it is being followed into). */
  suppressLocalSeedForWorkflowRef: MutableRefObject<string | null>;
  /** Holds the bound bridge, which carries local edits back to the room. */
  bridgeRef: MutableRefObject<WorkflowYjsBridge | null>;
  /** Frames the canvas. Called once when the room fills a tab that had no nodes. */
  onRemoteFill: () => void;
}

/**
 * Binds the open tab to the collaboration document: adopts what the room
 * already holds (or seeds an empty room from the tab), then mirrors remote
 * changes into the tab.
 */
export function useCollabDocSync({
  doc, connecting, workflowId, tabIndex, workflowRef, updateWorkflowRef, suppressLocalSeedForWorkflowRef, bridgeRef, onRemoteFill,
}: UseCollabDocSyncArgs): void {
  const onRemoteFillRef = useRef(onRemoteFill);
  useEffect(() => { onRemoteFillRef.current = onRemoteFill; }, [onRemoteFill]);

  useEffect(() => {
    if (!doc || connecting) {
      bridgeRef.current?.unbind();
      bridgeRef.current = null;
      return;
    }
    // The room's content usually arrives after the socket opens, through the
    // bridge rather than in the snapshot below, so both paths report to it.
    const fitOnRemoteFill = createRemoteFillFit(
      workflowRef.current.nodes.length === 0,
      () => onRemoteFillRef.current(),
    );
    const yNodes = doc.getMap('nodes');
    const yEdges = doc.getMap('edges');
    const yGroups = doc.getMap('groups');
    const yComments = doc.getMap('comments');
    const remoteHasWorkflow = yNodes.size > 0 || yEdges.size > 0 || yGroups.size > 0 || yComments.size > 0;
    if (remoteHasWorkflow) {
      const remoteWorkflow = docToWorkflow(doc);
      fitOnRemoteFill(workflowRef.current.nodes.length, remoteWorkflow.nodes.length);
      updateWorkflowRef.current(tabIndex, {
        id: workflowId,
        name: remoteWorkflow.name || workflowRef.current.name,
        nodes: remoteWorkflow.nodes,
        edges: remoteWorkflow.edges,
        groups: remoteWorkflow.groups,
        parameters: remoteWorkflow.parameters,
        comments: remoteWorkflow.comments,
      });
    } else if (
      suppressLocalSeedForWorkflowRef.current !== workflowId
      && workflowRef.current.nodes.length > 0
    ) {
      workflowToDoc(workflowRef.current, doc);
    }
    if (suppressLocalSeedForWorkflowRef.current === workflowId) {
      suppressLocalSeedForWorkflowRef.current = null;
    }
    const bridge = new WorkflowYjsBridge(doc, {
      onNodesChange: (nodes) => {
        fitOnRemoteFill(workflowRef.current.nodes.length, nodes.length);
        updateWorkflowRef.current(tabIndex, { nodes });
      },
      onEdgesChange: (edges) => updateWorkflowRef.current(tabIndex, { edges }),
      onGroupsChange: (groups) => updateWorkflowRef.current(tabIndex, { groups }),
      onCommentsChange: (comments) => updateWorkflowRef.current(tabIndex, { comments }),
      getNodes: () => workflowRef.current.nodes,
      getEdges: () => workflowRef.current.edges,
      getGroups: () => workflowRef.current.groups,
      getComments: () => workflowRef.current.comments ?? [],
    });
    bridge.bind();
    bridgeRef.current = bridge;
    return () => {
      bridge.unbind();
      bridgeRef.current = null;
    };
  }, [workflowId, doc, connecting, tabIndex, workflowRef, updateWorkflowRef, suppressLocalSeedForWorkflowRef, bridgeRef]);
}
