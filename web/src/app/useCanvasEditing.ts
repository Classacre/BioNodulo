// How the canvas edits the open tab: its changes as undo steps of the tab's
// own history (handed to the tab's room as well), adds from outside the canvas
// (the Nodes panel, the palette, a drop, a pasted file) as one step on the
// level on screen, and the camera each tab was left at.
import { useCallback, useEffect, useMemo, useRef, type RefObject } from 'react';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import type { ActiveWorkflowTarget } from '../features/canvasInput/createNode';
import { useMediaPaste } from '../features/canvasInput/useMediaPaste';
import { useViewportPerTab } from '../features/viewport/useViewportPerTab';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { useSetting } from '../settings/store';
import { collabRoom } from '../state/collabSession';
import type { ObjectInfo, Workflow } from '../types';

export interface CanvasEditingInput {
  /** The storage owner the undo steps belong to. */
  owner: object;
  workflow: OpenWorkflow;
  objectInfo: ObjectInfo;
  /** An edit of the open tab, made from it as last drawn. */
  edit: (partial: Partial<Workflow>) => void;
  canvasRef: RefObject<WorkflowCanvasRef | null>;
}

export function useCanvasEditing({ owner, workflow, objectInfo, edit, canvasRef }: CanvasEditingInput) {
  // The open workflow as last drawn, for work that outlives a render.
  const workflowRef = useRef(workflow);
  useEffect(() => { workflowRef.current = workflow; }, [workflow]);

  // History and pending edits are invalidated before an owner or a document can paint.
  const getViewport = useCallback(() => canvasRef.current?.getViewport(), [canvasRef]);
  const history = useOwnedWorkflowHistory({
    owner,
    documentId: workflow.id,
    workflow,
    getViewport,
    apply: (state) => {
      collabRoom.current?.onNodesChanged(state.nodes);
      collabRoom.current?.onEdgesChanged(state.edges);
      collabRoom.current?.onGroupsChanged(state.groups);
      collabRoom.current?.onParametersChanged(state.parameters);
      edit({ nodes: state.nodes, edges: state.edges, groups: state.groups, parameters: state.parameters });
      if (state.viewport) canvasRef.current?.setViewport(state.viewport);
    },
  });
  const { queuePatch, pushHistory, begin, end, commitPatch } = history;

  const onNodesChange = useCallback((nodes: Workflow['nodes']) => {
    if (!queuePatch({ nodes })) return;
    collabRoom.current?.onNodesChanged(nodes);
    edit({ nodes });
  }, [edit, queuePatch]);
  const onEdgesChange = useCallback((edges: Workflow['edges']) => {
    if (!queuePatch({ edges })) return;
    collabRoom.current?.onEdgesChanged(edges);
    edit({ edges });
  }, [edit, queuePatch]);

  const addTarget = useMemo<ActiveWorkflowTarget>(() => ({ activeWorkflowRef: workflowRef, commitHistoryPatch: commitPatch }), [commitPatch]);
  useMediaPaste({ objectInfo, target: addTarget });

  // The camera each tab was left at, for the canvas to restore when the tab
  // is opened again, also after a reload.
  const viewports = useViewportPerTab();
  const [snapToGrid] = useSetting('bionodulo.snapToGrid');
  const [showMinimap] = useSetting('bionodulo.showMinimap');

  return {
    workflowRef,
    history,
    addTarget,
    /** What the canvas draws and how it hands its edits back. */
    canvasProps: {
      nodes: workflow.nodes,
      edges: workflow.edges,
      objectInfo,
      workflowId: workflow.id,
      workflowName: workflow.name,
      onNodesChange,
      onEdgesChange,
      onPushHistory: pushHistory,
      onBeginHistory: begin,
      onEndHistory: end,
      snapToGrid,
      showMinimap,
      savedViewport: viewports.savedViewport,
      onLeaveWorkflow: viewports.onLeaveWorkflow,
      onViewportChange: viewports.onViewportChange,
    },
  };
}
