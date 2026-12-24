// Every edit the canvas makes to the workflow on screen, outside of dragging
// and linking: the commands of the selection toolbar and the context menus,
// grouping, reroutes, deletes, the arrange command and the node Quick Add
// adds. Each edit is one history step. The selection edits themselves are in
// useSelectionEdits.
import { useCallback, useMemo, useRef, type Dispatch, type RefObject, type SetStateAction } from 'react';
import { flushSync } from 'react-dom';
import { useReactFlow, type Edge as RFEdge, type FitViewOptions, type Node as RFNode } from '@xyflow/react';
import { useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { newNodeId, requestNodeSelection } from '../../../features/canvasInput/createNode';
import { nodeForLink } from '../../../features/canvasInput/connectNewNode';
import { linkedInputs, newNodeSize } from '../../../features/canvasInput/placement';
import type { QuickAddRequest } from '../../../features/canvasInput/quickAdd';
import { nodeLogsTargetAtom } from '../../../features/runFeedback/runResults';
import { toast } from '../../../state/notifications';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../../../types';
import type { Box } from '../../../utils/cameraPolicy';
import { GROUP_DEFAULT_COLOR } from '../../../utils/nodeColor';
import { NODE_WIDTH } from '../../../utils/nodeLayout';
import { ADD_PORT_HANDLE, boundaryEdgePort, isIOPanelNodeId, unwirePort, viewPrefix, wirePort, writeViewBack } from '../../../utils/subgraphView';
import type { CanvasActions, FlowPoint } from '../canvasModel';
import { startTitleEdit } from '../InlineTitle';
import { applyDeletion, deletionPlan, settleFrames } from '../model/groups';
import { groupAround } from '../model/layout';
import { keptParams } from '../model/toGraphNode';
import { useSelectionEdits, type DeleteRequest } from './useSelectionEdits';
import { handUpGraph, type SubgraphView } from './useSubgraphView';

interface CanvasActionsInput {
  view: SubgraphView;
  objectInfo: ObjectInfo;
  hostRef: RefObject<HTMLDivElement | null>;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  selectedIdsRef: RefObject<Set<string>>;
  onExecuteSelected?: (nodeIds: string[]) => void;
  onPushHistory: () => void;
  onBeginHistory: () => void;
  /** False when the changes since onBeginHistory were not taken (see CanvasHistoryCallbacks). */
  onEndHistory: () => boolean | void;
  onNodesChange: (nodes: WorkflowNode[]) => void;
  onEdgesChange: (edges: WorkflowEdge[]) => void;
  fitView: (options?: FitViewOptions) => void;
  revealBox: (box: Box) => void;
  /** Width over height of what a fit leaves of the canvas. */
  frameAspect: () => number | undefined;
  /** Where a paste goes when no point is given. */
  pastePoint: () => { point: FlowPoint; centred: boolean };
  /** A context menu is open: it owns Escape. */
  menuOpen: boolean;
  openComments: (nodeId: string) => void;
}

export function useCanvasActions({
  view, objectInfo, hostRef, setRfNodes, selectedIdsRef, onExecuteSelected, onPushHistory, onBeginHistory, onEndHistory,
  onNodesChange, onEdgesChange, fitView, revealBox, frameAspect, pastePoint, menuOpen, openComments,
}: CanvasActionsInput) {
  const { t } = useTranslation();
  const tRef = useRef(t); tRef.current = t;
  const rf = useReactFlow();
  const openLogs = useSetAtom(nodeLogsTargetAtom);
  const {
    refs, emitView, emitNodes, emitEdges, emitRoot, enterSubgraphNode, unpackSubgraphNode, convertSelection, jumpToNavDepth,
  } = view;
  // The run handler is read through a ref because the app rebuilds it
  // whenever the workflow changes.
  const onExecuteSelectedRef = useRef(onExecuteSelected);
  onExecuteSelectedRef.current = onExecuteSelected;
  const deleteRequestRef = useRef<DeleteRequest | null>(null);
  const edits = useSelectionEdits({
    view, objectInfo, setRfNodes, onPushHistory, onBeginHistory, onEndHistory, pastePoint, deleteRequestRef, revealBox,
  });

  // Inside a subgraph, running a node runs its host subgraph node.
  const executeSelected = useCallback(() => {
    const ids = Array.from(selectedIdsRef.current);
    if (!ids.length) return;
    const path = refs.path.current;
    onExecuteSelectedRef.current?.(path.length > 0 ? [path[0]] : ids);
  }, [refs, selectedIdsRef]);

  // Lays out with the sizes React Flow measured, into the block that is
  // largest in the frame a fit leaves of the canvas, then frames the result.
  // The nodes it moved end in the frame they lie in, as after any move. The
  // layout code loads on the first arrange; the graph is read once it is there.
  const autoLayout = useCallback(() => {
    void import('../model/arrange').then(({ arrangeNodes }) => {
      const sizeOf = (n: WorkflowNode) => {
        const rfn = rf.getNode(n.id);
        return {
          width: rfn?.measured?.width ?? n.ui?.width ?? NODE_WIDTH,
          height: rfn?.measured?.height ?? n.ui?.height ?? 80,
        };
      };
      const before = refs.nodes.current;
      const arranged = arrangeNodes(before, refs.edges.current, sizeOf, frameAspect());
      const moved = new Set(arranged.filter((n, i) => n !== before[i]).map(n => n.id));
      // This runs after an import, not inside the click or key that asked for it,
      // so React would commit the new positions whenever its scheduler gets to
      // them, possibly after the fit below has framed the old ones. Commit them
      // now, as inside the event.
      flushSync(() => {
        emitNodes(moved.size ? settleFrames(arranged, moved, sizeOf) : arranged);
        onPushHistory();
      });
      requestAnimationFrame(() => fitView());
    }, () => {
      toast.error(tRef.current('errorBoundary.loadFailedTitle'), { message: tRef.current('errorBoundary.loadFailedHint') });
    });
  }, [rf, refs, frameAspect, emitNodes, onPushHistory, fitView]);

  // A new group asks for its name at once.
  const createGroupFromSelection = useCallback(() => {
    const id = newNodeId('group');
    const next = groupAround(refs.nodes.current, new Set(selectedIdsRef.current), n => {
      const rfn = rf.getNode(n.id);
      return {
        width: rfn?.measured?.width ?? rfn?.width ?? NODE_WIDTH,
        height: rfn?.measured?.height ?? rfn?.height ?? 80,
      };
    }, {
      id: `${viewPrefix(refs.path.current)}${id}`,
      title: tRef.current('canvas.group.defaultName'),
      color: GROUP_DEFAULT_COLOR,
    });
    if (!next) return;
    emitNodes(next);
    onPushHistory();
    startTitleEdit(next[0].id);
  }, [rf, refs, selectedIdsRef, emitNodes, onPushHistory]);

  // Dissolve every selected group, keeping its children (clears their parentId).
  const ungroupSelection = useCallback(() => {
    const groupIds = new Set(
      refs.nodes.current.filter(n => n.type === 'group' && selectedIdsRef.current.has(n.id)).map(n => n.id),
    );
    if (!groupIds.size) return;
    emitNodes(refs.nodes.current
      .filter(n => !groupIds.has(n.id))
      .map(n => n.parentId && groupIds.has(n.parentId) ? { ...n, parentId: undefined } : n));
    onPushHistory();
  }, [refs, selectedIdsRef, emitNodes, onPushHistory]);

  // Every delete goes through React Flow (the Delete command asks it to delete
  // the selection), so this guard decides for all of them: pinned nodes stay,
  // and a frame selected without any of its nodes goes alone. React Flow adds
  // a frame's nodes to the delete itself, and the links of every node it was
  // asked for; only the nodes and links asked for, and the links of the nodes
  // that go, count.
  const onBeforeDelete = useCallback(async ({ nodes: delNodes, edges: delEdges }: { nodes: RFNode[]; edges: RFEdge[] }) => {
    const request = deleteRequestRef.current;
    const requested = request?.nodes ?? new Set(delNodes.filter(n => n.selected).map(n => n.id));
    const plan = deletionPlan(refs.nodes.current, requested);
    if (plan.keptPinned.length) toast.info(tRef.current('canvas.pinnedKept'));
    const nodes = delNodes.filter(n => plan.gone.has(n.id));
    const asked = (e: RFEdge) => (request ? request.links.has(e.id) : e.selected);
    const edges = delEdges.filter(e => asked(e) || plan.gone.has(e.source) || plan.gone.has(e.target));
    if (!nodes.length && !edges.length) return false;
    return { nodes, edges };
  }, [refs]);

  // React Flow passes the FULL cascade in one call — the deleted nodes plus
  // every edge removed as a consequence — so nodes and edges are committed
  // together with a single history push (using onNodesDelete + onEdgesDelete
  // separately double-fires off the same stale ref).
  const onDelete = useCallback(({ nodes: delNodes, edges: delEdges }: { nodes: RFNode[]; edges: RFEdge[] }) => {
    const path = refs.path.current;
    const prefix = viewPrefix(path);
    // Boundary-edge deletions remove the port on the host subgraph node. Fold
    // those first so the regular view write-back lands on the updated root.
    let roots = refs.root.current;
    let boundaryRemoved = false;
    for (const e of delEdges) {
      const boundary = boundaryEdgePort(e.id, prefix);
      if (!boundary) continue;
      roots = unwirePort(roots.nodes, roots.edges, path, boundary.direction, boundary.portName);
      boundaryRemoved = true;
    }
    const goneNodes = new Set(delNodes.map(n => n.id).filter(id => !isIOPanelNodeId(id, prefix)));
    const goneEdges = new Set(delEdges.map(e => e.id).filter(id => !boundaryEdgePort(id, prefix)));
    const nextViewNodes = applyDeletion(refs.nodes.current, goneNodes);
    // The nodes of a frame that went stay where they are, on their own.
    const absolute = new Map(nextViewNodes.map(n => [n.id, n.position]));
    setRfNodes(ns => ns.map(n => (n.parentId && goneNodes.has(n.parentId)
      ? { ...n, parentId: undefined, position: { x: absolute.get(n.id)?.[0] ?? n.position.x, y: absolute.get(n.id)?.[1] ?? n.position.y } }
      : n)));
    // React Flow names the links it draws; one it was not handed yet (its port
    // is not drawn) goes with its node all the same.
    const nextViewEdges = refs.edges.current.filter(e => !goneEdges.has(e.id) && !goneNodes.has(e.from.node) && !goneNodes.has(e.to.node));
    const out = writeViewBack(roots.nodes, roots.edges, path, nextViewNodes, nextViewEdges);
    if (goneNodes.size || goneEdges.size || boundaryRemoved) {
      handUpGraph(refs.root.current, out, onNodesChange, onEdgesChange);
      onPushHistory();
    }
  }, [refs, setRfNodes, onNodesChange, onEdgesChange, onPushHistory]);

  // The node chosen in Quick Add, at the level on screen: where it was asked
  // for, in the frame it lands in, and wired to the link it was opened from,
  // node and link one undo step. A boundary panel's link is a port of the host
  // node, wired first: folding the level back drops ports that lead nowhere.
  const addFromQuickAdd = useCallback((meta: NodeMetadata, request: QuickAddRequest) => {
    const { pending } = request;
    const { path: { current: path }, root: { current: root } } = refs;
    const prefix = viewPrefix(path);
    const { node, edges, port } = nodeForLink(meta, request.flow, pending, { prefix, edges: refs.edges.current });
    const nodes = settleFrames([...refs.nodes.current, node], new Set([node.id]), n => newNodeSize(n, n.node_info, linkedInputs(edges, n.id)));
    let taken = false;
    onBeginHistory();
    try {
      if (pending && port && isIOPanelNodeId(pending.nodeId, prefix)) {
        const wired = wirePort(root.nodes, root.edges, path, pending.handleType === 'source' ? 'input' : 'output',
          pending.handleId === ADD_PORT_HANDLE ? null : pending.handleId, node.id.slice(prefix.length), port.name, port.type || '*');
        emitRoot(writeViewBack(wired.nodes, wired.edges, path, nodes, refs.edges.current));
      } else emitView(nodes, edges);
    } finally {
      taken = onEndHistory() !== false;
    }
    if (!taken) return;
    requestNodeSelection([node.id]);
    if (pending && !port) toast.info(tRef.current('quickAdd.noPort', { title: meta.display_name, type: pending.dataType || '*' }));
  }, [refs, emitView, emitRoot, onBeginHistory, onEndHistory]);

  const actions = useMemo<CanvasActions>(() => {
    const nodes = () => refs.nodes.current;
    const edges = () => refs.edges.current;
    const updateNode = (id: string, change: (node: WorkflowNode) => WorkflowNode) => {
      emitNodes(nodes().map(n => n.id === id ? change(n) : n));
    };
    // A reroute is a bare pass-through dot placed at a flow point.
    const reroute = (at: FlowPoint): WorkflowNode => ({
      id: `${viewPrefix(refs.path.current)}${newNodeId('reroute')}`, type: 'reroute', params: {}, position: [at.x, at.y], ui: { title: '' },
    });
    return {
      ...edits,
      setTitle: (id, title) => {
        updateNode(id, n => {
          const { title: _old, ...ui } = n.ui ?? {};
          return { ...n, ui: title ? { ...ui, title } : ui };
        });
        onPushHistory();
      },
      resize: (id, width, height) => {
        updateNode(id, n => ({ ...n, ui: { ...n.ui, width, height } }));
        onPushHistory();
      },
      setParam: (id, key, value, history = true) => {
        updateNode(id, n => ({ ...n, params: { ...(n.params || {}), [key]: value } }));
        if (history) onPushHistory();
      },
      // How far a node is opened is a view of it, not an edit. It is stored
      // with the node, and the undo history leaves it out of what makes a step.
      setParamsExpanded: (id, expanded) => {
        updateNode(id, n => {
          const { paramsExpanded: _old, ...ui } = n.ui ?? {};
          return { ...n, ui: expanded ? { ...ui, paramsExpanded: expanded } : ui };
        });
      },
      setShownParam: (id, key, shown) => {
        updateNode(id, n => {
          const kept = keptParams(n).filter(other => other !== key);
          const { shownParams: _old, ...ui } = n.ui ?? {};
          const next = shown ? [...kept, key] : kept;
          return { ...n, ui: next.length ? { ...ui, shownParams: next } : ui };
        });
        onPushHistory();
      },
      ungroup: (groupId) => {
        emitNodes(nodes()
          .filter(n => n.id !== groupId)
          .map(n => n.parentId === groupId ? { ...n, parentId: undefined } : n));
        onPushHistory();
      },
      openComments,
      openLogs,
      enterSubgraph: enterSubgraphNode,
      unpackSubgraph: unpackSubgraphNode,
      convertSelectionToSubgraph: () => convertSelection(selectedIdsRef.current),
      // A subgraph boundary link is a port of the host subgraph node, so
      // removing it removes the port (and the parent level's wires to it).
      removeEdge: (edgeId) => {
        const path = refs.path.current;
        const boundary = boundaryEdgePort(edgeId, viewPrefix(path));
        if (boundary) {
          const root = refs.root.current;
          emitRoot(unwirePort(root.nodes, root.edges, path, boundary.direction, boundary.portName));
        } else {
          emitEdges(edges().filter(e => e.id !== edgeId));
        }
        onPushHistory();
      },
      insertReroute: (edgeId, at) => {
        const edge = edges().find(e => e.id === edgeId);
        if (!edge) return;
        const node = reroute(at);
        emitView(nodes().concat(node), [
          ...edges().filter(e => e.id !== edgeId),
          { id: `${edge.from.node}:${edge.from.output}->${node.id}:input`, from: edge.from, to: { node: node.id, input: 'input' } },
          { id: `${node.id}:output->${edge.to.node}:${edge.to.input}`, from: { node: node.id, output: 'output' }, to: edge.to },
        ]);
        onPushHistory();
      },
      addReroute: (at) => {
        emitNodes([...nodes(), reroute(at)]);
        onPushHistory();
      },
      // Nodes only: Ctrl+A in the editor selects the graph, not its links.
      selectAll: () => {
        setRfNodes(ns => ns.map(n => (n.selectable === false || n.selected ? n : { ...n, selected: true })));
      },
      exportThumbnail: () => {
        const host = hostRef.current;
        if (!host) return;
        void import('../../../utils/canvasThumbnail').then(({ captureCanvasThumbnail }) => (
          captureCanvasThumbnail(host, { pixelRatio: 2 })
        )).then(url => {
          const a = document.createElement('a');
          a.href = url;
          a.download = 'workflow.png';
          a.click();
        }).catch(err => {
          console.error('thumbnail export failed', err);
        });
      },
    };
  }, [
    refs, edits, emitNodes, emitEdges, emitView, emitRoot, onPushHistory, setRfNodes, hostRef, selectedIdsRef,
    openComments, openLogs, enterSubgraphNode, unpackSubgraphNode, convertSelection,
  ]);

  // Exits one level (unless a context menu is open — the menu owns Esc).
  const exitSubgraph = useCallback(() => {
    if (menuOpen) return;
    jumpToNavDepth(refs.path.current.length - 1);
  }, [menuOpen, jumpToNavDepth, refs]);
  // The title has its own double-click (rename). Elsewhere on the header of a
  // collapsed node it expands the node; anywhere else on a subgraph it enters it.
  const onNodeDoubleClick = useCallback((event: React.MouseEvent, node: RFNode) => {
    const data = node.data as { g?: { collapsed?: boolean } } | undefined;
    if (data?.g?.collapsed && (event.target as Element).closest?.('.bio-node-header')) {
      actions.toggleCollapse([node.id]);
      return;
    }
    enterSubgraphNode(node.id);
  }, [actions, enterSubgraphNode]);

  return {
    actions, executeSelected, autoLayout, createGroupFromSelection, ungroupSelection, onDelete, onBeforeDelete,
    addFromQuickAdd, exitSubgraph, onNodeDoubleClick,
  };
}
