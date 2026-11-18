// The node changes React Flow reports back: a drag (with alignment helper
// lines) and an arrow-key nudge each end in one history step that folds the
// live positions back into the workflow.
import { useCallback, useEffect, useRef, useState, type Dispatch, type RefObject, type SetStateAction } from 'react';
import {
  applyNodeChanges, useReactFlow, useStoreApi, type Node as RFNode, type NodeChange, type NodePositionChange,
} from '@xyflow/react';
import { cachePanelPositions } from '../../../state/subgraphNav';
import { IO_INPUTS_TYPE, IO_OUTPUTS_TYPE, viewPrefix } from '../../../utils/subgraphView';
import { getHelperLines } from '../helperLineCalc';
import type { SubgraphView } from './useSubgraphView';

// An arrow-key nudge moves a node 5 px per press; a burst of presses is saved
// as one step once the keys go quiet.
const NUDGE_COMMIT_DELAY_MS = 250;

export interface HelperLineState {
  horizontal?: number;
  vertical?: number;
}

interface NodeChangesInput {
  view: SubgraphView;
  workflowId?: string;
  snapToGrid: boolean;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  /** Set while React Flow owns the positions; the reconcile waits for the drop. */
  isDraggingRef: RefObject<boolean>;
  /** A drag ended without moving anything, so it committed nothing. */
  onDragEndUnmoved: () => void;
  onPushHistory: () => void;
}

export function useNodeChanges({
  view, workflowId, snapToGrid, setRfNodes, isDraggingRef, onDragEndUnmoved, onPushHistory,
}: NodeChangesInput) {
  const rf = useReactFlow();
  const store = useStoreApi();
  const { refs, emitNodes } = view;

  // Fold React Flow's live positions (after a drag or an arrow-key nudge) back
  // into the workflow as one history step. React Flow reports a grouped
  // child's position RELATIVE to its parent, so the parent's (absolute,
  // top-level) position is added back to store absolutes. Nothing is emitted
  // when nothing moved.
  const commitLivePositions = useCallback((): boolean => {
    const rfById = new Map(rf.getNodes().map(n => [n.id, n]));
    const levelPath = refs.path.current;
    // IO panel positions are canvas state, not document state: cache them per
    // nav level instead of writing them into the workflow.
    if (workflowId && levelPath.length > 0) {
      const prefix = viewPrefix(levelPath);
      const inputsPanel = rfById.get(`${prefix}${IO_INPUTS_TYPE}`);
      const outputsPanel = rfById.get(`${prefix}${IO_OUTPUTS_TYPE}`);
      cachePanelPositions(workflowId, levelPath, {
        ...(inputsPanel ? { inputs: [Math.round(inputsPanel.position.x), Math.round(inputsPanel.position.y)] as [number, number] } : {}),
        ...(outputsPanel ? { outputs: [Math.round(outputsPanel.position.x), Math.round(outputsPanel.position.y)] as [number, number] } : {}),
      });
    }
    let moved = false;
    const updated = refs.nodes.current.map(wn => {
      const rfn = rfById.get(wn.id);
      if (!rfn) return wn;
      let ax = rfn.position.x;
      let ay = rfn.position.y;
      if (wn.parentId && rfById.has(wn.parentId)) {
        const parent = rfById.get(wn.parentId)!;
        ax += parent.position.x;
        ay += parent.position.y;
      }
      if (wn.position[0] === ax && wn.position[1] === ay) return wn;
      moved = true;
      return { ...wn, position: [ax, ay] as [number, number] };
    });
    if (!moved) return false;
    emitNodes(updated);
    onPushHistory();
    return true;
  }, [rf, refs, emitNodes, onPushHistory, workflowId]);
  const commitLivePositionsRef = useRef(commitLivePositions);
  commitLivePositionsRef.current = commitLivePositions;

  // Arrow keys move the selected nodes without a drag, so no drag stop ever
  // commits them; they are saved once the presses stop.
  const nudgeTimerRef = useRef<number | null>(null);
  const cancelNudgeCommit = useCallback(() => {
    if (nudgeTimerRef.current !== null) {
      window.clearTimeout(nudgeTimerRef.current);
      nudgeTimerRef.current = null;
    }
  }, []);
  useEffect(() => cancelNudgeCommit, [cancelNudgeCommit]);

  const [helperLines, setHelperLines] = useState<HelperLineState>({});
  const onNodesChange = useCallback((changes: NodeChange[]) => {
    // Alignment helper lines: when a single node is being dragged (and grid-snap
    // is off), snap its position to the nearest other-node edge/center and show
    // the guide line. Grid-snap and helper-lines are mutually exclusive. Only
    // touch helperLines state when a single node is actively dragging, so the
    // guide layer doesn't churn on every pan/dimension/select change.
    const dragChanges = changes.filter(c => c.type === 'position' && c.dragging && c.position);
    if (!snapToGrid && dragChanges.length === 1) {
      const change = dragChanges[0] as NodePositionChange;
      const lines = getHelperLines(change, store.getState().nodeLookup);
      if (change.position) {
        change.position.x = lines.snapPosition.x ?? change.position.x;
        change.position.y = lines.snapPosition.y ?? change.position.y;
      }
      setHelperLines(prev => {
        const h = lines.horizontal;
        const v = lines.vertical;
        if (prev.horizontal === h && prev.vertical === v) return prev;
        return { horizontal: h, vertical: v };
      });
    } else {
      setHelperLines(prev => (prev.horizontal === undefined && prev.vertical === undefined ? prev : {}));
    }
    // Strictly `dragging === false`: a NodeResizer position change leaves it
    // undefined and commits through actions.resize, and the last change of a
    // drag arrives while isDraggingRef is still set and commits on drag stop.
    if (!isDraggingRef.current && changes.some(c => c.type === 'position' && c.dragging === false)) {
      cancelNudgeCommit();
      nudgeTimerRef.current = window.setTimeout(() => {
        nudgeTimerRef.current = null;
        commitLivePositionsRef.current();
      }, NUDGE_COMMIT_DELAY_MS);
    }
    setRfNodes(prev => applyNodeChanges(changes, prev));
  }, [snapToGrid, store, cancelNudgeCommit, isDraggingRef, setRfNodes]);

  const onNodeDragStart = useCallback(() => {
    // The drag stop commits every live position, a pending nudge included.
    cancelNudgeCommit();
    isDraggingRef.current = true;
  }, [cancelNudgeCommit, isDraggingRef]);

  const onNodeDragStop = useCallback(() => {
    isDraggingRef.current = false;
    setHelperLines({});
    if (!commitLivePositions()) onDragEndUnmoved();
  }, [commitLivePositions, isDraggingRef, onDragEndUnmoved]);

  return { helperLines, onNodesChange, onNodeDragStart, onNodeDragStop };
}
