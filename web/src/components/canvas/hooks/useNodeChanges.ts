// The node changes React Flow reports back: a drag (with alignment helper
// lines) and an arrow-key nudge each end in one history step that folds the
// live positions back into the workflow. A drag that starts with Alt held
// leaves a copy of what it drags behind, in the same step; a node dropped
// ends in the group frame it lands in (or in none), a frame grows to hold the
// nodes dropped in it, and a pinned node stays put while its frame moves.
import { useCallback, useEffect, useRef, useState, type Dispatch, type RefObject, type SetStateAction } from 'react';
import {
  applyNodeChanges, useReactFlow, useStoreApi, type Node as RFNode, type NodeChange, type NodePositionChange,
} from '@xyflow/react';
import { workflowDocuments } from '../../../features/workflow/documents';
import { cachePanelPositions } from '../../../state/subgraphNav';
import type { WorkflowNode } from '../../../types';
import { IO_INPUTS_TYPE, IO_OUTPUTS_TYPE, viewPrefix } from '../../../utils/subgraphView';
import { defaultNodeSize, instantiate, serializeSelection, type Instantiated } from '../clipboard';
import { getHelperLines } from '../helperLineCalc';
import { settleFrames } from '../model/groups';
import type { SubgraphView } from './useSubgraphView';

// An arrow-key nudge moves a node 5 px per press; a burst of presses is saved
// as one step once the keys go quiet.
const NUDGE_COMMIT_DELAY_MS = 250;

export interface HelperLineState {
  horizontal?: number;
  vertical?: number;
}

const isPinned = (node: RFNode) => Boolean((node.data as { g?: { pinned?: boolean } } | undefined)?.g?.pinned);

/**
 * A pinned node keeps its place when its frame is dragged or nudged: React
 * Flow places a frame's nodes relative to it, so a pinned one is moved back by
 * as much as the frame moved (unless React Flow moved it itself, as a resize
 * from the left or top edge does). Whether it is still in the frame is decided
 * on the drop (settleFrames).
 */
function keepPinnedInPlace(prev: readonly RFNode[], next: RFNode[]): RFNode[] {
  const before = new Map<string, RFNode['position']>();
  for (const node of prev) if (node.type === 'group' || isPinned(node)) before.set(node.id, node.position);
  const shifts = new Map<string, { dx: number; dy: number }>();
  for (const node of next) {
    const was = node.type === 'group' ? before.get(node.id) : undefined;
    if (!was || was === node.position) continue;
    const dx = node.position.x - was.x;
    const dy = node.position.y - was.y;
    if (dx || dy) shifts.set(node.id, { dx, dy });
  }
  if (!shifts.size) return next;
  return next.map(node => {
    const shift = node.parentId ? shifts.get(node.parentId) : undefined;
    if (!shift || !isPinned(node) || before.get(node.id) !== node.position) return node;
    return { ...node, position: { x: node.position.x - shift.dx, y: node.position.y - shift.dy } };
  });
}

interface NodeChangesInput {
  view: SubgraphView;
  workflowId?: string;
  snapToGrid: boolean;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  /** Set while React Flow owns the positions; the reconcile waits for the drop. */
  isDraggingRef: RefObject<boolean>;
  /** A drag ended without moving anything, so it committed nothing; `shownCopies` when an Alt-drag showed copies that go again. */
  onDragEndUnmoved: (shownCopies: boolean) => void;
  onPushHistory: () => void;
}

export function useNodeChanges({
  view, workflowId, snapToGrid, setRfNodes, isDraggingRef, onDragEndUnmoved, onPushHistory,
}: NodeChangesInput) {
  const rf = useReactFlow();
  const store = useStoreApi();
  const { refs, emitView } = view;
  // The copy an Alt-drag leaves behind: shown from the start of the drag,
  // saved with the drop.
  const copyRef = useRef<Instantiated | null>(null);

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
    const moved = new Set<string>();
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
      moved.add(wn.id);
      return { ...wn, position: [ax, ay] as [number, number] };
    });
    const copy = copyRef.current;
    copyRef.current = null;
    if (!moved.size) return false;
    const sizeOf = (node: WorkflowNode) => {
      const measured = rfById.get(node.id)?.measured;
      return measured?.width && measured.height ? { width: measured.width, height: measured.height } : defaultNodeSize(node);
    };
    // The copies an Alt-drag left behind are new nodes where the originals
    // were: they go into the frame they lie in, as the moved nodes do.
    if (copy) for (const node of copy.nodes) moved.add(node.id);
    const nodes = copy ? [...updated, ...copy.nodes] : updated;
    const edges = copy ? [...refs.edges.current, ...copy.edges] : refs.edges.current;
    emitView(settleFrames(nodes, moved, sizeOf), edges);
    onPushHistory();
    return true;
  }, [rf, refs, emitView, onPushHistory, workflowId]);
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
  // Another tab is about to take the canvas: a nudge still waiting is saved
  // into the workflow it was made in.
  useEffect(() => workflowDocuments.onBeforeLeave(() => {
    if (nudgeTimerRef.current === null) return;
    cancelNudgeCommit();
    commitLivePositionsRef.current();
  }), [cancelNudgeCommit]);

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
    const moves = changes.some(c => c.type === 'position' && c.position);
    setRfNodes(prev => (moves ? keepPinnedInPlace(prev, applyNodeChanges(changes, prev)) : applyNodeChanges(changes, prev)));
  }, [snapToGrid, store, cancelNudgeCommit, isDraggingRef, setRfNodes]);

  // Alt held as a drag starts: copies of the dragged nodes (and of the links
  // between them) take their place, and the originals go on moving.
  const leaveCopy = useCallback((dragged: readonly RFNode[]) => {
    const prefix = viewPrefix(refs.path.current);
    const payload = serializeSelection(refs.nodes.current, refs.edges.current, dragged.map(node => node.id), { prefix });
    if (!payload) return;
    const copy = instantiate(payload, { x: payload.bbox.x, y: payload.bbox.y }, { prefix });
    copyRef.current = copy;
    const shown = new Map(rf.getNodes().map(node => [node.id, node]));
    const byId = new Map(copy.nodes.map(node => [node.id, node]));
    const copies: RFNode[] = [];
    for (const [sourceId, copyId] of copy.idMap) {
      const original = shown.get(`${prefix}${sourceId}`);
      const node = byId.get(copyId);
      if (!original || !node) continue;
      const frame = node.parentId ? byId.get(node.parentId) : undefined;
      const { parentId: _parentId, ...look } = original;
      copies.push({
        ...look,
        id: copyId,
        selected: false,
        dragging: false,
        position: frame
          ? { x: node.position[0] - frame.position[0], y: node.position[1] - frame.position[1] }
          : { x: node.position[0], y: node.position[1] },
        ...(frame ? { parentId: frame.id } : {}),
      });
    }
    // A frame comes before the nodes in it.
    setRfNodes(ns => [...copies.filter(node => node.type === 'group'), ...ns, ...copies.filter(node => node.type !== 'group')]);
  }, [rf, refs, setRfNodes]);

  // Whether nodes are being dragged, for what hides during a drag.
  const [dragging, setDragging] = useState(false);
  const onNodeDragStart = useCallback((event: MouseEvent | TouchEvent, _node: RFNode, dragged: RFNode[]) => {
    // The drag stop commits every live position, a pending nudge included.
    cancelNudgeCommit();
    isDraggingRef.current = true;
    setDragging(true);
    if (event.altKey) leaveCopy(dragged);
  }, [cancelNudgeCommit, isDraggingRef, leaveCopy]);

  const onNodeDragStop = useCallback(() => {
    isDraggingRef.current = false;
    setDragging(false);
    setHelperLines({});
    const shownCopies = copyRef.current !== null;
    if (!commitLivePositions()) onDragEndUnmoved(shownCopies);
  }, [commitLivePositions, isDraggingRef, onDragEndUnmoved]);

  return { helperLines, dragging, onNodesChange, onNodeDragStart, onNodeDragStop };
}
