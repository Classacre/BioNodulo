// The edits the selection commands make: copy and paste, duplicate, the
// mute, bypass, pin and collapse toggles, colour, align and distribute,
// rename, and what group frames offer. Each acts on the nodes it is given
// (the commands pass the selection, or the node a menu was opened on) at the
// level on screen, and is one history step.
import { useCallback, useMemo, useRef, type Dispatch, type RefObject, type SetStateAction } from 'react';
import { useReactFlow, type FitViewOptions, type Node as RFNode } from '@xyflow/react';
import { requestNodeSelection } from '../../../features/canvasInput/createNode';
import { findFreePosition } from '../../../features/canvasInput/placement';
import { getCanvasPlacementReader } from '../../../state/canvasViewport';
import type { WorkflowNode } from '../../../types';
import { isIOPanelNode, viewPrefix } from '../../../utils/subgraphView';
import { alignRects, distributeRects, type AlignEdge, type AlignRect, type DistributeAxis, type Moves } from '../alignment';
import type { CanvasActions, FlowPoint } from '../canvasModel';
import { defaultNodeSize, instantiate, serializeSelection, type ClipboardPayload } from '../clipboard';
import { startTitleEdit } from '../InlineTitle';
import { applyDeletion, deletionPlan, settleFrames } from '../model/groups';
import { isFlagOn, withFlag } from '../model/nodeFlags';
import type { SubgraphView } from './useSubgraphView';

/** How far a paste at the point of the previous one is moved down and right. */
const PASTE_STEP = 24;
/** Where Duplicate asks for its copy, from the top-left corner of the original. */
const DUPLICATE_OFFSET = 40;
// A pasted block taller than this is placed with its top this far above the
// middle of the view, so a long one starts in view rather than above it.
const CENTRE_LIFT = 80;

export type SelectionEdits = Pick<CanvasActions,
  | 'copy' | 'paste' | 'duplicate' | 'toggleFlag' | 'toggleCollapse' | 'setColor' | 'rename'
  | 'align' | 'distribute' | 'deleteFrame' | 'deleteGroup' | 'selectGroupContents' | 'remove'>;

interface SelectionEditsInput {
  view: SubgraphView;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  onPushHistory: () => void;
  onBeginHistory: () => void;
  onEndHistory: () => void;
  /** Where a paste goes when no point is given; see useCanvasPlacement. */
  pastePoint: () => { point: FlowPoint; centred: boolean };
  /** The nodes a delete asked for, so the frame rule can tell them from the nodes React Flow adds. */
  deleteRequestRef: RefObject<Set<string> | null>;
  fitView: (options?: FitViewOptions) => void;
}

export function useSelectionEdits({
  view, setRfNodes, onPushHistory, onBeginHistory, onEndHistory, pastePoint, deleteRequestRef, fitView,
}: SelectionEditsInput): SelectionEdits {
  const rf = useReactFlow();
  const { refs, emitView, emitNodes } = view;
  const lastPasteRef = useRef<{ x: number; y: number; count: number } | null>(null);

  const sizeOf = useCallback((node: WorkflowNode) => {
    const measured = rf.getNode(node.id)?.measured;
    return measured?.width && measured.height ? { width: measured.width, height: measured.height } : defaultNodeSize(node);
  }, [rf]);

  return useMemo<SelectionEdits>(() => {
    const nodes = () => refs.nodes.current;
    const edges = () => refs.edges.current;
    const prefix = () => viewPrefix(refs.path.current);
    // The nodes of the level a command may change: never a subgraph's boundary panels.
    const editable = (ids: readonly string[]) => {
      const wanted = new Set(ids);
      return nodes().filter(node => wanted.has(node.id) && !isIOPanelNode(node));
    };
    const update = (targets: readonly WorkflowNode[], change: (node: WorkflowNode) => WorkflowNode) => {
      if (!targets.length) return;
      const ids = new Set(targets.map(node => node.id));
      emitNodes(nodes().map(node => (ids.has(node.id) ? change(node) : node)));
      onPushHistory();
    };

    // Puts the copy where asked or, when something is there, at the nearest
    // free spot; the new nodes become the selection. A copy too large for the
    // view (a big snippet) is framed, so it is not added out of sight.
    const place = (payload: ClipboardPayload, desired: FlowPoint, withIncoming: boolean): WorkflowNode[] => {
      const reader = getCanvasPlacementReader();
      const visible = reader?.visibleRect() ?? null;
      const size = { width: payload.bbox.width, height: payload.bbox.height };
      const at = reader ? findFreePosition(desired, size, reader.occupiedRects(), visible, { grid: reader.snapGrid() }) : desired;
      const made = instantiate(payload, at, { withIncoming, prefix: prefix(), existing: new Set(nodes().map(node => node.id)) });
      onBeginHistory();
      emitView([...nodes(), ...made.nodes], [...edges(), ...made.edges]);
      onEndHistory();
      const ids = made.nodes.map(node => node.id);
      requestNodeSelection(ids);
      const inView = !visible || (at.x >= visible.x && at.y >= visible.y
        && at.x + size.width <= visible.x + visible.width && at.y + size.height <= visible.y + visible.height);
      if (!inView) fitView({ nodes: ids.map(id => ({ id })) });
      return made.nodes;
    };

    // Moves the nodes; a moved frame takes the nodes in it along, and a node
    // moved off its frame leaves it.
    const move = (moves: Moves) => {
      if (!moves.size) return;
      const deltas = new Map<string, { dx: number; dy: number }>();
      for (const node of nodes()) {
        const to = moves.get(node.id);
        if (to) deltas.set(node.id, { dx: to.x - node.position[0], dy: to.y - node.position[1] });
      }
      const moved = new Set(deltas.keys());
      const next = nodes().map(node => {
        const delta = deltas.get(node.id) ?? (node.parentId && !moves.has(node.id) ? deltas.get(node.parentId) : undefined);
        if (!delta) return node;
        moved.add(node.id);
        return { ...node, position: [node.position[0] + delta.dx, node.position[1] + delta.dy] as [number, number] };
      });
      emitNodes(settleFrames(next, moved, sizeOf));
      onPushHistory();
    };
    const rects = (ids: readonly string[]): AlignRect[] => editable(ids).map(node => ({
      id: node.id, x: node.position[0], y: node.position[1], ...sizeOf(node), locked: Boolean(node.ui?.pinned),
    }));

    return {
      copy: ids => serializeSelection(nodes(), edges(), ids, { prefix: prefix(), sizeOf }),
      paste: (payload, { at, withIncoming = false } = {}) => {
        let desired = at;
        if (!desired) {
          const { point, centred } = pastePoint();
          desired = centred
            ? { x: point.x - payload.bbox.width / 2, y: point.y - Math.min(payload.bbox.height / 2, CENTRE_LIFT) }
            : point;
        }
        const last = lastPasteRef.current;
        const count = last && Math.abs(last.x - desired.x) < 1 && Math.abs(last.y - desired.y) < 1 ? last.count + 1 : 0;
        lastPasteRef.current = { x: desired.x, y: desired.y, count };
        return place(payload, { x: desired.x + count * PASTE_STEP, y: desired.y + count * PASTE_STEP }, withIncoming);
      },
      duplicate: ids => {
        const payload = serializeSelection(nodes(), edges(), ids, { prefix: prefix(), sizeOf });
        if (payload) place(payload, { x: payload.bbox.x + DUPLICATE_OFFSET, y: payload.bbox.y + DUPLICATE_OFFSET }, false);
      },
      toggleFlag: (ids, flag) => {
        const targets = editable(ids).filter(node => node.type !== 'group');
        const on = !targets.every(node => isFlagOn(node, flag));
        update(targets, node => withFlag(node, flag, on));
      },
      toggleCollapse: ids => {
        const targets = editable(ids).filter(node => node.type !== 'group' && node.type !== 'reroute');
        const collapse = targets.some(node => !node.ui?.collapsed);
        update(targets, node => ({ ...node, ui: { ...node.ui, collapsed: collapse } }));
      },
      setColor: (ids, color) => update(editable(ids), node => ({ ...node, ui: { ...node.ui, color } })),
      rename: id => {
        const node = editable([id])[0];
        if (node && node.type !== 'reroute') startTitleEdit(node.id);
      },
      align: (ids, edge: AlignEdge) => move(alignRects(rects(ids), edge)),
      distribute: (ids, axis: DistributeAxis) => move(distributeRects(rects(ids), axis)),
      remove: ids => {
        const wanted = new Set(editable(ids).map(node => node.id));
        deleteRequestRef.current = wanted;
        void rf.deleteElements({
          nodes: [...wanted].map(id => ({ id })),
          edges: rf.getEdges().filter(edge => edge.selected).map(edge => ({ id: edge.id })),
        }).finally(() => {
          if (deleteRequestRef.current === wanted) deleteRequestRef.current = null;
        });
      },
      deleteFrame: groupId => {
        if (!nodes().some(node => node.id === groupId && node.type === 'group')) return;
        emitNodes(applyDeletion(nodes(), new Set([groupId])));
        onPushHistory();
      },
      deleteGroup: groupId => {
        const members = nodes().filter(node => node.id === groupId || node.parentId === groupId).map(node => node.id);
        const { gone } = deletionPlan(nodes(), new Set(members));
        if (!gone.size) return;
        emitView(applyDeletion(nodes(), gone), edges().filter(edge => !gone.has(edge.from.node) && !gone.has(edge.to.node)));
        onPushHistory();
      },
      selectGroupContents: groupId => {
        setRfNodes(ns => ns.map(node => {
          const wanted = node.parentId === groupId;
          return (node.selected ?? false) === wanted ? node : { ...node, selected: wanted };
        }));
      },
    };
  }, [rf, refs, emitView, emitNodes, onPushHistory, onBeginHistory, onEndHistory, pastePoint, sizeOf, setRfNodes, deleteRequestRef, fitView]);
}
