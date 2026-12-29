// The edits the selection commands make: copy, cut and paste, duplicate, the
// mute, bypass, pin and collapse toggles, colour, align and distribute,
// rename, and what group frames offer. Each acts on the nodes it is given
// (the commands pass the selection, or the node a menu was opened on) at the
// level on screen, and is one history step.
import { useCallback, useMemo, useRef, type Dispatch, type RefObject, type SetStateAction } from 'react';
import { useReactFlow, type Node as RFNode } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import { portsOfNode } from '../../../features/canvasInput/connectNewNode';
import { requestNodeSelection } from '../../../features/canvasInput/createNode';
import { findFreePosition, linkedInputs, newNodeSize } from '../../../features/canvasInput/placement';
import { getSetting } from '../../../settings/store';
import { getCanvasPlacementReader } from '../../../state/canvasViewport';
import { toast } from '../../../state/notifications';
import type { ObjectInfo, WorkflowNode } from '../../../types';
import { isDrawingOnly } from '../../../utils/drawingOnly';
import { inputGathers } from '../../../utils/inputLinks';
import { NODE_WIDTH } from '../../../utils/nodeLayout';
import { idsInUse } from '../../../utils/stepIds';
import { isIOPanelNode, viewPrefix, writeViewBack } from '../../../utils/subgraphView';
import type { Box } from '../../../utils/cameraPolicy';
import { typesCompatible } from '../../../utils/typeCompat';
import { alignRects, distributeRects, type AlignEdge, type AlignRect, type DistributeAxis, type Moves } from '../alignment';
import type { CanvasActions, FlowPoint } from '../canvasModel';
import { defaultNodeSize, instantiate, serializeSelection, type CanLink, type ClipboardPayload } from '../clipboard';
import { startTitleEdit } from '../InlineTitle';
import { boundaryOfCut, restoreBoundary } from '../model/cutBoundary';
import { applyDeletion, cutPlan, deletionPlan, settleFrames } from '../model/groups';
import { isFlagOn, withFlag } from '../model/nodeFlags';
import { nodeMeta } from '../model/toGraphNode';
import { contentNodeWidth, nodeTextMeasure } from '../portLabels';
import type { SubgraphView } from './useSubgraphView';

/** How far a paste at the point of the previous one is moved down and right. */
const PASTE_STEP = 24;
/** Where Duplicate asks for its copy, from the top-left corner of the original. */
const DUPLICATE_OFFSET = 40;
// A pasted block taller than this is placed with its top this far above the
// middle of the view, so a long one starts in view rather than above it.
const CENTRE_LIFT = 80;

export type SelectionEdits = Pick<CanvasActions,
  | 'copy' | 'cut' | 'paste' | 'duplicate' | 'toggleFlag' | 'toggleCollapse' | 'fitWidth' | 'setColor' | 'rename'
  | 'align' | 'distribute' | 'deleteFrame' | 'deleteGroup' | 'fitFrames' | 'selectGroupContents' | 'remove'>;

/**
 * What a delete asked for: the nodes, so the frame rule can tell them from the
 * nodes React Flow adds, and the selected links it takes along (none from a
 * node's menu or toolbar, or a cut).
 */
export interface DeleteRequest {
  nodes: Set<string>;
  links: Set<string>;
}

interface SelectionEditsInput {
  view: SubgraphView;
  objectInfo: ObjectInfo;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  onPushHistory: () => void;
  onBeginHistory: () => void;
  /** False when the changes since onBeginHistory were not taken (see CanvasHistoryCallbacks). */
  onEndHistory: () => boolean | void;
  /** Where a paste goes when no point is given; see useCanvasPlacement. */
  pastePoint: () => { point: FlowPoint; centred: boolean };
  deleteRequestRef: RefObject<DeleteRequest | null>;
  /** Brings a box placed on the level into sight with the least move (useCanvasCamera). */
  revealBox: (box: Box) => void;
}

export function useSelectionEdits({
  view, objectInfo, setRfNodes, onPushHistory, onBeginHistory, onEndHistory, pastePoint, deleteRequestRef, revealBox,
}: SelectionEditsInput): SelectionEdits {
  const rf = useReactFlow();
  const { t } = useTranslation();
  const { refs, emitView, emitNodes, emitRoot, workflowId } = view;
  const lastPasteRef = useRef<{ x: number; y: number; count: number } | null>(null);

  const sizeOf = useCallback((node: WorkflowNode) => {
    const measured = rf.getNode(node.id)?.measured;
    return measured?.width && measured.height ? { width: measured.width, height: measured.height } : defaultNodeSize(node);
  }, [rf]);
  // A node not drawn yet is sized as a new node is placed: as its body will draw it.
  const newSizeOf = useCallback((node: WorkflowNode, linked: readonly string[]) => {
    const measured = rf.getNode(node.id)?.measured;
    return measured?.width && measured.height
      ? { width: measured.width, height: measured.height }
      : newNodeSize(node, nodeMeta(node, objectInfo), linked);
  }, [rf, objectInfo]);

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

    // A link from outside comes back from the node of this level with the id
    // it came from only when that node is of the type it was and has the
    // output the link names, of a type the input takes: another workflow or
    // level may have an unrelated node of that id.
    const canLink: CanLink = (link, target, fromType) => {
      const source = nodes().find(node => node.id === link.from.node);
      if (!source || (fromType && source.type !== fromType)) return false;
      const output = portsOfNode(source, nodeMeta(source, objectInfo), 'output').find(port => port.name === link.from.output);
      if (!output) return false;
      const input = portsOfNode(target, nodeMeta(target, objectInfo), 'input').find(port => port.name === link.to.input);
      return typesCompatible(output.type, input?.type ?? '');
    };

    const gathers = (node: WorkflowNode | undefined, input: string) => inputGathers(node, node && nodeMeta(node, objectInfo), input);

    // Puts the copy where asked, moved in as far as it must to lie whole in
    // view and clear of the minimap and the zoom buttons, or, when something
    // is there, at the nearest free spot, in the frame it lands in; the new
    // nodes become the selection. With the links from outside, a cut's
    // subgraph ports come back too. A copy that still lies out of sight (one
    // larger than the canvas, a big snippet) is brought into it with the
    // least move; a copy in sight moves nothing.
    const place = (payload: ClipboardPayload, desired: FlowPoint, withIncoming: boolean): WorkflowNode[] => {
      const reader = getCanvasPlacementReader();
      const size = { width: payload.bbox.width, height: payload.bbox.height };
      const at = reader
        ? findFreePosition(desired, size, reader.occupiedRects(), reader.visibleRect(), { grid: reader.snapGrid(), overlays: reader.overlayRects?.() })
        : desired;
      const made = instantiate(payload, at, {
        withIncoming, path: refs.path.current, taken: idsInUse(refs.root.current.nodes),
        keepIds: Boolean(workflowId) && payload.cutFrom === workflowId, canLink,
      });
      const ids = made.nodes.map(node => node.id);
      const added = new Set(ids);
      const next = settleFrames([...nodes(), ...made.nodes], added, node => newSizeOf(node, linkedInputs(made.edges, node.id)));
      const nextEdges = [...edges(), ...made.edges];
      let unlinked = made.unlinked;
      let taken = false;
      onBeginHistory();
      try {
        if (withIncoming && payload.boundary) {
          const root = refs.root.current;
          const path = refs.path.current;
          const restored = restoreBoundary(writeViewBack(root.nodes, root.edges, path, next, nextEdges), path, payload.boundary, made.idMap, gathers);
          unlinked += restored.missing;
          emitRoot(restored);
        } else {
          emitView(next, nextEdges);
        }
      } finally {
        // An error in between must not hold back every later undo step.
        taken = onEndHistory() !== false;
      }
      // The document on screen changed meanwhile: nothing was placed, so nothing is to be selected.
      if (!taken) return [];
      requestNodeSelection(ids);
      if (unlinked) toast.info(t('canvas.pasteLinksLeftOut', { count: unlinked }));
      revealBox({ ...at, ...size });
      return next.filter(node => added.has(node.id));
    };

    // Moves the nodes; a moved frame takes the nodes in it along, except a
    // pinned one, and each moved node ends in the frame it lands in.
    const move = (moves: Moves) => {
      if (!moves.size) return;
      const deltas = new Map<string, { dx: number; dy: number }>();
      for (const node of nodes()) {
        const to = moves.get(node.id);
        if (to) deltas.set(node.id, { dx: to.x - node.position[0], dy: to.y - node.position[1] });
      }
      const moved = new Set(deltas.keys());
      const next = nodes().map(node => {
        const carried = node.parentId && !moves.has(node.id) && !node.ui?.pinned;
        const delta = deltas.get(node.id) ?? (carried ? deltas.get(node.parentId!) : undefined);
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

    const remove = (ids: readonly string[], { withSelectedLinks = false } = {}) => {
      const request: DeleteRequest = {
        nodes: new Set(editable(ids).map(node => node.id)),
        links: new Set(withSelectedLinks ? rf.getEdges().filter(edge => edge.selected).map(edge => edge.id) : []),
      };
      deleteRequestRef.current = request;
      void rf.deleteElements({
        nodes: [...request.nodes].map(id => ({ id })),
        edges: [...request.links].map(id => ({ id })),
      }).finally(() => {
        if (deleteRequestRef.current === request) deleteRequestRef.current = null;
      });
    };

    return {
      copy: ids => serializeSelection(nodes(), edges(), ids, { prefix: prefix(), sizeOf }),
      // The copy holds exactly what the delete takes away, so a paste never
      // doubles a node that stayed (a pinned one, say).
      cut: ids => {
        const plan = cutPlan(nodes(), editable(ids).map(node => node.id));
        if (!plan.asked.size) return null;
        const payload = plan.gone.size
          ? serializeSelection(nodes(), edges(), plan.gone, { prefix: prefix(), sizeOf, exact: true })
          : null;
        const boundary = payload ? boundaryOfCut(refs.root.current, refs.path.current, plan.gone) : undefined;
        remove([...plan.asked]);
        return payload && { ...payload, cutFrom: workflowId, ...(boundary ? { boundary } : {}) };
      },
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
      fitWidth: ids => {
        const measure = nodeTextMeasure();
        const density = getSetting('bionodulo.canvas.paramDensity') === 'all' ? 'all' : 'compact';
        const widths = new Map<string, number>();
        for (const node of editable(ids)) {
          const meta = nodeMeta(node, objectInfo);
          if (!meta || isDrawingOnly(node) || node.type === 'subgraph') continue;
          const width = contentNodeWidth(meta, node.params ?? {}, measure, density);
          if (width !== (node.ui?.width ?? NODE_WIDTH)) widths.set(node.id, width);
        }
        if (!widths.size) return;
        const next = nodes().map(node => {
          const width = widths.get(node.id);
          if (width === undefined) return node;
          const { width: _wider, ...ui } = node.ui ?? {};
          return { ...node, ui: width > NODE_WIDTH ? { ...ui, width } : ui };
        });
        // A node that grew stays inside the frame that holds it.
        const sized = (node: WorkflowNode) => ({ ...sizeOf(node), ...(widths.has(node.id) ? { width: widths.get(node.id)! } : {}) });
        emitNodes(settleFrames(next, new Set(widths.keys()), sized));
        onPushHistory();
      },
      setColor: (ids, color) => update(editable(ids), node => ({ ...node, ui: { ...node.ui, color } })),
      rename: id => {
        const node = editable([id])[0];
        if (node && node.type !== 'reroute') startTitleEdit(node.id);
      },
      align: (ids, edge: AlignEdge) => move(alignRects(rects(ids), edge)),
      distribute: (ids, axis: DistributeAxis) => move(distributeRects(rects(ids), axis)),
      remove,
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
      // The geometry loads on the first use; the graph is read once it is there.
      fitFrames: frameIds => {
        void import('../model/fitFrame').then(({ fitFrames }) => {
          const before = nodes();
          const next = fitFrames(before, new Set(frameIds), node => newSizeOf(node, linkedInputs(edges(), node.id)));
          if (next === before) return;
          emitNodes(next);
          onPushHistory();
        }, () => {
          toast.error(t('errorBoundary.loadFailedTitle'), { message: t('errorBoundary.loadFailedHint') });
        });
      },
      selectGroupContents: groupId => {
        setRfNodes(ns => ns.map(node => {
          const wanted = node.parentId === groupId;
          return (node.selected ?? false) === wanted ? node : { ...node, selected: wanted };
        }));
      },
    };
  }, [
    rf, t, objectInfo, refs, workflowId, emitView, emitNodes, emitRoot, onPushHistory, onBeginHistory, onEndHistory, pastePoint, sizeOf, newSizeOf,
    setRfNodes, deleteRequestRef, revealBox,
  ]);
}
