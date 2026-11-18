// Every edit the canvas makes to the workflow on screen, outside of dragging
// and linking: the node toolbar, the context menu commands, the multi-select
// toolbar, grouping, reroutes, deletes, the arrange command and the node
// Quick Add adds. Each edit is one history step.
import { useCallback, useMemo, useRef, type Dispatch, type RefObject, type SetStateAction } from 'react';
import { useReactFlow, type Edge as RFEdge, type Node as RFNode } from '@xyflow/react';
import { useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { requestNodeSelection } from '../../../features/canvasInput/createNode';
import { nodeForLink } from '../../../features/canvasInput/connectNewNode';
import type { QuickAddRequest } from '../../../features/canvasInput/quickAdd';
import { nodeLogsTargetAtom } from '../../../features/runFeedback/runResults';
import { toast } from '../../../state/notifications';
import { promptDialog } from '../../ui';
import type { NodeMetadata, WorkflowEdge, WorkflowNode } from '../../../types';
import { captureCanvasThumbnail } from '../../../utils/canvasThumbnail';
import { NODE_WIDTH } from '../../../utils/nodeLayout';
import { boundaryEdgePort, isIOPanelNodeId, unwirePort, viewPrefix, writeViewBack } from '../../../utils/subgraphView';
import type { CanvasActions, FlowPoint } from '../canvasModel';
import { arrangeNodes, groupAround } from '../model/layout';
import { GROUP_DEFAULT_COLOR } from '../model/rfElements';
import type { SubgraphView } from './useSubgraphView';

interface CanvasActionsInput {
  view: SubgraphView;
  hostRef: RefObject<HTMLDivElement | null>;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  selectedIdsRef: RefObject<Set<string>>;
  /** Running part of a workflow needs a local host. */
  canRunNodes: boolean;
  onExecuteSelected?: (nodeIds: string[]) => void;
  onPushHistory: () => void;
  onNodesChange: (nodes: WorkflowNode[]) => void;
  onEdgesChange: (edges: WorkflowEdge[]) => void;
  fitView: () => void;
  openProperties: (nodeId: string) => void;
  openComments: (nodeId: string) => void;
}

export function useCanvasActions({
  view, hostRef, setRfNodes, selectedIdsRef, canRunNodes, onExecuteSelected, onPushHistory,
  onNodesChange, onEdgesChange, fitView, openProperties, openComments,
}: CanvasActionsInput) {
  const { t } = useTranslation();
  const tRef = useRef(t); tRef.current = t;
  const rf = useReactFlow();
  const openLogs = useSetAtom(nodeLogsTargetAtom);
  const { refs, emitView, emitNodes, emitEdges, emitRoot, enterSubgraphNode, unpackSubgraphNode, convertSelection } = view;
  // Every node consumes the actions through context, so their identity must
  // survive workflow edits: the run handler is read through a ref because the
  // app rebuilds it whenever the workflow changes.
  const onExecuteSelectedRef = useRef(onExecuteSelected);
  onExecuteSelectedRef.current = onExecuteSelected;

  // Inside a subgraph, running a node runs its host subgraph node.
  const executeSelected = useCallback(() => {
    const ids = Array.from(selectedIdsRef.current);
    if (!ids.length) return;
    const path = refs.path.current;
    onExecuteSelectedRef.current?.(path.length > 0 ? [path[0]] : ids);
  }, [refs, selectedIdsRef]);

  // Lays out with the sizes React Flow measured, then frames the result.
  const autoLayout = useCallback(() => {
    emitNodes(arrangeNodes(refs.nodes.current, refs.edges.current, n => {
      const rfn = rf.getNode(n.id);
      return {
        width: rfn?.measured?.width ?? n.ui?.width ?? NODE_WIDTH,
        height: rfn?.measured?.height ?? n.ui?.height ?? 80,
      };
    }));
    onPushHistory();
    requestAnimationFrame(() => fitView());
  }, [rf, refs, emitNodes, onPushHistory, fitView]);

  const createGroupFromSelection = useCallback(() => {
    const next = groupAround(refs.nodes.current, new Set(selectedIdsRef.current), n => {
      const rfn = rf.getNode(n.id);
      return {
        width: rfn?.measured?.width ?? rfn?.width ?? NODE_WIDTH,
        height: rfn?.measured?.height ?? rfn?.height ?? 80,
      };
    }, {
      id: `group_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      title: tRef.current('canvas.group.defaultName'),
      color: GROUP_DEFAULT_COLOR,
    });
    if (!next) return;
    emitNodes(next);
    onPushHistory();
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

  // Delete the current selection (respecting pinned nodes), cascading to the
  // children of any selected group. Backs the multi-select toolbar's delete.
  const deleteSelected = useCallback(() => {
    const nodes = refs.nodes.current;
    const pinned = new Set(nodes.filter(n => n.ui?.pinned).map(n => n.id));
    const toDelete = new Set([...selectedIdsRef.current].filter(id => !pinned.has(id)));
    for (const n of nodes) {
      if (n.parentId && toDelete.has(n.parentId)) toDelete.add(n.id);
    }
    if (!toDelete.size) return;
    emitView(nodes.filter(n => !toDelete.has(n.id)), refs.edges.current.filter(e => !toDelete.has(e.from.node) && !toDelete.has(e.to.node)));
    onPushHistory();
  }, [refs, selectedIdsRef, emitView, onPushHistory]);

  // Single native delete handler: React Flow passes the FULL cascade in one call
  // — the deleted nodes plus every edge removed as a consequence — so we commit
  // nodes + edges together with a single history push (using onNodesDelete +
  // onEdgesDelete separately double-fires off the same stale ref).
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
    const nextViewNodes = refs.nodes.current.filter(n => !goneNodes.has(n.id));
    const nextViewEdges = refs.edges.current.filter(e => !goneEdges.has(e.id));
    const out = writeViewBack(roots.nodes, roots.edges, path, nextViewNodes, nextViewEdges);
    if (goneNodes.size || goneEdges.size || boundaryRemoved) {
      onNodesChange(out.nodes);
      onEdgesChange(out.edges);
      onPushHistory();
    }
  }, [refs, onNodesChange, onEdgesChange, onPushHistory]);

  // The node chosen in Quick Add, at the level on screen: where it was asked
  // for and wired to the link it was opened from, node and link one undo step.
  const addFromQuickAdd = useCallback((meta: NodeMetadata, request: QuickAddRequest) => {
    const { node, edges, port } = nodeForLink(meta, request.flow, request.pending, {
      prefix: viewPrefix(refs.path.current), edges: refs.edges.current,
    });
    // An edit still waiting for its own step must not share this one.
    onPushHistory();
    emitView([...refs.nodes.current, node], edges);
    onPushHistory();
    requestNodeSelection([node.id]);
    if (request.pending && !port) {
      toast.info(tRef.current('quickAdd.noPort', { title: meta.display_name, type: request.pending.dataType || '*' }));
    }
  }, [refs, emitView, onPushHistory]);

  // Native pre-delete guard: pinned nodes are protected. Return a filtered set so
  // React Flow deletes everything EXCEPT pinned nodes (and cancels entirely if the
  // only thing selected was pinned).
  const onBeforeDelete = useCallback(async ({ nodes: delNodes, edges: delEdges }: { nodes: RFNode[]; edges: RFEdge[] }) => {
    const pinned = new Set(refs.nodes.current.filter(n => n.ui?.pinned).map(n => n.id));
    if (pinned.size === 0) return true;
    const keptNodes = delNodes.filter(n => !pinned.has(n.id));
    if (keptNodes.length === 0 && delEdges.length === 0) return false;
    return { nodes: keptNodes, edges: delEdges };
  }, [refs]);

  const actions = useMemo<CanvasActions>(() => {
    const nodes = () => refs.nodes.current;
    const edges = () => refs.edges.current;
    const updateNode = (id: string, change: (node: WorkflowNode) => WorkflowNode) => {
      emitNodes(nodes().map(n => n.id === id ? change(n) : n));
    };
    // A reroute is a bare pass-through dot placed at a flow point.
    const reroute = (at: FlowPoint): WorkflowNode => ({
      id: `reroute_${Date.now()}`, type: 'reroute', params: {}, position: [at.x, at.y], ui: { title: '' },
    });
    return {
      run: canRunNodes
        ? (id) => {
          const path = refs.path.current;
          onExecuteSelectedRef.current?.([path.length > 0 ? path[0] : id]);
        }
        : undefined,
      rename: async (id) => {
        const wn = nodes().find(n => n.id === id);
        if (!wn) return;
        const current = wn.ui?.title || wn.type || '';
        const next = await promptDialog({ title: tRef.current('canvas.menu.rename'), message: tRef.current('canvas.menu.renamePrompt'), defaultValue: current });
        if (typeof next !== 'string') return;
        updateNode(id, n => ({ ...n, ui: { ...n.ui, title: next } }));
        onPushHistory();
      },
      duplicate: (id) => {
        const wn = nodes().find(n => n.id === id);
        if (!wn) return;
        const clone: WorkflowNode = {
          ...wn,
          id: `${wn.type}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
          position: [wn.position[0] + 40, wn.position[1] + 40],
          params: { ...(wn.params || {}) },
          ui: { ...wn.ui },
        };
        emitNodes([...nodes(), clone]);
        onPushHistory();
      },
      toggleCollapse: (id) => {
        updateNode(id, n => ({ ...n, ui: { ...n.ui, collapsed: !(n.ui?.collapsed ?? false) } }));
        onPushHistory();
      },
      remove: (id) => {
        // Pinned nodes are protected from every delete path, not only React
        // Flow's (see onBeforeDelete).
        if (nodes().find(n => n.id === id)?.ui?.pinned) return;
        emitView(nodes().filter(n => n.id !== id), edges().filter(e => e.from.node !== id && e.to.node !== id));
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
      setColor: (id, color) => {
        updateNode(id, n => ({ ...n, ui: { ...n.ui, color } }));
        onPushHistory();
      },
      ungroup: (groupId) => {
        emitNodes(nodes()
          .filter(n => n.id !== groupId)
          .map(n => n.parentId === groupId ? { ...n, parentId: undefined } : n));
        onPushHistory();
      },
      deleteGroup: (groupId) => {
        const childIds = new Set(nodes().filter(n => n.parentId === groupId).map(n => n.id));
        childIds.add(groupId);
        emitView(nodes().filter(n => !childIds.has(n.id)), edges().filter(e => !childIds.has(e.from.node) && !childIds.has(e.to.node)));
        onPushHistory();
      },
      toggleFlag: (id, flag) => {
        updateNode(id, n => ({ ...n, ui: { ...n.ui, [flag]: !(n.ui?.[flag] ?? false) } }));
        onPushHistory();
      },
      togglePromotedInput: (id, key) => {
        const current = nodes().find(n => n.id === id)?.ui?.promotedInputs ?? [];
        const isPromoted = current.includes(key);
        const next = isPromoted ? current.filter(k => k !== key) : [...current, key];
        updateNode(id, n => ({ ...n, ui: { ...n.ui, promotedInputs: next.length ? next : undefined } }));
        // Removing an input dot: drop any edge that was feeding it.
        if (isPromoted) {
          emitEdges(edges().filter(e => !(e.to.node === id && e.to.input === key)));
        }
        onPushHistory();
      },
      setPromotedInputs: (id, keys) => {
        const prev = nodes().find(n => n.id === id)?.ui?.promotedInputs ?? [];
        const nextSet = new Set(keys);
        updateNode(id, n => ({ ...n, ui: { ...n.ui, promotedInputs: keys.length ? keys : undefined } }));
        // Drop edges feeding any input dot that was removed.
        const removed = prev.filter(k => !nextSet.has(k));
        if (removed.length) {
          const removedSet = new Set(removed);
          emitEdges(edges().filter(e => !(e.to.node === id && removedSet.has(e.to.input))));
        }
        onPushHistory();
      },
      openProperties,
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
      selectAll: () => {
        setRfNodes(ns => ns.map(n => (n.selectable === false ? n : { ...n, selected: true })));
      },
      exportThumbnail: () => {
        const host = hostRef.current;
        if (!host) return;
        void captureCanvasThumbnail(host, { pixelRatio: 2 }).then(url => {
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
    refs, canRunNodes, emitNodes, emitEdges, emitView, emitRoot, onPushHistory, setRfNodes, hostRef, selectedIdsRef,
    openProperties, openComments, openLogs, enterSubgraphNode, unpackSubgraphNode, convertSelection,
  ]);

  return {
    actions, executeSelected, autoLayout, createGroupFromSelection, ungroupSelection, deleteSelected, onDelete, onBeforeDelete,
    addFromQuickAdd,
  };
}
